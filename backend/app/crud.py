"""읽기·쓰기·수정·삭제 함수 모음 (수업 21: crud.py).
routes(주소)는 '무엇을 할지'만 정하고, 실제 DB 작업은 여기 함수들이 합니다. — 비유: 주문 받는 직원(routes) / 주방(crud)"""
import hmac
import json
import secrets
import urllib.parse
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import address, notifier, order_flow, pricing
from .models import (Announcement, BrandSubscription, Character, Franchise, InspectionPhoto, Notification, Order,
                     OrderItem, OrderStatusLog, PriceHistory, Product, PushSubscription, StockEvent, Store,
                     Subscription, Variant, Warehouse, Watch)
from .mon import monitor
from .security import decrypt, encrypt, make_link_code, mask_customs, mask_phone, read_link_code
from .settings import KST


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
    priced = [v for v in p.variants if v.price_minor is not None]
    cheap = min(priced, key=lambda v: v.price_minor, default=None)          # 옵션이 여럿이면 가장 싼 것 기준
    history = [h for v in p.variants for h in v.price_history]
    return {"product_id": p.id, "store": p.store.name, "handle": p.handle, "url": product_url(p),
            "title": p.title, "name_ko": p.name_ko, "available": available, "currency": p.store.currency,
            "price_minor": cheap.price_minor if cheap else None,
            "lowest_minor": min((h.price_minor for h in history), default=None),
            "target_minor": watch.target_minor,
            "prices": [{"price_minor": h.price_minor, "recorded_at": h.recorded_at}
                       for h in (cheap.price_history[-10:] if cheap else [])]}


def set_target_price(db, user, product_id, price):
    """목표 가격(현지 통화). None 이면 지움 → 값이 내릴 때마다 알림"""
    row = db.get(Watch, (user.id, product_id))
    if not row:
        raise NotFound("찜한 상품이 아니에요")
    row.target_minor = None if price is None else round(price * 100)
    db.commit()
    return row


def upsert_variant(db, product, shop_variant_id, title, price_minor, available):
    """옵션의 재고·가격을 최신으로. 가격이 처음이거나 바뀌었으면 price_history 에 한 줄"""
    variant = db.scalar(select(Variant).where(Variant.product_id == product.id,
                                              Variant.shop_variant_id == shop_variant_id))
    if not variant:
        variant = Variant(product_id=product.id, shop_variant_id=shop_variant_id, available=available)
        db.add(variant)
        db.flush()
    if price_minor is None:
        price_minor = variant.price_minor                                   # 이번에 가격을 못 읽었으면 아는 값 유지
    elif price_minor != variant.price_minor:
        db.add(PriceHistory(variant_id=variant.id, price_minor=price_minor))
    variant.title, variant.price_minor, variant.available = title, price_minor, available
    variant.updated_at = datetime.now(timezone.utc)
    db.flush()
    return variant


# ════════════════════════════════════════ 입고 소식·지연 측정
def event_out(ev):
    p = ev.product
    cart = None
    if ev.variant and p.store.platform == "shopify":
        cart = f"{shop_base(p.store)}/cart/{ev.variant.shop_variant_id}:1"
    return {"id": ev.id, "kind": ev.kind, "store": p.store.name, "currency": p.store.currency, "title": p.title,
            "handle": p.handle, "product_url": product_url(p), "cart_url": cart,
            "price_minor": ev.variant.price_minor if ev.variant else None, "old_price_minor": ev.old_price_minor,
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


KIND_KO = {"new": "신상품", "restock": "재입고", "price": "가격인하"}     # DB 의 kind ↔ 감시기의 말


def to_monitor_event(e):
    return {"kind": KIND_KO[e["kind"]], "store": e["store"], "handle": e["handle"],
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


ALERT_KINDS = ("new", "restock", "price", "notice", "release")        # 구매대행 진행 알림은 중요해서 끌 수 없음


def alert_prefs(user):
    saved = json.loads(user.alert_prefs or "{}")
    return {k: saved.get(k, True) for k in ALERT_KINDS}


def set_alert_prefs(db, user, changes):
    user.alert_prefs = json.dumps(alert_prefs(user) | {k: v for k, v in changes.items() if v is not None})
    db.commit()
    return alert_prefs(user)


# ════════════════════════════════════════ 알림함 — notifications 표를 화면에서 다시 보기
INBOX_LIMIT = 300                                                     # 채널별 줄까지 합친 개수


def inbox(db, user):
    """받은 알림 목록(최신 먼저). 같은 알림을 여러 채널로 보냈으면 한 줄로 합침"""
    rows = db.scalars(select(Notification).where(Notification.user_id == user.id)
                      .order_by(Notification.id.desc()).limit(INBOX_LIMIT)).all()
    items = {}
    for n in rows:
        key = (n.event_id, n.announcement_id, n.order_id, n.text)
        if key not in items:
            kind = n.event.kind if n.event else "notice" if n.announcement_id else "order" if n.order_id else "release"
            title, _, body = n.text.partition("\n")
            items[key] = {"id": n.id, "kind": kind, "title": title, "body": body, "link": n.link,
                          "created_at": n.created_at, "channels": [],
                          "unread": user.inbox_read_at is None or n.created_at > user.inbox_read_at}
        items[key]["channels"].append({"label": notifier.LABELS[n.channel], "status": n.status})
    items = list(items.values())
    return {"unread": sum(i["unread"] for i in items), "items": items}


def read_inbox(db, user, until):
    """화면이 보여 준 마지막 알림 시각까지 읽음. (지금 시각으로 하면 그 사이 온 알림을 못 보고 지나침)"""
    if user.inbox_read_at is None or until > user.inbox_read_at:
        user.inbox_read_at = until
        db.commit()


# ════════════════════════════════════════ 발매 캘린더 · 인기
def today_kst(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(KST).date()


def releases_between(db, start, end):
    return db.scalars(select(Announcement).where(Announcement.release_on.between(start, end))
                      .order_by(Announcement.release_on, Announcement.id)).all()


def day_digest(db, user, today):
    """아침 요약 글: 오늘·내일 발매(구독한 브랜드만)와 내 일정. 없으면 None"""
    tomorrow = today + timedelta(days=1)
    brands = {k.split(":")[0] for k in subscription_keys(user)}
    lines = []
    for label, day in (("오늘", today), ("내일", tomorrow)):
        lines += [f"📣 {label} · {a.title}" for a in releases_between(db, day, day) if a.franchise_code in brands]
        lines += [f"📌 {label} · {m.title}" for m in user.memos if m.day == day]
    return f"📅 [발매 일정] {today.month}월 {today.day}일\n" + "\n".join(lines) if lines else None


def trending(db, limit=5):
    """많이 구독한 캐릭터 · 많이 찜한 상품. 몇 명인지는 알리지 않고 순서만"""
    chars = db.execute(select(Subscription.franchise_code, Subscription.character_code)
                       .group_by(Subscription.franchise_code, Subscription.character_code)
                       .order_by(func.count().desc(), Subscription.franchise_code, Subscription.character_code)
                       .limit(limit)).all()
    products = db.scalars(select(Product).join(Watch).where(Product.title.is_not(None)).group_by(Product.id)
                          .order_by(func.count().desc(), Product.id).limit(limit)).all()
    return {"characters": [f"{f}:{c}" for f, c in chars],
            "products": [{"title": p.name_ko or p.title, "store": p.store.name, "url": product_url(p)}
                         for p in products]}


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
        # 같은 브라우저가 다른 계정으로 바꿔 로그인한 경우만 옮김 — 그 브라우저의 암호 열쇠(p256dh·auth)까지
        # 똑같이 가진 사람만 증명할 수 있음. 주소만 알아낸 다른 사람이 남의 구독을 가져가지 못하게
        same = hmac.compare_digest(row.p256dh, p256dh) and hmac.compare_digest(row.auth, auth)
        if not same:
            raise Invalid("이 브라우저는 다른 계정에 등록되어 있어요")
        db.delete(row)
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


def new_link_code(db, user):
    """텔레그램 연결 코드를 새로 만듦. 예전 코드는 바로 못 쓰게 됨 (한 번용 값을 바꾸므로)"""
    user.telegram_link_nonce = secrets.token_hex(4)
    db.commit()
    return make_link_code(user.id, user.telegram_link_nonce)


def user_for_link_code(db, code):
    """코드가 진짜이고, 만료 전이고, 아직 안 쓴 것이면 그 웹 계정. 아니면 None"""
    from .models import User
    parsed = read_link_code(code)
    if not parsed:
        return None
    user = db.get(User, parsed[0])
    if not user or not user.telegram_link_nonce or not hmac.compare_digest(user.telegram_link_nonce, parsed[1]):
        return None
    return user


def chat_owner(db, chat_id):
    from .models import User
    return db.scalar(select(User).where(User.telegram_chat_id == str(chat_id)))


def link_telegram(db, code, chat_id):
    """대화방 주인이 봇에서 '연결하기'를 눌렀을 때만 부름. 코드는 한 번 쓰면 끝.
    그 대화방을 쓰던 다른 계정이 있으면 대화방만 옮김 (봇이 미리 그 사실을 알려 주고 확인받음)"""
    user = user_for_link_code(db, code)
    if not user:
        raise Invalid("연결 코드가 틀렸거나, 이미 썼거나, 10분이 지났어요")
    user.telegram_link_nonce = None                     # 한 번 쓰면 끝
    old = chat_owner(db, chat_id)
    if old and old.id != user.id:
        old.telegram_chat_id = None
        db.flush()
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
    quiet = monitor.in_quiet_hours(user_subscriber(user), now.astimezone(KST))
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


# ════════════════════════════════════════ 내 정보 내려받기 · 회원 탈퇴 (개인정보처리방침 4번 약속)
# 아직 끝나지 않은 신청 — 이런 주문이 있으면 탈퇴를 잠시 막음 (물건·돈이 오가는 중이라서)
OPEN_ORDER = {"requested", "paid", "purchased", "at_warehouse", "inspected", "shipped", "customs", "refund_pending"}
DELETED = "deleted"                                       # 탈퇴한 회원의 provider 값 (로그인 불가)


def export_me(db, user):
    """내 정보 내려받기: 회사가 나에 대해 가진 것을 한 파일로. 전화·통관부호는 가린 값"""
    watches = db.scalars(select(Watch).where(Watch.user_id == user.id)).all()
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id)).all()
    phone = decrypt(user.phone_enc) if user.phone_enc else None
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": {"nickname": user.nickname, "email": user.email, "login": user.provider,
                    "created_at": user.created_at.isoformat() if user.created_at else None,
                    "quiet_hours": [user.quiet_start, user.quiet_end] if user.quiet_start is not None else None},
        "channels": {"telegram": bool(user.telegram_chat_id), "discord": bool(user.discord_webhook),
                     "webpush_browsers": len(user.push_subscriptions),
                     "kakao_phone": mask_phone(phone) if phone else None,
                     "kakao_consent_at": user.kakao_consent_at.isoformat() if user.kakao_consent_at else None,
                     "prefs": json.loads(user.channel_prefs or "{}")},
        "alert_prefs": alert_prefs(user),
        "calendar_memos": [{"day": m.day.isoformat(), "title": m.title} for m in user.memos],
        "collection": [{"title": i.title, "character": i.character_key, "price_krw": i.price_krw,
                        "bought_on": i.bought_on.isoformat()} for i in user.collection],
        "subscriptions": subscription_keys(user),
        "watches": [watch_out(w) for w in watches],
        "orders": [order_out(o) for o in orders],
    }


def delete_account(db, user):
    """회원 탈퇴. 끝나지 않은 신청이 있으면 거절(Invalid).

    - 구독·찜·일정·컬렉션·웹 푸시·알림 기록과 연락처(이메일·텔레그램·디스코드·전화)는 바로 지움
    - 사용자 줄 자체는 지우지 않고 '탈퇴한 회원'으로 비워 둠. 이유 두 가지:
      1) 끝난 주문 기록은 전자상거래법에 따라 5년 보관해야 하는데, 주문이 사용자 번호를 가리킴
      2) 줄을 지우면 DB 가 같은 번호를 새 회원에게 다시 줄 수 있음 → 예전 로그인 토큰이 남의 계정으로 통하는 사고
    """
    open_codes = db.scalars(select(Order.code).where(Order.user_id == user.id,
                                                     Order.status.in_(OPEN_ORDER))).all()
    if open_codes:
        raise Invalid(f"진행 중인 신청({', '.join(open_codes)})이 끝나면 탈퇴할 수 있어요. "
                      "결제 전이면 먼저 취소해 주세요")
    db.execute(delete(Notification).where(Notification.user_id == user.id))
    user.subscriptions.clear()
    user.brand_subscriptions.clear()
    user.watches.clear()
    user.push_subscriptions.clear()
    user.memos.clear()
    user.collection.clear()
    user.nickname, user.email, user.provider, user.provider_id = "탈퇴한 회원", None, DELETED, f"deleted-{user.id}"
    user.is_admin = False
    user.telegram_chat_id = user.telegram_link_nonce = user.discord_webhook = None
    user.quiet_start = user.quiet_end = None
    user.phone_enc, user.kakao_consent_at, user.channel_prefs = None, None, "{}"
    user.alert_prefs, user.inbox_read_at = "{}", None
    db.commit()


# ════════════════════════════════════════ 합산과세 경고
# 아직 한국으로 출발하지 않은 신청 — 창고에서 합포장되거나 같은 날 들어오면 세관이 합쳐서 면세 한도를 봄
NOT_SHIPPED = {"requested", "paid", "purchased", "at_warehouse", "inspected"}


def duty_check(db, user, currency, goods_usd, rates=None):
    """이번에 살 물건 + 같은 나라에서 아직 안 떠난 내 신청들 → 합치면 면세 한도를 넘는지"""
    if currency not in pricing.TABLE["currency_country"]:
        raise Invalid(f"지원하지 않는 통화: {currency}")
    rates = rates or pricing.fx_rates()
    country = pricing.TABLE["currency_country"][currency]
    limit = pricing.TABLE["duty_free_usd"].get(country, pricing.TABLE["duty_free_usd"]["default"])
    others = db.scalars(select(Order).where(Order.user_id == user.id, Order.country == country,
                                            Order.status.in_(NOT_SHIPPED)).order_by(Order.id)).all()
    pending = [{"code": o.code, "usd": round((o.goods_krw + o.local_shipping_krw) / rates["USD"], 2)} for o in others]
    pending_usd = round(sum(o["usd"] for o in pending), 2)
    total = round(goods_usd + pending_usd, 2)
    return {"country": country, "limit_usd": limit, "this_usd": round(goods_usd, 2), "pending": pending,
            "pending_usd": pending_usd, "total_usd": total,
            "alone_over": goods_usd > limit, "combined_over": bool(pending) and goods_usd <= limit < total}
