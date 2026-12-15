"""API 주소 — 입고 알림 (수업 21: routes.py). 브라우저에서 /docs 를 열면 직접 시험해 볼 수 있습니다."""
import calendar
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import crud, notifier, webpush
from .auth import current_user, user_out
from .database import get_db
from .models import Announcement, CalendarMemo, CollectionItem, User, Watch
from .schemas import (AlertPrefsIn, AnnouncementOut, ChannelPrefsIn, CollectionIn, CollectionOut, EventOut,
                      FranchiseOut, InboxReadIn, KakaoIn, MemoIn, MemoOut, PushSubIn, StoreOut, SubscriptionIn,
                      UserOut, UserUpdate, WatchIn, WatchOut, WatchUpdate)
from .settings import settings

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


@router.get("/me/export", summary="내 정보 내려받기 (구독·찜·채널·신청, 전화·통관부호는 가린 값)")
def export_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return JSONResponse(jsonable_encoder(crud.export_me(db, user)),
                        headers={"Content-Disposition": 'attachment; filename="kokalim-my-data.json"',
                                 "Cache-Control": "no-store"})


@router.delete("/me", status_code=204, summary="회원 탈퇴 (진행 중인 신청이 있으면 409)")
def delete_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        crud.delete_account(db, user)
    except crud.Invalid as e:
        raise HTTPException(409, str(e))


@router.get("/me/duty-check", summary="합산과세 경고: 이번 물건 + 아직 출발 안 한 내 신청이 면세 한도를 넘는지")
def duty_check(currency: str, goods_usd: float, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return crud.duty_check(db, user, currency, max(0.0, goods_usd))
    except crud.Invalid as e:
        raise HTTPException(400, str(e))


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


@router.patch("/me/watches/{product_id}", response_model=WatchOut, summary="목표 가격 정하기 (null 이면 지움)")
def update_watch(product_id: int, body: WatchUpdate, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    try:
        return crud.watch_out(crud.set_target_price(db, user, product_id, body.target_price))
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


@router.get("/trending", summary="많이 구독한 캐릭터 · 많이 찜한 상품 (순서만)")
def trending(db: Session = Depends(get_db)):
    return crud.trending(db)


# ──────────────── 발매 캘린더 · 내 일정
@router.get("/calendar", response_model=list[AnnouncementOut], summary="그 달의 발매·접수 일정 (공지 제목에서 찾은 날짜)")
def release_calendar(year: int = Query(ge=2020, le=2100), month: int = Query(ge=1, le=12),
                     db: Session = Depends(get_db)):
    return crud.releases_between(db, date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]))


MAX_ROWS = 1000                                              # 한 사람이 쌓을 수 있는 일정·컬렉션 개수


def own_row(db, model, row_id, user):
    """내 것만 찾아 줌. 남의 것은 '없음'으로 답해 존재도 알리지 않음"""
    row = db.get(model, row_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "찾을 수 없어요")
    return row


def add_row(db, rows, row):
    if len(rows) >= MAX_ROWS:
        raise HTTPException(400, f"{MAX_ROWS}개까지만 적을 수 있어요")
    rows.append(row)
    db.commit()
    return row


@router.get("/me/memos", response_model=list[MemoOut], summary="내 일정")
def my_memos(user: User = Depends(current_user)):
    return user.memos


@router.post("/me/memos", response_model=MemoOut, status_code=201, summary="내 일정 적기 (전날·당일 아침에 알림)")
def add_memo(body: MemoIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return add_row(db, user.memos, CalendarMemo(**body.model_dump()))


@router.delete("/me/memos/{memo_id}", status_code=204, summary="내 일정 지우기")
def delete_memo(memo_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own_row(db, CalendarMemo, memo_id, user))
    db.commit()


# ──────────────── 내 컬렉션
@router.get("/me/collection", response_model=list[CollectionOut], summary="내 컬렉션 (최근에 산 것 먼저)")
def my_collection(user: User = Depends(current_user)):
    return user.collection


@router.post("/me/collection", response_model=CollectionOut, status_code=201, summary="컬렉션에 추가")
def add_collection(body: CollectionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return add_row(db, user.collection, CollectionItem(**body.model_dump()))


@router.delete("/me/collection/{item_id}", status_code=204, summary="컬렉션에서 빼기")
def delete_collection(item_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own_row(db, CollectionItem, item_id, user))
    db.commit()


# ──────────────── 알림함 · 알림 종류
@router.get("/me/inbox", summary="받은 알림 (같은 알림을 여러 채널로 보냈으면 한 줄)")
def my_inbox(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return crud.inbox(db, user)


@router.post("/me/inbox/read", status_code=204, summary="여기까지 읽음")
def read_inbox(body: InboxReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    crud.read_inbox(db, user, body.until)


@router.get("/me/alerts", summary="알림 종류별로 받는지")
def my_alerts(user: User = Depends(current_user)):
    return crud.alert_prefs(user)


@router.patch("/me/alerts", summary="알림 종류 켜고 끄기")
def set_alerts(body: AlertPrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return crud.set_alert_prefs(db, user, body.model_dump())


@router.get("/metrics/latency", summary="알림 지연 (감지 → 발송, 초)")
def latency(db: Session = Depends(get_db)):
    return crud.latency_stats(db)


# ──────────────── 알림 받는 곳 (텔레그램 · 디스코드 · 웹 푸시 · 카카오 알림톡)
def channels_out(user):
    return {"channels": notifier.channel_status(user), "telegram_bot": settings.telegram_bot_username or None,
            "kakao_mock": settings.kakao_provider == "mock"}


@router.get("/me/channels", summary="내 알림 채널 상태 (연결됐는지·켜 뒀는지·서버 준비)")
def my_channels(user: User = Depends(current_user)):
    return channels_out(user)


@router.patch("/me/channels", summary="채널 켜고 끄기")
def set_channels(body: ChannelPrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    crud.set_channel_prefs(db, user, body.model_dump())
    return channels_out(user)


@router.post("/me/telegram/link", summary="텔레그램 연결 코드 (10분 동안 유효)")
def telegram_link(user: User = Depends(current_user), db: Session = Depends(get_db)):
    code = crud.new_link_code(db, user)
    bot = settings.telegram_bot_username
    return {"code": code, "url": f"https://t.me/{bot}?start={code}" if bot else None,
            "how": f"텔레그램 봇에게 /start {code} 를 보내 주세요"}


@router.post("/me/kakao", summary="카카오 알림톡 번호 등록 (수신 동의 필수, 번호는 암호화 저장)")
def set_kakao(body: KakaoIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        crud.set_kakao(db, user, body.phone, body.consent)
    except crud.Invalid as e:
        raise HTTPException(400, str(e))
    return channels_out(user)


@router.delete("/me/kakao", summary="카카오 알림톡 끊기 (번호 삭제)")
def clear_kakao(user: User = Depends(current_user), db: Session = Depends(get_db)):
    crud.clear_kakao(db, user)
    return channels_out(user)


@router.get("/push/key", summary="웹 푸시 공개 열쇠 (브라우저 등록용)")
def push_key():
    return {"public_key": webpush.public_key()}


@router.post("/me/push", summary="이 브라우저로 웹 푸시 받기")
def add_push(body: PushSubIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        crud.add_push(db, user, body.endpoint, body.keys.p256dh, body.keys.auth)
    except crud.Invalid as e:
        raise HTTPException(409, str(e))
    return channels_out(user)


@router.post("/me/push/remove", summary="이 브라우저의 웹 푸시 끊기")
def remove_push(body: PushSubIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    crud.remove_push(db, user, body.endpoint)
    return channels_out(user)


@router.post("/me/notify-test", summary="켜 둔 채널로 테스트 알림 보내기")
def notify_test(user: User = Depends(current_user), db: Session = Depends(get_db)):
    text = "🎀 [테스트] 콕알림 알림이 잘 도착했어요!\n최애 굿즈가 들어오면 이렇게 알려 드릴게요."
    results = {c: notifier.send(c, user, text, link="/", db=db) for c in notifier.channels_for(user)}
    return {"results": [{"channel": c, "label": notifier.LABELS[c], "ok": ok} for c, ok in results.items()]}
