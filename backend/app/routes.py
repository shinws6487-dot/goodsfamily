"""API 주소 — 입고 알림 (수업 21: routes.py). 브라우저에서 /docs 를 열면 직접 시험해 볼 수 있습니다."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import crud
from .auth import current_user, user_out
from .database import get_db
from .models import Announcement, User, Watch
from .schemas import (AnnouncementOut, EventOut, FranchiseOut, StoreOut, SubscriptionIn, UserOut, UserUpdate,
                      WatchIn, WatchOut)

router = APIRouter(prefix="/api", tags=["입고 알림"])


@router.get("/health", summary="서버가 살아 있는지")
def health():
    return {"ok": True}


@router.get("/franchises", response_model=list[FranchiseOut], summary="브랜드와 캐릭터 목록")
def franchises(db: Session = Depends(get_db)):
    return crud.list_franchises(db)


@router.get("/stores", response_model=list[StoreOut], summary="공식몰 목록 (enabled=false 는 확인 전인 몰)")
def stores(db: Session = Depends(get_db)):
    return crud.list_stores(db)


@router.get("/me", response_model=UserOut, summary="내 정보")
def me(user: User = Depends(current_user)):
    return user_out(user)


@router.patch("/me", response_model=UserOut, summary="내 정보 수정 (닉네임·조용한 시간·디스코드)")
def update_me(body: UserUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.nickname:
        user.nickname = body.nickname
    if body.quiet_off:
        user.quiet_start = user.quiet_end = None
    elif body.quiet_start is not None and body.quiet_end is not None:
        user.quiet_start, user.quiet_end = body.quiet_start, body.quiet_end
    if body.discord_webhook is not None:
        user.discord_webhook = body.discord_webhook or None
    db.commit()
    return user_out(user)


# ──────────────── 구독 (신상품 알림)
@router.get("/me/subscriptions", response_model=list[str], summary="내 구독 목록")
def my_subscriptions(user: User = Depends(current_user)):
    return crud.subscription_keys(user)


@router.post("/me/subscriptions", response_model=list[str], summary="구독 추가 (예: sanrio:kuromi, sanrio:*)")
def subscribe(body: SubscriptionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return crud.add_subscription(db, user, body.key)
    except crud.Invalid as e:
        raise HTTPException(400, str(e))


@router.delete("/me/subscriptions/{key}", response_model=list[str], summary="구독 취소")
def unsubscribe(key: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return crud.remove_subscription(db, user, key)
    except crud.Invalid as e:
        raise HTTPException(400, str(e))


# ──────────────── 찜 (재입고 알림)
@router.get("/me/watches", response_model=list[WatchOut], summary="내 찜 목록")
def my_watches(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Watch).where(Watch.user_id == user.id).order_by(Watch.created_at.desc())).all()
    return [crud.watch_out(w) for w in rows]


@router.post("/me/watches", response_model=WatchOut, status_code=201, summary="상품 주소 붙여넣어 찜하기")
def add_watch(body: WatchIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        product = crud.add_watch(db, user, body.url)
    except crud.Invalid as e:
        raise HTTPException(400, str(e))
    return crud.watch_out(db.get(Watch, (user.id, product.id)))


@router.delete("/me/watches/{product_id}", status_code=204, summary="찜 지우기")
def delete_watch(product_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        crud.remove_watch(db, user, product_id)
    except crud.NotFound as e:
        raise HTTPException(404, str(e))


# ──────────────── 입고 소식
@router.get("/events", response_model=list[EventOut], summary="최근 입고 소식 (신상품·재입고)")
def events(limit: int = 30, db: Session = Depends(get_db)):
    return crud.recent_events(db, min(limit, 100))


@router.get("/me/events", response_model=list[EventOut], summary="내 알림에 해당하는 입고 소식만")
def my_events(limit: int = 30, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return crud.recent_events(db, min(limit, 100), user=user)


@router.get("/announcements", response_model=list[AnnouncementOut], summary="공식몰 공지 (예약·추첨)")
def announcements(limit: int = 20, db: Session = Depends(get_db)):
    return db.scalars(select(Announcement).order_by(Announcement.id.desc()).limit(min(limit, 100))).all()


@router.get("/metrics/latency", summary="알림 지연 (감지 → 발송, 초)")
def latency(db: Session = Depends(get_db)):
    return crud.latency_stats(db)
