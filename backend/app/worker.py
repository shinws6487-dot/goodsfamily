"""감시 워커 — 감시기(monitor.py)를 DB 와 연결해서 돌립니다. (1단계: state.json → DB)

  python -m backend.app.worker --once     # 한 번만
  python -m backend.app.worker            # 계속 (기본 120초 간격, 최소 60초)

웹 서버(uvicorn)와 따로 실행합니다. 비유: 가게(웹 서버)는 손님을 받고, 순찰 직원(워커)은 따로 공식몰을 돌아봄.
한 회차에 하는 일
  1) 미뤄 둔(held)·실패한(failed) 알림 다시 보내기
  2) 공식몰마다 신상품·재입고 확인 → products·variants·stock_events 에 저장
  3) 받을 사람을 골라 notifications 에 기록하고 보냄 (같은 이벤트·사람·채널은 한 번만 = UNIQUE)
  4) 공지 피드 확인 → announcements (제목에서 발매일을 찾아 캘린더에)
  5) 아침 9시가 지나면 하루 한 번 '오늘·내일 발매 일정' 요약 알림
"""
import argparse
import json
import random
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from . import ai, crud, notifier
from .database import SessionLocal
from .mon import monitor
from .models import Announcement, Character, MonitorState, Notification, ProductCharacter, StockEvent, User
from .release import find_release_date
from .settings import KST, ROOT, settings

FAILED_RETRY = timedelta(hours=1)
AI_PER_RUN = 10                     # 한 회차에 AI 로 정리할 새 상품 수 (비용·시간 보호, 나머지는 규칙 기반)
HELD_MAX = timedelta(hours=10)
DIGEST_HOUR = 9                     # 발매 일정 요약을 보내는 시각 (한국 시간)
KIND_CODE = {ko: code for code, ko in crud.KIND_KO.items()} | {"공지": "notice"}


def load_state(db, key):
    row = db.get(MonitorState, key)
    return json.loads(row.value) if row else {}


def save_state(db, key, value):
    row = db.get(MonitorState, key) or MonitorState(key=key)
    row.value = json.dumps(value, ensure_ascii=False)
    db.add(row)
    db.commit()


def aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ──────────────── 이벤트 저장
def save_event(db, store, ev, ai_budget=None):
    """감시기 이벤트 dict → products·variants·product_characters·stock_events
    처음 보는 상품은 한국어 이름·소개·품목·무게를 정리(AI 또는 규칙)하고,
    키워드로 캐릭터를 못 찾았으면 AI 가 찾은 캐릭터로 보충해 ev 에도 반영합니다(→ 그 캐릭터 구독자에게 알림)."""
    product = crud.get_or_create_product(db, store, ev["handle"])
    product.title = ev["title"].split(" / ")[0][:200]
    product.tags = ",".join(ev.get("tags", []))[:500]
    product.published_at = ev.get("published_at")
    product.last_checked_at = datetime.now(timezone.utc)
    if product.ai_source is None:
        budget = ai_budget if ai_budget is not None else {"left": 0}
        use_ai = budget["left"] > 0                              # 예산을 다 쓰면 이번 상품은 규칙 기반
        budget["left"] -= use_ai
        found = ai.enrich_product(product, store.franchise_codes, ev.get("tags", []), use_ai)
        if not ev["characters"] and found:
            ev["characters"] = found
            ev["franchises"] = sorted({c.split(":")[0] for c in found})
    if product.name_ko and product.name_ko != product.title:
        ev["name_ko"] = product.name_ko
    have = {(c.franchise_code, c.character_code) for c in product.character_links}
    for key in ev["characters"]:
        f, c = key.split(":")
        if (f, c) not in have and db.get(Character, (f, c)):
            product.character_links.append(ProductCharacter(franchise_code=f, character_code=c))
    variant = crud.upsert_variant(db, product, ev["variant_id"], ev.get("variant_title"), ev.get("price_minor"),
                                  ev["available"])
    row = StockEvent(kind=KIND_CODE[ev["kind"]], product_id=product.id, variant_id=variant.id,
                     old_price_minor=ev.get("old_price_minor"))
    db.add(row)
    db.commit()
    return row


def save_watched(db, store, products):
    """찜 상품을 확인하며 읽은 제목·재고·가격을 저장 → 찜 목록에 '지금 가격·최저가'를 보여 줌.
    알림이 생기지 않아도 저장함. 공식몰에는 이미 읽은 것을 쓰므로 요청이 늘지 않음"""
    for p in products:
        row = crud.get_or_create_product(db, store, p["handle"])
        row.title = p["title"][:200]
        row.last_checked_at = datetime.now(timezone.utc)
        for v in p.get("variants", []):
            crud.upsert_variant(db, row, str(v["id"]), v.get("title"), monitor.price_minor(v.get("price")),
                                bool(v.get("available")))
    db.commit()


def save_announcement(db, ev):
    if db.scalar(select(Announcement).where(Announcement.guid == ev["handle"])):
        return None
    row = Announcement(feed_name=ev["store"], guid=ev["handle"], title=ev["title"][:300], url=ev["product_url"],
                       franchise_code=(ev.get("franchises") or [None])[0],
                       release_on=find_release_date(ev["title"], crud.today_kst()))
    db.add(row)
    db.commit()
    return row


# ──────────────── 알림
def over_target(user, ev):
    """가격 인하인데, 이 사람이 정한 목표 가격보다 아직 비싼지"""
    if ev["kind"] != "가격인하":
        return False
    target = next((w.target_minor for w in user.watches if crud.product_url(w.product) == ev["product_url"]), None)
    return target is not None and ev["price_minor"] > target


def deliver(db, ev, users, store_configs, now, event_id=None, announcement_id=None, sender=notifier.send):
    """받을 사람마다 채널별 Notification 을 만들고 보냅니다. 보낸 건수를 돌려줌
    sender(channel, user, text, link) — 테스트에서는 가짜로 바꿔 끼움"""
    text = monitor.format_message(ev)
    sent = 0
    for user in users:
        sub = crud.user_subscriber(user)
        if not monitor.wants_event(sub, ev, store_configs):
            continue
        if not crud.alert_prefs(user)[KIND_CODE[ev["kind"]]] or over_target(user, ev):
            continue
        quiet = monitor.in_quiet_hours(sub, now.astimezone(KST))
        for channel in notifier.channels_for(user):
            exists = db.scalar(select(Notification).where(
                Notification.user_id == user.id, Notification.channel == channel,
                Notification.event_id == event_id if event_id else Notification.announcement_id == announcement_id))
            if exists:
                continue                                       # 같은 알림은 한 번만
            n = Notification(event_id=event_id, announcement_id=announcement_id, user_id=user.id, channel=channel,
                             text=text, link=ev.get("product_url"), status="held" if quiet else "pending")
            db.add(n)
            db.flush()
            if not quiet:
                ok = sender(channel, user, text, ev.get("product_url"))
                n.status, n.sent_at = ("sent", datetime.now(timezone.utc)) if ok else ("failed", None)
                sent += ok
    db.commit()
    return sent


def retry_pending(db, now, sender=notifier.send):
    """조용한 시간이 끝난 held 알림과, 1시간이 안 지난 failed 알림을 다시 보냅니다."""
    rows = db.scalars(select(Notification).where(Notification.status.in_(["held", "failed"]))).all()
    for n in rows:
        age = now - aware(n.created_at)
        user = db.get(User, n.user_id)
        if (n.status == "failed" and age > FAILED_RETRY) or age > HELD_MAX:
            n.status = "expired"
            continue
        if n.status == "held" and monitor.in_quiet_hours(crud.user_subscriber(user), now.astimezone(KST)):
            continue
        if sender(n.channel, user, n.text, n.link):
            n.status, n.sent_at = "sent", datetime.now(timezone.utc)
    db.commit()


def morning_digest(db, users, now):
    """하루 한 번(한국 시간 9시 이후 첫 회차), 오늘·내일 발매와 내 일정을 한 통으로. 보낸 사람 수를 돌려줌"""
    local = now.astimezone(KST)
    today = local.date()
    if local.hour < DIGEST_HOUR or load_state(db, "digest").get("date") == today.isoformat():
        return 0
    save_state(db, "digest", {"date": today.isoformat()})        # 먼저 적어 둠: 도중에 멈춰도 같은 요약을 또 보내지 않음
    count = 0
    for user in users:
        text = crud.day_digest(db, user, today) if crud.alert_prefs(user)["release"] else None
        if text:
            crud.notify_user(db, user, text, link="/#cal", now=now)
            count += 1
    return count


# ──────────────── 한 회차
def run_once(db, feeds=(), now=None, sender=notifier.send):
    now = now or datetime.now(timezone.utc)
    retry_pending(db, now, sender)
    stores = crud.list_stores(db, only_enabled=True)
    configs = [crud.store_config(s) for s in stores]
    users = db.scalars(select(User)).all()
    watched = set()
    for user in users:
        watched |= monitor.watch_list(crud.user_subscriber(user), configs)

    total = 0
    ai_budget = {"left": AI_PER_RUN}
    for store, cfg in zip(stores, configs):
        key = f"store:{store.id}"
        st = load_state(db, key)
        events, seen = [], []
        try:
            monitor.check_new_products(cfg, settings.monitor_contact, st, events)
            monitor.check_watched(cfg, settings.monitor_contact, st,
                                  {h for name, h in watched if name == store.name}, events, seen)
        except Exception as e:
            monitor.log(f"{store.name}: 확인 중 오류 — {e} (이번 회차는 여기까지)")
        save_state(db, key, st)
        save_watched(db, store, seen)
        for ev in events:
            row = save_event(db, store, ev, ai_budget)
            total += deliver(db, ev, users, configs, now, event_id=row.id, sender=sender)
        monitor.log(f"{store.name}: 이벤트 {len(events)}건")

    st = load_state(db, "feeds")
    events = []
    monitor.check_feeds(list(feeds), settings.monitor_contact, st, events)
    save_state(db, "feeds", st)
    for ev in events:
        row = save_announcement(db, ev)
        if row:
            total += deliver(db, ev, users, configs, now, announcement_id=row.id, sender=sender)
    morning_digest(db, users, now)
    return total


def default_feeds():
    """감시할 공지 피드: monitor/config.json 이 있으면 그 파일, 없으면 예시 파일의 feeds"""
    for name in ("config.json", "config.example.json"):
        path = ROOT / "monitor" / name
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8")).get("feeds", [])
    return []


def main():
    ap = argparse.ArgumentParser(description="콕알림 감시 워커 (DB 버전)")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=int, default=120)
    args = ap.parse_args()
    from .main import init_db
    init_db()
    feeds = default_feeds()
    while True:
        with SessionLocal() as db:
            run_once(db, feeds)
        if args.once:
            break
        time.sleep(max(60, args.interval) + random.uniform(0, 15))


if __name__ == "__main__":
    main()
