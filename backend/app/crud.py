"""읽기·쓰기·수정·삭제 함수 모음 (수업 21: crud.py).
routes(주소)는 '무엇을 할지'만 정하고, 실제 DB 작업은 여기 함수들이 합니다. — 비유: 주문 받는 직원(routes) / 주방(crud)"""
import json
import secrets
import urllib.parse
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import address, notifier, order_flow, pricing
from .models import (BrandSubscription, Character, Franchise, InspectionPhoto, Notification, Order, OrderItem,
                     OrderStatusLog, Product, PushSubscription, StockEvent, Store, Subscription, Warehouse,
                     Watch)
from .mon import monitor
from .security import decrypt, encrypt, mask_customs, mask_phone


class NotFound(LookupError):
    pass


class Invalid(ValueError):
    pass


# ════════════════════════════════════════ 브랜드·상점
def list_franchises(db: Session):
    """franchises.json 에 적힌 순서대로 (치이카와 → 나가노 → 산리오 …)"""
    order = list(monitor.FRANCHISES)
    rows = db.scalars(select(Franchise)).all()
    return sorted(rows, key=lambda f: order.index(f.code) if f.code in order else len(order))


def list_stores(db: Session, only_enabled=False, include_retired=False):
    """공식몰 목록. 설정에서 빠진(은퇴한) 몰은 기본으로 숨김"""
    q = select(Store).order_by(Store.id)
    if only_enabled:
        q = q.where(Store.enabled.is_(True))
    return [s for s in db.scalars(q).all() if include_retired or not s.opts.get("retired")]


def store_options(store):
    return json.loads(store.options or "{}")


def store_config(store):
    """DB 의 상점 한 줄 → 감시기(monitor.py)가 쓰는 상점 설정 dict"""
    return {"name": store.name, "url": store.base_url, "currency": store.currency,
            "franchises": store.franchise_codes, "type": store.platform, **store_options(store)}


def shop_base(store):
    """사람이 보는 공식몰 주소 (테스트용 file: 상점은 shop_url 옵션)"""
    return store_options(store).get("shop_url", store.base_url).rstrip("/")


def product_url(product):
    prefix = store_options(product.store).get("product_prefix", "/products/")
    return f"{shop_base(product.store)}{prefix}{product.handle}"


# ════════════════════════════════════════ 구독
def parse_key(db, key):
    """'sanrio:kuromi' → ('sanrio', 'kuromi'), 'sanrio:*' → ('sanrio', '*'). 없는 브랜드·캐릭터면 Invalid"""
    fcode, sep, ccode = key.strip().partition(":")
    if not sep or not db.get(Franchise, fcode):
        raise Invalid(f"모르는 브랜드예요: {key}")
    if ccode != "*" and not db.get(Character, (fcode, ccode)):
        raise Invalid(f"모르는 캐릭터예요: {key}")
    return fcode, ccode


def subscription_keys(user):
    return sorted([f"{s.franchise_code}:{s.character_code}" for s in user.subscriptions] +
                  [f"{b.franchise_code}:*" for b in user.brand_subscriptions])


def add_subscription(db, user, key):
    fcode, ccode = parse_key(db, key)
    if key.strip() not in subscription_keys(user):
        if ccode == "*":
            db.add(BrandSubscription(user_id=user.id, franchise_code=fcode))
        else:
            db.add(Subscription(user_id=user.id, franchise_code=fcode, character_code=ccode))
        db.commit()
        db.refresh(user)
    return subscription_keys(user)


def remove_subscription(db, user, key):
    fcode, ccode = parse_key(db, key)
    row = (db.get(BrandSubscription, (user.id, fcode)) if ccode == "*"
           else db.get(Subscription, (user.id, fcode, ccode)))
    if row:
        db.delete(row)
        db.commit()
        db.refresh(user)
    return subscription_keys(user)


# ════════════════════════════════════════ 찜
def find_store_for_url(db, url):
    """상품 주소 → (상점, handle). 감시기의 watch_list 와 같은 규칙(도메인으로 상점 찾기)"""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise Invalid("상품 페이지 주소(https://…)를 넣어 주세요")
    host = parsed.netloc.removeprefix("www.")
    for store in list_stores(db):
        if urllib.parse.urlparse(shop_base(store)).netloc.removeprefix("www.") == host:
            prefix = store_options(store).get("product_prefix", "/products/")
            if prefix != "/" and prefix not in parsed.path and "/products/" not in parsed.path:
                raise Invalid("상품 페이지 주소(…/products/…)를 넣어 주세요")
            handle = monitor.to_handle(parsed.path, prefix)
            if not handle:
                raise Invalid("상품 주소에서 상품 번호를 찾지 못했어요")
            return store, handle
    raise Invalid("아직 지원하지 않는 공식몰이에요")


def get_or_create_product(db, store, handle):
    product = db.scalar(select(Product).where(Product.store_id == store.id, Product.handle == handle))
    if not product:
        product = Product(store_id=store.id, handle=handle)
        db.add(product)
        db.flush()
    return product


def add_watch(db, user, url):
    store, handle = find_store_for_url(db, url)
    product = get_or_create_product(db, store, handle)
    if not db.get(Watch, (user.id, product.id)):
        db.add(Watch(user_id=user.id, product_id=product.id))
    db.commit()
    return product


def remove_watch(db, user, product_id):
    row = db.get(Watch, (user.id, product_id))
    if not row:
        raise NotFound("찜한 상품이 아니에요")
    db.delete(row)
    db.commit()


def watch_out(watch):
    p = watch.product
    available = None
    if p.variants:
        available = any(v.available for v in p.variants)
    return {"product_id": p.id, "store": p.store.name, "handle": p.handle, "url": product_url(p),
            "title": p.title, "available": available}


# ════════════════════════════════════════ 입고 소식·지연 측정
def event_out(ev):
    p = ev.product
    cart = None
    if ev.variant and p.store.platform == "shopify":
        cart = f"{shop_base(p.store)}/cart/{ev.variant.shop_variant_id}:1"
    return {"id": ev.id, "kind": ev.kind, "store": p.store.name, "currency": p.store.currency, "title": p.title,
            "handle": p.handle, "product_url": product_url(p), "cart_url": cart,
            "price_minor": ev.variant.price_minor if ev.variant else None,
            "characters": [f"{c.franchise_code}:{c.character_code}" for c in p.character_links],
            "detected_at": ev.detected_at, "name_ko": p.name_ko, "summary_ko": p.summary_ko, "category": p.category}


def recent_events(db, limit=30, user=None):
    events = db.scalars(select(StockEvent).order_by(StockEvent.id.desc()).limit(200)).all()
    out = [event_out(e) for e in events]
    if user is not None:
        sub = user_subscriber(user, db)
        stores = [store_config(s) for s in list_stores(db)]
        out = [e for e in out if monitor.wants_event(sub, to_monitor_event(e), stores)]
    return out[:limit]


def to_monitor_event(e):
    return {"kind": "신상품" if e["kind"] == "new" else "재입고", "store": e["store"], "handle": e["handle"],
            "characters": e["characters"], "franchises": sorted({c.split(":")[0] for c in e["characters"]})}


def latency_stats(db):
    """알림 지연: 감시기가 찾은 시각 → 실제로 보낸 시각 (초). 평균·최대·건수"""
    rows = db.execute(select(StockEvent.detected_at, Notification.sent_at)
                      .join(Notification, Notification.event_id == StockEvent.id)
                      .where(Notification.status == "sent")).all()
    delays = []
    for detected, sent in rows:
        if detected.tzinfo is None:
            detected = detected.replace(tzinfo=timezone.utc)
        if sent.tzinfo is None:
            sent = sent.replace(tzinfo=timezone.utc)
        delays.append((sent - detected).total_seconds())
    held = db.scalar(select(func.count()).select_from(Notification).where(Notification.status == "held"))
    return {"sent": len(delays), "held": held or 0,
            "avg_seconds": round(sum(delays) / len(delays), 1) if delays else None,
            "max_seconds": round(max(delays), 1) if delays else None}


# ════════════════════════════════════════ 알림 채널
def set_channel_prefs(db, user, changes):
    prefs = notifier.prefs(user)
    prefs.update({k: v for k, v in changes.items() if v is not None})
    user.channel_prefs = json.dumps(prefs)
    db.commit()


def set_kakao(db, user, phone, consent):
    if not consent:
        raise Invalid("알림톡을 받으려면 수신 동의가 필요해요")
    user.phone_enc = encrypt(phone)
    user.kakao_consent_at = datetime.now(timezone.utc)
    db.commit()


def clear_kakao(db, user):
    user.phone_enc, user.kakao_consent_at = None, None
    db.commit()


def add_push(db, user, endpoint, p256dh, auth):
    row = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
    if row and row.user_id != user.id:
        db.delete(row)                       # 같은 브라우저가 다른 계정으로 바꿔 로그인 → 새 계정으로 옮김
        db.flush()
        row = None
    if not row:
        db.add(PushSubscription(user_id=user.id, endpoint=endpoint, p256dh=p256dh, auth=auth))
    db.commit()
    db.refresh(user)


def remove_push(db, user, endpoint):
    row = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint,
                                                   PushSubscription.user_id == user.id))
    if row:
        db.delete(row)
        db.commit()
        db.refresh(user)


def link_telegram(db, user_id, chat_id):
    """텔레그램 대화방을 웹 계정에 연결. 그 대화방을 쓰던 '텔레그램 전용' 계정이 있으면 대화방만 옮김"""
    from .models import User
    old = db.scalar(select(User).where(User.telegram_chat_id == str(chat_id)))
    if old and old.id != user_id:
        old.telegram_chat_id = None
        db.flush()
    user = db.get(User, user_id)
    user.telegram_chat_id = str(chat_id)
    db.commit()
    return user


# ════════════════════════════════════════ 감시기용 구독자 모양
def user_subscriber(user, db=None):
    """DB 사용자 → 감시기의 구독자 dict ({"name", "characters", "watch", "quiet_hours"})"""
    quiet = [user.quiet_start, user.quiet_end] if user.quiet_start is not None and user.quiet_end is not None else None
    return {"name": f"user:{user.id}", "characters": subscription_keys(user),
            "watch": [product_url(w.product) for w in user.watches], "quiet_hours": quiet,
            "discord_webhook": user.discord_webhook or ""}


# ════════════════════════════════════════ 구매대행 주문
def new_order_code(db):
    today = datetime.now(timezone.utc).strftime("%y%m%d")
    n = db.scalar(select(func.count()).select_from(Order).where(Order.code.like(f"KK{today}-%"))) or 0
    return f"KK{today}-{n + 1:04d}"


def create_order(db, user, data):
    q = pricing.quote([{"price": i.price, "quantity": i.quantity} for i in data.items], data.currency,
                      data.weight_kg, data.mode, category=data.category)
    eng = address.to_english(data.recipient_name, data.address, data.address_detail, data.postal_code)
    warehouse = db.scalar(select(Warehouse).where(Warehouse.country == q["country"], Warehouse.active.is_(True)))
    order = Order(
        code=new_order_code(db), user_id=user.id, mode=data.mode, currency=data.currency, country=q["country"],
        weight_kg=data.weight_kg, fx_rate=q["fx_rate"],
        **{k: q[k] for k in ("goods_krw", "local_shipping_krw", "fee_krw", "intl_shipping_krw", "duty_krw",
                             "vat_krw", "total_krw")},
        recipient_name=data.recipient_name, recipient_name_en=eng["name"],
        phone_enc=encrypt(data.phone), customs_code_enc=encrypt(data.customs_code.upper()),
        postal_code=data.postal_code, address_ko=f"{data.address} {data.address_detail}".strip(),
        address_en=f"{eng['address']}, {eng['postal_code']}, {eng['country']}", memo=data.memo,
        warehouse_id=warehouse.id if warehouse else None,
        items=[OrderItem(url=i.url, title=i.title, option=i.option, quantity=i.quantity,
                         unit_price_minor=round(i.price * 100)) for i in data.items],
    )
    order.history.append(OrderStatusLog(from_status=None, to_status="requested", actor="customer", memo="신청"))
    db.add(order)
    db.commit()
    return order


def get_order(db, order_id, user=None):
    order = db.get(Order, order_id)
    if not order or (user is not None and not user.is_admin and order.user_id != user.id):
        raise NotFound("주문을 찾을 수 없어요")
    return order


ORDER_EMOJI = {"paid": "💳", "purchased": "🛍", "at_warehouse": "📦", "inspected": "🔍", "shipped": "✈️",
               "customs": "🛃", "delivered": "🎁", "cancelled": "🙅", "refund_pending": "↩️", "refunded": "💸"}


def order_message(order, memo=""):
    """구매대행 진행 알림 글. 개인정보(이름·주소·전화·통관부호)는 넣지 않음"""
    label = order_flow.STATUS_LABELS[order.status]
    lines = [f"{ORDER_EMOJI.get(order.status, '📮')} [신청 진행] {order.code} · {label}",
             f"{order.items[0].title}" + (f" 외 {len(order.items) - 1}건" if len(order.items) > 1 else "")]
    if order.status == "shipped" and order.tracking_no:
        lines.append(f"국제 송장 번호: {order.tracking_no}")
    if memo:
        lines.append(f"메모: {memo}")
    lines.append("자세히: '내 신청'에서 확인해 주세요")
    return "\n".join(lines)


def notify_user(db, user, text, link=None, order_id=None, now=None):
    """한 사람에게 알림 (켜 둔 채널 모두). 조용한 시간이면 미뤄 두었다가 워커가 나중에 보냄.
    보낸 기록은 notifications 표에 남김 (실패하면 워커가 1시간 동안 다시 시도)"""
    now = now or datetime.now(timezone.utc)
    quiet = monitor.in_quiet_hours(user_subscriber(user), now.astimezone())
    for channel in notifier.channels_for(user):
        n = Notification(user_id=user.id, order_id=order_id, channel=channel, text=text, link=link,
                         status="held" if quiet else "pending")
        db.add(n)
        db.flush()
        if not quiet:
            ok = notifier.send(channel, user, text, link, db)
            n.status, n.sent_at = ("sent", datetime.now(timezone.utc)) if ok else ("failed", None)
    db.commit()


def change_status(db, order, to_status, actor, memo="", tracking_no=None, warehouse_code=None):
    """주문 상태 바꾸기. 고객이 직접 한 일(취소·환불 요청)이 아니면 고객에게 진행 알림"""
    order_flow.check_move(order, to_status)
    if warehouse_code:
        wh = db.scalar(select(Warehouse).where(Warehouse.code == warehouse_code))
        if not wh:
            raise Invalid("모르는 창고예요")
        order.warehouse_id = wh.id
    if tracking_no:
        order.tracking_no = tracking_no
    order.history.append(OrderStatusLog(from_status=order.status, to_status=to_status, actor=actor, memo=memo))
    order.status = to_status
    order.updated_at = datetime.now(timezone.utc)
    db.commit()
    if actor != "customer":
        try:
            notify_user(db, order.user, order_message(order, memo), link="/#orders", order_id=order.id)
        except Exception as e:                     # 알림이 실패해도 상태 변경은 그대로 (기록은 남음)
            monitor.log(f"신청 진행 알림 실패: {e}")
    return order


def add_photo(db, order, filename):
    db.add(InspectionPhoto(order_id=order.id, filename=filename))
    db.commit()


def random_filename(ext):
    return f"{secrets.token_hex(12)}{ext}"


def order_out(order, reveal=False):
    """주문 → API 응답. reveal=True(관리자 배송 처리용)일 때만 전화·통관부호 원문"""
    phone, customs = decrypt(order.phone_enc), decrypt(order.customs_code_enc)
    return {
        "id": order.id, "code": order.code, "mode": order.mode, "status": order.status,
        "status_label": order_flow.STATUS_LABELS[order.status], "steps": order_flow.steps_for(order.mode),
        "next_statuses": order_flow.next_statuses(order), "currency": order.currency,
        "costs": {k: getattr(order, k) for k in ("goods_krw", "local_shipping_krw", "fee_krw", "intl_shipping_krw",
                                                 "duty_krw", "vat_krw", "total_krw")} | {"fx_rate": order.fx_rate},
        "recipient_name": order.recipient_name, "recipient_name_en": order.recipient_name_en,
        "phone": phone if reveal else mask_phone(phone),
        "customs_code": customs if reveal else mask_customs(customs),
        "postal_code": order.postal_code, "address_ko": order.address_ko, "address_en": order.address_en,
        "warehouse": order.warehouse.name if order.warehouse else None, "tracking_no": order.tracking_no,
        "items": order.items, "history": order.history, "photos": [f"/uploads/{p.filename}" for p in order.photos],
        "paid": any(p.status == "paid" for p in order.payments), "created_at": order.created_at,
    }
