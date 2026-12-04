"""API 주소 — AI 상품 도우미 (backend/app/ai.py). 로그인한 사람만, 사람마다 10분에 30번까지."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import ai, crud, order_flow, pricing
from .auth import current_user
from .database import get_db
from .models import Order, User, Variant
from .mon import monitor
from .schemas import ChatIn, LinkIn, TextIn
from .settings import settings

router = APIRouter(prefix="/api/ai", tags=["AI 도우미"])


def limited(user: User = Depends(current_user)):
    if not ai.allow(user.id):
        raise HTTPException(429, "AI 도우미를 너무 자주 불렀어요. 10분 뒤에 다시 해 주세요")
    return user


@router.get("/status", summary="AI 를 쓸 수 있는지 (아니면 규칙 기반)")
def status():
    return ai.status()


@router.post("/understand", summary="상품명 → 한국어 이름·소개·품목·무게·캐릭터")
def understand(body: TextIn, user: User = Depends(limited)):
    info = ai.understand_product(body.text)
    return info | {"category_label": ai.CATEGORIES[info["category"]][0]}


@router.post("/analyze-link", summary="상품 주소로 구매대행 신청서 채우기 (지원하는 공식몰만)")
def analyze_link(body: LinkIn, user: User = Depends(limited), db: Session = Depends(get_db)):
    try:
        store, handle = crud.find_store_for_url(db, body.url)
    except crud.Invalid as e:
        raise HTTPException(400, f"{e} — 지원하지 않는 몰은 상품 이름과 가격을 직접 적어 주세요")
    if store.kind != "shop":
        raise HTTPException(400, "판매하지 않는 브랜드 사이트예요. 파는 곳의 상품 주소를 넣어 주세요")
    product = crud.get_or_create_product(db, store, handle)
    variants = [{"title": v.title, "price": (v.price_minor or 0) / 100, "available": v.available}
                for v in db.scalars(select(Variant).where(Variant.product_id == product.id)).all()]
    tags = product.tags.split(",") if product.tags else []
    if not product.title or not variants:           # DB 에 없으면 공식몰에서 상품 하나만 읽어 옴
        if not store.enabled or not settings.monitor_contact:
            db.rollback()
            why = (" (자동 확인을 지원하지 않는 몰)" if not store.enabled
                   else " (운영자: .env 에 MONITOR_CONTACT 를 넣으면 공식몰에서 바로 읽어 와요)")
            raise HTTPException(409, "이 상품은 아직 정보가 없어요. 상품 이름과 가격을 직접 적어 주세요" + why)
        try:
            data = monitor.read_product(crud.store_config(store), handle, settings.monitor_contact)
        except Exception:
            data = None
        if not data:
            db.rollback()
            raise HTTPException(404, "공식몰에서 상품을 찾지 못했어요")
        product.title, tags = data["title"][:200], monitor.get_tags(data)
        variants = [{"title": v.get("title"), "price": (monitor.price_minor(v.get("price")) or 0) / 100,
                     "available": bool(v.get("available"))} for v in data.get("variants", [])]
    characters = ai.enrich_product(product, store.franchise_codes, tags)
    db.commit()
    category = product.category or "other"
    options = [v for v in variants if v["title"] not in (None, "Default Title")]
    return {"store": store.name, "currency": store.currency, "url": crud.product_url(product),
            "title": product.title, "name_ko": product.name_ko, "summary_ko": product.summary_ko,
            "options": options, "price": next((v["price"] for v in variants if v["available"]),
                                              variants[0]["price"] if variants else None),
            "category": category, "category_label": ai.CATEGORIES[category][0], "weight_kg": product.weight_kg,
            "duty_rate": pricing.duty_rate(category), "characters": characters, "source": product.ai_source}


@router.post("/subscribe-intent", summary="말로 구독하기: '쿠로미랑 시나모롤 알려줘' → 구독 키 제안")
def subscribe_intent(body: TextIn, user: User = Depends(limited)):
    out = ai.parse_subscription(body.text)
    labels = [monitor.FRANCHISES[k.split(":")[0]]["name_ko"] + " 전체" if k.endswith(":*")
              else monitor.character_label(k) for k in out["keys"]]
    return out | {"labels": labels}


def chat_context(db, user):
    """도우미에게 줄 사용자 정보 — 개인정보(이름·주소·전화·통관부호)는 넣지 않음"""
    subs = ", ".join(crud.subscription_keys(user)) or "없음"
    watches = "; ".join(f"{w.product.store.name} {w.product.name_ko or w.product.title or w.product.handle}"
                        for w in user.watches) or "없음"
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc()).limit(5)).all()
    order_text = "; ".join(f"{o.code} {o.items[0].title} → {order_flow.STATUS_LABELS[o.status]}"
                           for o in orders) or "없음"
    events = crud.recent_events(db, 8, user=user)
    event_text = "; ".join(f"[{'재입고' if e['kind'] == 'restock' else '신상품'}] {e['store']} "
                           f"{e['name_ko'] or e['title']}" for e in events) or "없음"
    return f"구독: {subs}\n찜: {watches}\n내 신청: {order_text}\n내 알림에 해당하는 최근 입고: {event_text}"


@router.post("/chat", summary="굿즈 도우미에게 묻기")
def chat(body: ChatIn, user: User = Depends(limited), db: Session = Depends(get_db)):
    return ai.chat(body.message, [t.model_dump() for t in body.history], chat_context(db, user))
