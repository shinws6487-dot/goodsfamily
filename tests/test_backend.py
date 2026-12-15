"""백엔드(FastAPI) 테스트. 메모리 DB 를 쓰므로 파일이 생기지 않습니다.
실행: python -m unittest discover tests -v   (fastapi 가 없으면 이 파일의 테스트는 건너뜀)"""
import os
import sqlite3
import tempfile
import time
import unittest
import warnings
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
_UPLOADS = tempfile.mkdtemp(prefix="kokalim-test-")
# backend 를 불러오기 '전에' 설정해야 함 (설정은 불러올 때 한 번 읽힘)
os.environ.update({"DATABASE_URL": "sqlite://", "UPLOAD_DIR": _UPLOADS, "DEV_LOGIN": "1", "PG_PROVIDER": "mock",
                   "SECRET_KEY": "test-secret", "DISCORD_WEBHOOK": "", "TELEGRAM_BOT_TOKEN": "",
                   "JUSO_ENG_API_KEY": "", "LIVE_EXCHANGE": "0", "MONITOR_CONTACT": "", "AI_ENABLED": "0",
                   "KAKAO_PROVIDER": "mock", "TELEGRAM_BOT_USERNAME": "kokalim_test_bot",
                   "VAPID_PRIVATE_KEY_FILE": os.path.join(_UPLOADS, "vapid.pem")})

try:
    from fastapi.testclient import TestClient

    from backend.app import address, ai, crud, notifier, order_flow, pricing, security, telegram_bot, webpush, worker
    from backend.app.release import find_release_date
    from backend.app.settings import KST
    from backend.app.database import Base, SessionLocal
    from backend.app.main import app
    from backend.app.models import Announcement, Notification, Order, StockEvent, Store, StoreFranchise, User
    HAVE_FASTAPI = True
except ImportError:                       # pip install -r requirements.txt 전
    HAVE_FASTAPI = False

client = None


def setUpModule():
    global client
    warnings.filterwarnings("ignore", category=ResourceWarning)
    if HAVE_FASTAPI:
        client = TestClient(app)
        client.__enter__()                # 서버 시작(lifespan) → 표 만들기 + 기본 데이터


def tearDownModule():
    if client:
        client.__exit__(None, None, None)


def login(nickname, admin=False):
    r = client.post("/api/auth/dev-login", json={"nickname": nickname, "admin": admin})
    return {"Authorization": f"Bearer {r.json()['token']}"}


ORDER = {"mode": "buy", "currency": "USD", "weight_kg": 1,
         "items": [{"url": "https://www.sanrio.com/products/kuromi-plush-8in", "title": "Kuromi Plush",
                    "price": 25, "quantity": 2}],
         "recipient_name": "홍길동", "phone": "010-1234-5678", "customs_code": "P123456789012",
         "postal_code": "04378", "address": "서울특별시 용산구 한강대로23길 55", "address_detail": "3층"}


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class OrmMatchesDesign(unittest.TestCase):
    """docs/create.sql(설계도)의 표·칸이 ORM 모델에 모두 있는지 — 설계와 코드가 어긋나지 않게"""

    def test_설계도의_표와_칸이_모델에_있음(self):
        db = sqlite3.connect(":memory:")
        db.executescript((ROOT / "docs" / "create.sql").read_text(encoding="utf-8"))
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                           "AND name NOT LIKE 'sqlite_%'")]
        for table in tables:
            self.assertIn(table, Base.metadata.tables, table)
            design = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
            self.assertLessEqual(design, set(Base.metadata.tables[table].columns.keys()), table)


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class AlertApi(unittest.TestCase):
    def test_브랜드와_상점(self):
        brands = client.get("/api/franchises").json()
        self.assertIn("sanrio", [b["code"] for b in brands])
        kuromi = next(c for b in brands for c in b["characters"] if c["key"] == "sanrio:kuromi")
        self.assertEqual(kuromi["name_ko"], "쿠로미")
        stores = {s["base_url"]: s for s in client.get("/api/stores").json()}
        self.assertTrue(stores["https://chiikawamarket.jp"]["enabled"])
        self.assertFalse(stores["https://www.popmart.com"]["enabled"])          # 확인 전인 가상 몰

    def test_로그인_없이는_내_정보를_못_봄(self):
        self.assertEqual(client.get("/api/me").status_code, 401)
        self.assertEqual(client.get("/api/me", headers={"Authorization": "Bearer 1.9999999999.x"}).status_code, 401)

    def test_구독_추가와_취소(self):
        h = login("구독러")
        self.assertEqual(client.post("/api/me/subscriptions", json={"key": "sanrio:kuromi"}, headers=h).json(),
                         ["sanrio:kuromi"])
        keys = client.post("/api/me/subscriptions", json={"key": "bt21:*"}, headers=h).json()
        self.assertEqual(keys, ["bt21:*", "sanrio:kuromi"])
        self.assertEqual(client.post("/api/me/subscriptions", json={"key": "sanrio:pikachu"},
                                     headers=h).status_code, 400)          # 산리오에 피카츄는 없음
        self.assertEqual(client.delete("/api/me/subscriptions/bt21:*", headers=h).json(), ["sanrio:kuromi"])

    def test_찜은_지원하는_몰의_상품_주소만(self):
        h = login("찜러")
        r = client.post("/api/me/watches", json={"url": "https://www.sanrio.com/products/kuromi-plush-8in?v=1"},
                        headers=h)
        self.assertEqual(r.status_code, 201)
        self.assertEqual((r.json()["store"], r.json()["handle"]), ("산리오 미국", "kuromi-plush-8in"))
        bad = client.post("/api/me/watches", json={"url": "https://example.com/products/x"}, headers=h)
        self.assertEqual(bad.status_code, 400)
        self.assertIn("지원하지 않는", bad.json()["detail"])
        pid = r.json()["product_id"]
        self.assertEqual(client.delete(f"/api/me/watches/{pid}", headers=h).status_code, 204)
        self.assertEqual(client.get("/api/me/watches", headers=h).json(), [])

    def test_조용한_시간_설정(self):
        h = login("올빼미")
        me = client.patch("/api/me", json={"quiet_start": 23, "quiet_end": 7}, headers=h).json()
        self.assertEqual((me["quiet_start"], me["quiet_end"]), (23, 7))
        me = client.patch("/api/me", json={"quiet_off": True}, headers=h).json()
        self.assertIsNone(me["quiet_start"])


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class Worker(unittest.TestCase):
    """DB 버전 감시 워커: 모의 공식몰(before → after)로 이벤트 저장·알림 기록까지."""

    def setUp(self):
        self.db = SessionLocal()
        self.real = [s for s in self.db.query(Store).all() if s.enabled]
        for s in self.real:                                   # 실제 공식몰에는 접속하지 않게 잠시 끔
            s.enabled = False
        self.store = self.db.query(Store).filter_by(name="치이카와(모의)").first()
        if not self.store:                                   # 모의 상점은 한 번만 만들고 테스트마다 처음 상태로
            self.store = Store(name="치이카와(모의)", currency="JPY", options='{"shop_url": "https://chiikawamarket.jp"}')
            self.store.franchise_links.append(StoreFranchise(franchise_code="chiikawa"))
            self.db.add(self.store)
        self.store.base_url, self.store.enabled = "file:mock/before/chiikawa", True
        self.db.commit()
        worker.save_state(self.db, f"store:{self.store.id}", {})
        self.sent = []

    def tearDown(self):
        for s in self.real:
            s.enabled = True
        self.store.enabled = False
        self.db.commit()
        self.db.close()

    def sender(self, channel, user, text, link=None):
        self.sent.append((user.nickname, channel, text))
        return True

    def test_모의_공식몰_감시_전체_흐름(self):
        h = login("워커친구")
        client.post("/api/me/subscriptions", json={"key": "chiikawa:hachiware"}, headers=h)
        client.post("/api/me/watches", json={"url": "https://chiikawamarket.jp/products/4570000000001"}, headers=h)
        sleepy = login("잠꾸러기")
        client.post("/api/me/subscriptions", json={"key": "chiikawa:*"}, headers=sleepy)
        client.patch("/api/me", json={"quiet_start": 0, "quiet_end": 23}, headers=sleepy)

        with mock.patch.object(worker.monitor.time, "sleep"):
            worker.run_once(self.db, sender=self.sender)                     # 기준선
            self.assertEqual(self.sent, [])
            self.store.base_url = "file:mock/after/chiikawa"
            self.db.commit()
            worker.run_once(self.db, sender=self.sender)

        mine = [s for s in self.sent if s[0] == "워커친구"]
        kinds = sorted(text.split("]")[0] for _, _, text in mine)
        self.assertEqual(kinds, ["🔔 [신상품", "🔔 [재입고"])               # 하치와레 신상품 + 찜한 우사기 재입고
        self.assertFalse([s for s in self.sent if s[0] == "잠꾸러기"])       # 조용한 시간 → 미룸
        held = self.db.query(Notification).filter_by(status="held").count()
        self.assertGreater(held, 0)
        events = client.get("/api/events").json()
        self.assertTrue(any(e["handle"] == "4570000000001" and e["kind"] == "restock" for e in events))
        restock = next(e for e in events if e["handle"] == "4570000000001")
        self.assertEqual(restock["cart_url"], "https://chiikawamarket.jp/cart/10:1")
        mine_events = client.get("/api/me/events", headers=h).json()
        self.assertTrue(all("chiikawa:hachiware" in e["characters"] or e["handle"] == "4570000000001"
                            for e in mine_events))
        stats = client.get("/api/metrics/latency").json()
        self.assertGreaterEqual(stats["sent"], 2)

        # 같은 회차를 다시 돌려도 같은 알림은 다시 안 감 (이벤트 자체가 없고, 있어도 UNIQUE)
        self.sent.clear()
        with mock.patch.object(worker.monitor.time, "sleep"):
            worker.run_once(self.db, sender=self.sender)
        self.assertFalse([s for s in self.sent if s[0] == "워커친구"])

    def test_공지_피드(self):
        h = login("공지팬")
        client.post("/api/me/subscriptions", json={"key": "chiikawa:usagi"}, headers=h)
        before = [{"name": "공지(모의)", "url": "file:mock/before/feeds/chiikawa.atom", "franchises": ["chiikawa"]}]
        after = [dict(before[0], url="file:mock/after/feeds/chiikawa.atom")]
        worker.run_once(self.db, feeds=before, sender=self.sender)
        worker.run_once(self.db, feeds=after, sender=self.sender)
        self.assertTrue(any(n == "공지팬" and "📣" in t for n, _, t in self.sent))
        titles = [a["title"] for a in client.get("/api/announcements").json()]
        self.assertIn("【抽選販売】ハチワレ ぬいぐるみBIG 受付のお知らせ", titles)

    def test_미뤄둔_알림은_조용한_시간이_끝나면(self):
        h = login("새벽")
        client.patch("/api/me", json={"quiet_start": 1, "quiet_end": 2}, headers=h)
        user_id = client.get("/api/me", headers=h).json()["id"]
        event = self.db.query(StockEvent).first() or self._event()
        self.db.add(Notification(event_id=event.id, user_id=user_id, channel="console", text="t", status="held",
                                 created_at=datetime(2026, 12, 1, 1, 30, tzinfo=KST)))
        self.db.commit()
        noon = datetime(2026, 12, 1, 9, 0, tzinfo=KST)                 # 시각을 고정 (실행하는 컴퓨터의 시간대와 상관없이)
        worker.retry_pending(self.db, noon, sender=self.sender)
        self.assertIn(("새벽", "console", "t"), self.sent)

    def _event(self):
        product = crud.get_or_create_product(self.db, self.store, "x1")
        ev = StockEvent(kind="new", product_id=product.id)
        self.db.add(ev)
        self.db.commit()
        return ev


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class Telegram(unittest.TestCase):
    def setUp(self):
        self.db = SessionLocal()

    def tearDown(self):
        self.db.close()

    def msg(self, text, chat=555):
        return {"message": {"chat": {"id": chat, "type": "private"}, "from": {"first_name": "토끼"}, "text": text}}

    def test_가입_구독_찜(self):
        chat, text, _ = telegram_bot.handle_update(self.db, self.msg("/start"))
        self.assertEqual(chat, 555)
        self.assertIn("/brands", text)
        _, _, buttons = telegram_bot.handle_update(self.db, self.msg("/brands"))
        self.assertIn({"text": "산리오", "callback_data": "b:sanrio"}, [r[0] for r in buttons["inline_keyboard"]])
        cb = {"callback_query": {"message": {"chat": {"id": 555, "type": "private"}}, "from": {"first_name": "토끼"},
                                 "data": "s:sanrio:kuromi"}}
        _, text, buttons = telegram_bot.handle_update(self.db, cb)
        self.assertIn("구독했어요", text)
        self.assertIn("💗 쿠로미", [b["text"] for row in buttons["inline_keyboard"] for b in row])
        _, text, _ = telegram_bot.handle_update(self.db, self.msg("https://www.sanrio.com/products/hello-kitty-tee"))
        self.assertIn("찜했어요", text)
        _, text, _ = telegram_bot.handle_update(self.db, self.msg("/list"))
        self.assertIn("sanrio:kuromi", text)
        self.assertIn("hello-kitty-tee", text)
        _, text, _ = telegram_bot.handle_update(self.db, self.msg("/quiet 0 7"))
        self.assertIn("0시~7시", text)


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class Pricing(unittest.TestCase):
    RATES = {"JPY": 9.3, "USD": 1450}

    def test_일본_면세_한도_이하(self):
        q = pricing.quote([{"price": 1980, "quantity": 1}], "JPY", 0.5, "buy", self.RATES)
        self.assertEqual(q["goods_krw"], 18414)
        self.assertEqual(q["local_shipping_krw"], 6975)                    # ¥5,000 미만 → ¥750
        self.assertEqual(q["fee_krw"], 3000)                               # 8% 가 3천원보다 작음 → 최소 수수료
        self.assertEqual(q["intl_shipping_krw"], 12000)
        self.assertFalse(q["over_duty_free"])
        self.assertEqual(q["total_krw"], 18414 + 6975 + 3000 + 12000)

    def test_미국발은_200달러까지_면세(self):
        q = pricing.quote([{"price": 180}], "USD", 1, "buy", self.RATES)
        self.assertEqual(q["duty_free_limit_usd"], 200)
        self.assertFalse(q["over_duty_free"])                              # $180 (+미국 내 배송 무료)
        q = pricing.quote([{"price": 120, "quantity": 2}], "USD", 1, "buy", self.RATES)
        self.assertTrue(q["over_duty_free"])
        taxable = 240 * 1450 + 24000
        self.assertEqual(q["duty_krw"], round(taxable * 0.08))
        self.assertEqual(q["vat_krw"], round((taxable + taxable * 0.08) * 0.1))

    def test_배송대행은_상품값을_우리에게_내지_않음(self):
        q = pricing.quote([{"price": 1980}], "JPY", 1, "ship", self.RATES)
        self.assertEqual(q["total_krw"], 3000 + 15000)

    def test_무거운_짐은_kg마다_추가(self):
        self.assertEqual(pricing.intl_shipping("JP", 6.2), 38000 + 2 * 6000)


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class Address(unittest.TestCase):
    def test_간이_영문_변환(self):
        r = address.to_english("홍길동", "서울특별시 용산구 한강대로23길 55", "3층", "04378")
        self.assertEqual(r["name"], "HONG GILDONG")
        self.assertEqual(r["address"], "3F, 55, Hangang-daero 23-gil, Yongsan-gu, Seoul")
        self.assertEqual(r["source"], "simple")

    def test_행안부_API가_있으면_그_결과(self):
        fake = {"address": "55, Hangang-daero 23-gil, Yongsan-gu, Seoul", "postal_code": "04378"}
        with mock.patch.object(address, "juso_english", return_value=fake):
            r = address.to_english("김하나", "서울특별시 용산구 한강대로23길 55", "", "")
        self.assertEqual((r["source"], r["postal_code"]), ("juso", "04378"))


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class Security(unittest.TestCase):
    def test_암호화와_토큰(self):
        box = security.encrypt("P123456789012")
        self.assertNotIn("P123456789012", box)
        self.assertEqual(security.decrypt(box), "P123456789012")
        token = security.make_token(7, now=1000)
        self.assertEqual(security.read_token(token, now=1001), 7)
        self.assertIsNone(security.read_token(token, now=10**10))           # 만료
        self.assertIsNone(security.read_token(token[:-1] + "0", now=1001))  # 도장 위조
        self.assertEqual(security.mask_phone("010-1234-5678"), "010-****-5678")
        self.assertEqual(security.check_state(security.sign_state("abc")), "abc")
        self.assertIsNone(security.check_state("abc.forged"))


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class Orders(unittest.TestCase):
    """구매대행: 신청 → 결제 → 관리자 상태 변경 → 배송 완료, 그리고 취소·환불."""

    def test_신청부터_배송_완료까지(self):
        h, admin = login("주문자"), login("관리자", admin=True)
        r = client.post("/api/orders", json=ORDER, headers=h)
        self.assertEqual(r.status_code, 201)
        order = r.json()
        self.assertEqual(order["status"], "requested")
        self.assertEqual(order["phone"], "010-****-5678")                  # 고객 화면에도 가려서
        self.assertEqual(order["customs_code"], "P********9012")
        self.assertIn("Hangang-daero 23-gil", order["address_en"])
        self.assertEqual(order["recipient_name_en"], "HONG GILDONG")
        with SessionLocal() as db:                                         # DB 에는 암호문으로 저장
            row = db.get(Order, order["id"])
            self.assertNotIn("P123456789012", row.customs_code_enc)
            self.assertEqual(row.warehouse.country, "US")                   # 달러 → 미국 창고

        pay = client.post(f"/api/orders/{order['id']}/payments", headers=h).json()
        self.assertEqual(pay["amount"], order["costs"]["total_krw"])
        wrong = client.post(f"/api/orders/{order['id']}/payments/confirm",
                            json={"payment_key": pay["mock_payment_key"], "amount": 100}, headers=h)
        self.assertEqual(wrong.status_code, 400)                            # 금액 조작은 거절
        paid = client.post(f"/api/orders/{order['id']}/payments/confirm",
                           json={"payment_key": pay["mock_payment_key"], "amount": pay["amount"]}, headers=h).json()
        self.assertEqual((paid["status"], paid["paid"]), ("paid", True))

        self.assertEqual(client.get("/api/admin/orders", headers=h).status_code, 403)   # 고객은 관리자 X
        skip = client.post(f"/api/admin/orders/{order['id']}/status", json={"to_status": "shipped"}, headers=admin)
        self.assertEqual(skip.status_code, 409)                             # 단계 건너뛰기 X
        for status in ["purchased", "at_warehouse", "inspected"]:
            r = client.post(f"/api/admin/orders/{order['id']}/status", json={"to_status": status}, headers=admin)
            self.assertEqual(r.status_code, 200, r.text)
        photo = client.post(f"/api/admin/orders/{order['id']}/photos", headers=admin,
                            files={"file": ("../../evil.png", b"\x89PNG fake", "image/png")})
        self.assertEqual(photo.status_code, 200)
        url = photo.json()["photos"][0]
        self.assertNotIn("evil", url)                                       # 파일 이름은 서버가 새로 지음
        self.assertTrue((Path(_UPLOADS) / url.split("/")[-1]).exists())
        bad = client.post(f"/api/admin/orders/{order['id']}/photos", headers=admin,
                          files={"file": ("a.exe", b"MZ", "application/octet-stream")})
        self.assertEqual(bad.status_code, 400)
        for status, extra in [("shipped", {"tracking_no": "KK123"}), ("customs", {}), ("delivered", {})]:
            r = client.post(f"/api/admin/orders/{order['id']}/status", json={"to_status": status, **extra},
                            headers=admin)
            self.assertEqual(r.status_code, 200, r.text)
        final = client.get(f"/api/orders/{order['id']}", headers=h).json()
        self.assertEqual(final["status_label"], "배송 완료")
        self.assertEqual(final["tracking_no"], "KK123")
        self.assertEqual([x["to_status"] for x in final["history"]][-1], "delivered")
        self.assertEqual(client.get(f"/api/admin/orders/{order['id']}", headers=admin).json()["customs_code"],
                         "P123456789012")                                   # 관리자 배송 처리용 원문

    def test_다른_사람_주문은_못_봄(self):
        order = client.post("/api/orders", json=ORDER, headers=login("A고객")).json()
        self.assertEqual(client.get(f"/api/orders/{order['id']}", headers=login("B고객")).status_code, 404)

    def test_결제_전_취소와_결제_후_환불(self):
        h, admin = login("취소러"), login("관리자2", admin=True)
        o1 = client.post("/api/orders", json=ORDER, headers=h).json()
        self.assertEqual(client.post(f"/api/orders/{o1['id']}/cancel", headers=h).json()["status"], "cancelled")
        o2 = client.post("/api/orders", json=dict(ORDER, mode="ship", currency="JPY"), headers=h).json()
        self.assertNotIn("purchased", o2["steps"])                          # 배송대행은 '현지 구매' 단계 없음
        pay = client.post(f"/api/orders/{o2['id']}/payments", headers=h).json()
        client.post(f"/api/orders/{o2['id']}/payments/confirm",
                    json={"payment_key": pay["mock_payment_key"], "amount": pay["amount"]}, headers=h)
        self.assertEqual(client.post(f"/api/orders/{o2['id']}/cancel", headers=h).status_code, 409)
        self.assertEqual(client.post(f"/api/orders/{o2['id']}/refund-request", headers=h).json()["status"],
                         "refund_pending")
        done = client.post(f"/api/admin/orders/{o2['id']}/status", json={"to_status": "refunded"}, headers=admin)
        self.assertEqual(done.json()["status"], "refunded")
        with SessionLocal() as db:
            self.assertEqual(db.get(Order, o2["id"]).payments[-1].status, "refunded")

    def test_상품_링크는_http_주소만(self):
        bad = dict(ORDER, items=[dict(ORDER["items"][0], url="javascript:alert(1)")])
        self.assertEqual(client.post("/api/orders", json=bad, headers=login("링크실수")).status_code, 422)

    def test_잘못된_통관부호는_거절(self):
        r = client.post("/api/orders", json=dict(ORDER, customs_code="123"), headers=login("실수"))
        self.assertEqual(r.status_code, 422)

    def test_상태_흐름_규칙(self):
        class O:
            mode, status = "buy", "paid"
        self.assertEqual(order_flow.next_statuses(O), ["purchased", "refund_pending"])
        O.mode = "ship"
        self.assertEqual(order_flow.next_statuses(O), ["at_warehouse", "refund_pending"])


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class SocialLogin(unittest.TestCase):
    def test_카카오_로그인_콜백(self):
        from backend.app import auth
        nonce = "a1b2c3d4e5f60718"
        state = security.sign_state(f"{int(time.time())}-{nonce}")
        client.cookies.set("ck_oauth", nonce, path="/api/auth")
        with mock.patch.object(auth, "fetch_profile", return_value=("k-1", "a@example.com", "카카오친구")), \
             mock.patch.object(auth.settings, "admin_emails", ["a@example.com"]):
            r = client.get(f"/api/auth/kakao/callback?code=c&state={state}", follow_redirects=False)
        self.assertEqual(r.status_code, 307)
        client.cookies.clear()
        self.assertTrue(r.headers["location"].endswith(f"&nonce={nonce}"))      # 화면이 확인할 값
        token = r.headers["location"].split("#token=")[1].split("&")[0]
        me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).json()
        self.assertEqual((me["nickname"], me["provider"], me["is_admin"]), ("카카오친구", "kakao", True))

    def test_인증_안_된_구글_이메일은_믿지_않음(self):
        from backend.app import auth
        token = {"access_token": "t"}
        profile = {"sub": "g-1", "email": "a@example.com", "email_verified": False, "name": "구글친구"}
        with mock.patch.object(auth, "client", return_value=("id", "secret")),              mock.patch.object(auth, "_post_form", return_value=token),              mock.patch.object(auth, "_get_json", return_value=profile):
            self.assertEqual(auth.fetch_profile("google", "c"), ("g-1", None, "구글친구"))

    def test_state_가_틀리면_거절(self):
        r = client.get("/api/auth/kakao/callback?code=c&state=forged.0000", follow_redirects=False)
        self.assertEqual(r.status_code, 400)

    def test_다른_브라우저에서_시작한_로그인은_거절(self):
        nonce = "a1b2c3d4e5f60718"
        state = security.sign_state(f"{int(time.time())}-{nonce}")            # 쿠키 없음 = 다른 브라우저
        r = client.get(f"/api/auth/kakao/callback?code=c&state={state}", follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        old = security.sign_state(f"{int(time.time()) - 3600}-{nonce}")        # 1시간 전에 시작한 로그인
        client.cookies.set("ck_oauth", nonce, path="/api/auth")
        r = client.get(f"/api/auth/kakao/callback?code=c&state={old}", follow_redirects=False)
        client.cookies.clear()
        self.assertEqual(r.status_code, 400)

    def test_화면에서_시작하지_않은_로그인은_거절(self):
        self.assertEqual(client.get("/api/auth/kakao/login", follow_redirects=False).status_code, 400)

    def test_설정_없으면_로그인_버튼은_안내(self):
        self.assertEqual(client.get("/api/auth/google/login?nonce=a1b2c3d4e5f60718", follow_redirects=False).status_code, 503)


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class Pages(unittest.TestCase):
    def test_화면_파일(self):
        self.assertIn("콕알림", client.get("/").text)
        self.assertIn("관리자", client.get("/admin").text)
        self.assertEqual(client.get("/docs").status_code, 200)


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class StoresConnected(unittest.TestCase):
    """준비 중이던 몰: 확인 결과대로 연결(젤리캣), 발매 소식 피드(스미스키·소니엔젤), 바로가기만(나머지)"""

    def test_몰_상태와_바로가기_주소(self):
        stores = {s["name"]: s for s in client.get("/api/stores").json()}
        jelly = stores["젤리캣 (영국)"]
        self.assertTrue(jelly["enabled"])
        self.assertEqual((jelly["currency"], jelly["site_url"]), ("GBP", "https://jellycat.com"))
        self.assertEqual(stores["스미스키"]["kind"], "brand")
        self.assertIn("403", stores["포켓몬센터 온라인"]["note"])
        self.assertTrue(all(s["site_url"].startswith("https://") for s in stores.values()))

    def test_파운드_견적과_품목별_관세(self):
        q = pricing.quote([{"price": 150}], "GBP", 1, "buy", {"JPY": 9.3, "USD": 1450, "GBP": 1850}, "apparel")
        self.assertEqual((q["country"], q["duty_rate"]), ("GB", 0.13))
        self.assertTrue(q["over_duty_free"])                                   # £150 ≈ $191 > $150
        self.assertEqual(q["duty_krw"], round((150 * 1850 + 27000) * 0.13))


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class Channels(unittest.TestCase):
    """알림 받는 곳: 텔레그램 · 디스코드 · 웹 푸시 · 카카오 알림톡"""

    def status(self, h):
        return {c["channel"]: c for c in client.get("/api/me/channels", headers=h).json()["channels"]}

    def test_처음에는_모두_연결_전(self):
        st = self.status(login("채널새내기"))
        self.assertEqual(set(st), {"telegram", "discord", "webpush", "kakao"})
        self.assertFalse(any(c["connected"] for c in st.values()))
        self.assertFalse(st["telegram"]["server_ready"])                       # 봇 토큰이 없음

    def test_카카오_알림톡은_동의가_있어야(self):
        h = login("알림톡")
        self.assertEqual(client.post("/api/me/kakao", json={"phone": "010-1234-5678", "consent": False},
                                     headers=h).status_code, 400)
        client.post("/api/me/kakao", json={"phone": "010-1234-5678", "consent": True}, headers=h)
        self.assertTrue(self.status(h)["kakao"]["connected"])
        with SessionLocal() as db:                                            # 번호는 암호문으로
            from backend.app.models import User
            row = db.query(User).filter_by(nickname="알림톡").one()
            self.assertNotIn("1234", row.phone_enc)
        with mock.patch.object(worker.monitor, "log") as log:                 # 가상 발송 = 콘솔에 기록
            r = client.post("/api/me/notify-test", headers=h).json()
        self.assertEqual(r["results"], [{"channel": "kakao", "label": "카카오 알림톡", "ok": True}])
        self.assertIn("010-****-5678", log.call_args.args[0])                 # 로그에도 가린 번호만
        client.patch("/api/me/channels", json={"kakao": False}, headers=h)    # 꺼 두면 안 보냄
        r = client.post("/api/me/notify-test", headers=h).json()
        self.assertEqual([x["channel"] for x in r["results"]], ["console"])

    def test_웹_푸시_구독과_사라진_구독_정리(self):
        h = login("푸시")
        self.assertEqual(len(client.get("/api/push/key").json()["public_key"]), 87)   # P-256 공개 열쇠 65바이트
        for bad_url in ("http://fcm.googleapis.com/fcm/send/x",          # https 아님
                        "https://127.0.0.1/admin",                       # 내부 주소 (SSRF)
                        "https://fcm.googleapis.com.evil.example/x",     # 이름만 비슷한 주소
                        "https://fcm.googleapis.com:8443/x"):            # 다른 포트
            bad = {"endpoint": bad_url, "keys": {"p256dh": "k", "auth": "a"}}
            self.assertEqual(client.post("/api/me/push", json=bad, headers=h).status_code, 422, bad_url)
        sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": "k", "auth": "a"}}
        client.post("/api/me/push", json=sub, headers=h)
        self.assertTrue(self.status(h)["webpush"]["connected"])
        with mock.patch.object(webpush, "send", side_effect=webpush.PushGone()):
            client.post("/api/me/notify-test", headers=h)
        self.assertFalse(self.status(h)["webpush"]["connected"])              # 사라진 브라우저는 지움

    def test_텔레그램_웹_계정_연결(self):
        h = login("텔레연결")
        r = client.post("/api/me/telegram/link", headers=h).json()
        self.assertTrue(r["url"].startswith("https://t.me/kokalim_test_bot?start="))
        msg = lambda chat, text: {"message": {"chat": {"id": chat, "type": "private"}, "from": {}, "text": text}}
        tap = lambda chat, data: {"callback_query": {"message": {"chat": {"id": chat, "type": "private"}}, "from": {}, "data": data}}
        with SessionLocal() as db:
            _, text, buttons = telegram_bot.handle_update(db, msg(777, f"/start {r['code']}"))
            self.assertIn("'텔레연결' 에 이 대화방을 연결할까요?", text)      # 바로 연결하지 않고 확인부터
            self.assertIsNone(crud.chat_owner(db, 777))
            _, done, _ = telegram_bot.handle_update(db, tap(777, buttons["inline_keyboard"][0][0]["callback_data"]))
            self.assertIn("텔레연결 님 계정과 연결", done)
            _, again, _ = telegram_bot.handle_update(db, tap(779, f"link:{r['code']}"))   # 같은 코드 두 번째
            self.assertIn("이미 썼거나", again)
            self.assertEqual(crud.chat_owner(db, 777).nickname, "텔레연결")
            _, bad, _ = telegram_bot.handle_update(db, msg(778, "/start 1-1-ab-forged"))
            self.assertIn("틀렸거나", bad)
        with mock.patch.object(notifier.settings, "telegram_token", "t"):
            self.assertTrue(self.status(h)["telegram"]["connected"])

    def test_다른_계정에_묶인_대화방은_알려_주고_확인(self):
        first, second = login("먼저연결"), login("나중연결")
        tap = lambda code: {"callback_query": {"message": {"chat": {"id": 880, "type": "private"}}, "from": {}, "data": f"link:{code}"}}
        with SessionLocal() as db:
            telegram_bot.handle_update(db, tap(client.post("/api/me/telegram/link", headers=first).json()["code"]))
            code = client.post("/api/me/telegram/link", headers=second).json()["code"]
            _, text, _ = telegram_bot.handle_update(db, {"message": {"chat": {"id": 880, "type": "private"}, "from": {},
                                                                     "text": f"/start {code}"}})
            self.assertIn("지금은 '먼저연결' 계정에 연결되어 있어요", text)
            _, no, _ = telegram_bot.handle_update(db, {"callback_query": {"message": {"chat": {"id": 880, "type": "private"}},
                                                                          "from": {}, "data": "nolink"}})
            self.assertIn("연결하지 않았어요", no)
            self.assertEqual(crud.chat_owner(db, 880).nickname, "먼저연결")   # 취소하면 그대로

    def test_남의_웹_푸시_구독은_가져갈_수_없음(self):
        owner, other = login("푸시주인"), login("푸시도둑")
        sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/owned", "keys": {"p256dh": "real-key", "auth": "real"}}
        client.post("/api/me/push", json=sub, headers=owner)
        stolen = dict(sub, keys={"p256dh": "fake", "auth": "fake"})          # 주소만 알아낸 경우
        self.assertEqual(client.post("/api/me/push", json=stolen, headers=other).status_code, 409)
        self.assertTrue(self.status(owner)["webpush"]["connected"])
        self.assertEqual(client.post("/api/me/push", json=sub, headers=other).status_code, 200)  # 같은 브라우저(열쇠 일치)
        self.assertFalse(self.status(owner)["webpush"]["connected"])


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class AIFeatures(unittest.TestCase):
    """AI 상품 도우미 — 실제 Claude API 는 부르지 않고 _call 을 바꿔치기. AI 가 없으면 규칙 기반"""

    def test_규칙_기반_상품_이해(self):
        info = ai.understand_product("ちいかわ ぬいぐるみS（うさぎ）", franchise_codes=["chiikawa"])
        self.assertEqual((info["source"], info["category"], info["characters"]), ("rule", "plush", ["chiikawa:usagi"]))
        self.assertEqual(ai.rule_category("BT21 KOYA Keyring"), "keychain")

    def test_AI_결과는_허용된_캐릭터만(self):
        fake = {"name_ko": "쿠로미 홀리데이 인형", "summary_ko": "겨울 한정 쿠로미 인형", "category": "plush",
                "weight_kg": 0.5, "characters": ["sanrio:kuromi", "chiikawa:usagi"]}
        with mock.patch.object(ai.settings, "ai_enabled", True), mock.patch.object(ai, "_call", return_value=fake):
            info = ai.understand_product("Holiday Plush", franchise_codes=["sanrio"])
        self.assertEqual(info["source"], "ai")
        self.assertEqual(info["characters"], ["sanrio:kuromi"])                 # 다른 브랜드 캐릭터는 버림
        self.assertEqual(info["name_ko"], "쿠로미 홀리데이 인형")

    def test_AI_오류면_규칙으로(self):
        with mock.patch.object(ai.settings, "ai_enabled", True), \
             mock.patch.object(ai, "_call", side_effect=ai.AIUnavailable("x")):
            self.assertEqual(ai.understand_product("Kuromi Plush", franchise_codes=["sanrio"])["source"], "rule")

    def test_말로_구독하기(self):
        h = login("말로구독")
        r = client.post("/api/ai/subscribe-intent", json={"text": "쿠로미랑 라부부 알려줘, 치이카와는 전부"},
                        headers=h).json()
        self.assertEqual(r["source"], "rule")
        self.assertIn("sanrio:kuromi", r["keys"])
        self.assertIn("popmart:labubu", r["keys"])
        self.assertIn("쿠로미(산리오)", r["labels"])

    def test_상품_주소로_신청서_채우기(self):
        h = login("링크분석")
        with SessionLocal() as db:                                            # 감시기가 이미 본 상품이라고 가정
            from backend.app.models import Store, Variant
            store = db.query(Store).filter_by(name="산리오 미국").one()
            p = crud.get_or_create_product(db, store, "cinnamoroll-tee")
            p.title = "Cinnamoroll Cloud T-Shirt"
            db.add(Variant(product_id=p.id, shop_variant_id="501", title="M", price_minor=3200, available=True))
            db.commit()
        r = client.post("/api/ai/analyze-link", json={"url": "https://www.sanrio.com/products/cinnamoroll-tee"},
                        headers=h).json()
        self.assertEqual((r["currency"], r["price"], r["category"], r["duty_rate"]), ("USD", 32.0, "apparel", 0.13))
        self.assertEqual(r["characters"], ["sanrio:cinnamoroll"])
        self.assertEqual(r["options"][0]["title"], "M")
        unknown = client.post("/api/ai/analyze-link", json={"url": "https://www.sanrio.com/products/none"}, headers=h)
        self.assertEqual(unknown.status_code, 409)                             # 정보가 없고 공식몰 접속 연락처도 없음
        other = client.post("/api/ai/analyze-link", json={"url": "https://example.com/products/x"}, headers=h)
        self.assertEqual(other.status_code, 400)

    def test_도우미_규칙_답변과_개인정보_제외(self):
        h = login("도우미")
        client.post("/api/orders", json=ORDER, headers=h)
        r = client.post("/api/ai/chat", json={"message": "관세는 어떻게 돼?"}, headers=h).json()
        self.assertEqual(r["source"], "rule")
        self.assertIn("$200", r["answer"])
        with SessionLocal() as db:
            from backend.app.models import User
            from backend.app.routes_ai import chat_context
            ctx = chat_context(db, db.query(User).filter_by(nickname="도우미").one())
        self.assertIn("Kuromi Plush", ctx)
        for secret in ("010-1234-5678", "P123456789012", "홍길동", "한강대로"):
            self.assertNotIn(secret, ctx)                                      # 주소·전화·통관부호는 AI 에 보내지 않음

    def test_키워드로_못_찾은_캐릭터는_AI_로_보충(self):
        with SessionLocal() as db:
            from backend.app.models import Store
            store = db.query(Store).filter_by(name="산리오 미국").one()
            ev = {"kind": "신상품", "handle": "mystery-box", "title": "Holiday Mystery Box", "characters": [],
                  "franchises": ["sanrio"], "variant_id": "9", "available": True, "price_minor": 2500, "tags": []}
            fake = {"name_ko": "홀리데이 미스터리 박스", "summary_ko": "", "category": "blindbox", "weight_kg": 0.3,
                    "characters": ["sanrio:kuromi"], "source": "ai"}
            with mock.patch.object(ai, "understand_product", return_value=fake):
                worker.save_event(db, store, ev, {"left": 1})
            self.assertEqual(ev["characters"], ["sanrio:kuromi"])                 # → 쿠로미 구독자에게 알림이 감
            self.assertEqual(ev["name_ko"], "홀리데이 미스터리 박스")
            self.assertIn("(홀리데이 미스터리 박스)", worker.monitor.format_message(dict(
                ev, store="산리오 미국", price="$25.00", product_url="u", cart_url=None, limited=False)))

    def test_너무_자주_부르면_잠깐_막음(self):
        h = login("많이부름")
        with mock.patch.object(ai, "LIMIT", 2):
            codes = [client.post("/api/ai/subscribe-intent", json={"text": "쿠로미"}, headers=h).status_code
                     for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class QuickFixes(unittest.TestCase):
    """바로 고친 것: 설정에서 빠진 몰 정리, 공지 목록, 신청 진행 알림"""

    def test_설정에서_빠진_몰은_정리(self):
        from backend.app.models import Store
        from backend.app.seed import seed
        with SessionLocal() as db:
            db.add(Store(name="젤리캣 미국", base_url="https://www.jellycat.com", currency="USD"))   # 예전 주소의 줄
            used = Store(name="사라진 몰", base_url="https://old-shop.example", currency="USD")
            db.add(used)
            db.flush()
            crud.get_or_create_product(db, used, "old-item")                # 상품 기록이 있는 몰
            db.commit()
            seed(db)
            names = [s.name for s in crud.list_stores(db)]
            self.assertNotIn("젤리캣 미국", names)
            self.assertIsNone(db.query(Store).filter_by(base_url="https://www.jellycat.com").first())   # 기록 없음 → 삭제
            kept = db.query(Store).filter_by(base_url="https://old-shop.example").one()                  # 기록 있음 → 숨김
            self.assertEqual((kept.enabled, kept.opts.get("retired")), (False, True))
            self.assertNotIn("사라진 몰", names)
            self.assertIn("사라진 몰", [s.name for s in crud.list_stores(db, include_retired=True)])
        real = [s for s in client.get("/api/stores").json() if s["base_url"].startswith("http")]
        self.assertEqual(len(real), 13)                                        # 설정의 13곳만 (테스트용 file: 상점 제외)

    def test_신청_진행_알림(self):
        h, admin = login("진행알림"), login("관리자3", admin=True)
        order = client.post("/api/orders", json=ORDER, headers=h).json()
        pay = client.post(f"/api/orders/{order['id']}/payments", headers=h).json()
        sent = []
        with mock.patch.object(notifier, "send", side_effect=lambda ch, u, text, link=None, db=None:
                               sent.append((u.nickname, ch, text, link)) or True):
            client.post(f"/api/orders/{order['id']}/payments/confirm",
                        json={"payment_key": pay["mock_payment_key"], "amount": pay["amount"]}, headers=h)
            client.post(f"/api/admin/orders/{order['id']}/status", json={"to_status": "purchased",
                        "memo": "공식몰 주문 완료!"}, headers=admin)
            client.post(f"/api/orders/{order['id']}/refund-request", headers=h)           # 고객이 직접 한 일
        texts = [t for n, _, t, _ in sent if n == "진행알림"]
        self.assertEqual(len(texts), 2)                                        # 결제 완료 + 현지 구매 (환불 요청은 X)
        self.assertIn(f"[신청 진행] {order['code']} · 결제 완료", texts[0])
        self.assertIn("메모: 공식몰 주문 완료!", texts[1])
        self.assertEqual(sent[0][3], "/#orders")
        for secret in ("010-1234-5678", "P123456789012", "홍길동", "한강대로"):
            self.assertNotIn(secret, "".join(texts))                           # 알림에 개인정보 없음

    def test_조용한_시간이면_진행_알림도_미룸(self):
        h, admin = login("밤손님"), login("관리자4", admin=True)
        client.patch("/api/me", json={"quiet_start": 0, "quiet_end": 23}, headers=h)
        order = client.post("/api/orders", json=ORDER, headers=h).json()
        with mock.patch.object(notifier, "send") as send:
            client.post(f"/api/orders/{order['id']}/cancel", headers=h)        # 고객 취소 → 알림 없음
            send.assert_not_called()
        o2 = client.post("/api/orders", json=ORDER, headers=h).json()
        pay = client.post(f"/api/orders/{o2['id']}/payments", headers=h).json()
        with mock.patch.object(notifier, "send") as send, \
             mock.patch.object(crud.monitor, "in_quiet_hours", return_value=True):
            client.post(f"/api/orders/{o2['id']}/payments/confirm",
                        json={"payment_key": pay["mock_payment_key"], "amount": pay["amount"]}, headers=h)
            send.assert_not_called()
        with SessionLocal() as db:
            from backend.app.models import Notification
            held = db.query(Notification).filter_by(order_id=o2["id"], status="held").count()
        self.assertEqual(held, 1)                                              # 워커가 아침에 보냄

    def test_공지_목록(self):
        with SessionLocal() as db:
            from backend.app.models import Announcement
            db.add(Announcement(feed_name="소니엔젤 발매 소식", guid="sa-cat-xmas", franchise_code="sonnyangel",
                                title="Cat Christmas Series 11/13 발매", url="https://www.sonnyangel.com/x"))
            db.commit()
        titles = [a["title"] for a in client.get("/api/announcements").json()]
        self.assertIn("Cat Christmas Series 11/13 발매", titles)


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class Account(unittest.TestCase):
    """내 정보 내려받기 · 회원 탈퇴 · 합산과세 경고 · 홈 화면 앱(PWA)"""

    def test_내_정보_내려받기(self):
        h = login("내려받기")
        client.post("/api/me/subscriptions", json={"key": "sanrio:kuromi"}, headers=h)
        client.post("/api/orders", json=ORDER, headers=h)
        r = client.get("/api/me/export", headers=h)
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["content-disposition"])
        data = r.json()
        self.assertEqual(data["profile"]["nickname"], "내려받기")
        self.assertIn("sanrio:kuromi", data["subscriptions"])
        self.assertEqual(data["orders"][0]["customs_code"], "P********9012")    # 파일에도 가린 값
        self.assertNotIn("P123456789012", r.text)

    def test_진행_중_신청이_있으면_탈퇴_보류(self):
        h = login("아직배송중")
        order = client.post("/api/orders", json=ORDER, headers=h).json()
        r = client.delete("/api/me", headers=h)
        self.assertEqual(r.status_code, 409)
        self.assertIn(order["code"], r.json()["detail"])
        client.post(f"/api/orders/{order['id']}/cancel", headers=h)             # 결제 전 취소하면
        self.assertEqual(client.delete("/api/me", headers=h).status_code, 204)  # 탈퇴 가능

    def test_탈퇴하면_개인정보는_지우고_주문_기록만_남김(self):
        h = login("떠나는팬")
        me = client.get("/api/me", headers=h).json()
        client.post("/api/me/subscriptions", json={"key": "chiikawa:usagi"}, headers=h)
        client.patch("/api/me", json={"discord_webhook": "https://discord.com/api/webhooks/1/x"}, headers=h)
        order = client.post("/api/orders", json=ORDER, headers=h).json()
        client.post(f"/api/orders/{order['id']}/cancel", headers=h)
        self.assertEqual(client.delete("/api/me", headers=h).status_code, 204)
        self.assertEqual(client.get("/api/me", headers=h).status_code, 401)     # 예전 토큰은 더 못 씀
        with SessionLocal() as db:
            user = db.get(User, me["id"])
            self.assertEqual((user.nickname, user.provider, user.email, user.discord_webhook),
                             ("탈퇴한 회원", "deleted", None, None))
            self.assertEqual(user.subscriptions, [])
            self.assertIsNotNone(db.get(Order, order["id"]))                    # 거래 기록은 법정 보관
        again = client.get("/api/me", headers=login("떠나는팬")).json()          # 같은 닉네임으로 다시 오면
        self.assertNotEqual(again["id"], me["id"])                              # 완전히 새 계정

    def test_합산과세_경고(self):
        h = login("합배송")
        client.post("/api/orders", json=ORDER, headers=h)                       # 미국 $50 + 현지 배송 $8, 아직 출발 전
        small = client.get("/api/me/duty-check", params={"currency": "USD", "goods_usd": 100}, headers=h).json()
        self.assertFalse(small["combined_over"])                                # 약 $158 → 한도 $200 이하
        big = client.get("/api/me/duty-check", params={"currency": "USD", "goods_usd": 180}, headers=h).json()
        self.assertEqual(big["limit_usd"], 200)
        self.assertTrue(big["combined_over"])                                   # 혼자는 면세, 합치면 초과
        self.assertEqual(len(big["pending"]), 1)
        alone = client.get("/api/me/duty-check", params={"currency": "USD", "goods_usd": 250}, headers=h).json()
        self.assertEqual((alone["alone_over"], alone["combined_over"]), (True, False))   # 이미 넘으면 견적이 알려 줌
        jp = client.get("/api/me/duty-check", params={"currency": "JPY", "goods_usd": 140}, headers=h).json()
        self.assertEqual((jp["pending"], jp["combined_over"]), ([], False))     # 다른 나라 신청은 안 합침
        self.assertEqual(client.get("/api/me/duty-check", params={"currency": "XXX", "goods_usd": 1},
                                    headers=h).status_code, 400)

    def test_홈_화면_앱(self):
        m = client.get("/manifest.webmanifest")
        self.assertEqual(m.status_code, 200)
        self.assertEqual(m.json()["display"], "standalone")
        for icon in m.json()["icons"]:
            self.assertEqual(client.get(icon["src"]).headers["content-type"], "image/png")
        self.assertEqual(client.get("/icons/apple-touch-icon.png").status_code, 200)
        self.assertIn('rel="manifest"', client.get("/").text)


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class PriceWatch(unittest.TestCase):
    """찜 상품 가격: 기록 → 최저가 → 인하 알림(목표 가격·알림 종류 설정)"""
    tearDown, sender = Worker.tearDown, Worker.sender

    def setUp(self):
        Worker.setUp(self)
        self.options, self.store.options = self.store.options, '{"shop_url": "https://price.test"}'   # 진짜 몰과 주소가 겹치지 않게
        self.db.commit()
        self.addCleanup(self.restore)

    def restore(self):
        with SessionLocal() as db:
            db.get(Store, self.store.id).options = self.options
            db.commit()

    def check(self, price, available=True):
        product = {"handle": "p1", "title": "ちいかわ ぬいぐるみ", "tags": [],
                   "variants": [{"id": 77, "title": "Default Title", "price": price, "available": available}]}
        self.sent.clear()
        with mock.patch.object(worker.monitor, "read_product", return_value=product), \
             mock.patch.object(worker.monitor, "check_new_products"):
            worker.run_once(self.db, sender=self.sender)
        return {name for name, _, text in self.sent if "가격인하" in text}

    def test_가격_인하_알림과_목표_가격(self):
        fans = {n: login(n) for n in ("아무때나", "목표있음", "가격알림끔")}
        for h in fans.values():
            watch = client.post("/api/me/watches", json={"url": "https://price.test/products/p1"}, headers=h).json()
        url = f"/api/me/watches/{watch['product_id']}"
        self.assertEqual(client.patch(url, json={"target_price": 1500}, headers=fans["목표있음"]).json()["target_minor"], 150000)
        self.assertFalse(client.patch("/api/me/alerts", json={"price": False}, headers=fans["가격알림끔"]).json()["price"])

        self.assertEqual(self.check(198000), set())                      # 첫 확인은 기준선
        self.assertEqual(self.check(198000), set())                      # 그대로
        self.assertEqual(self.check(180000), {"아무때나"})                 # 내렸지만 목표(¥1,500)보다 비쌈
        self.assertEqual(self.check(200000), set())                      # 오른 건 알리지 않음
        self.assertEqual(self.check(140000), {"아무때나", "목표있음"})
        self.assertEqual(self.check(100000, available=False), set())     # 품절이면 싸도 못 삼

        mine = client.get("/api/me/watches", headers=fans["아무때나"]).json()[0]
        self.assertEqual((mine["price_minor"], mine["lowest_minor"], mine["available"]), (100000, 100000, False))
        self.assertEqual([p["price_minor"] for p in mine["prices"]], [198000, 180000, 200000, 140000, 100000])
        event = next(e for e in client.get("/api/events").json() if e["kind"] == "price")
        self.assertEqual((event["old_price_minor"], event["title"]), (200000, "ちいかわ ぬいぐるみ"))
        self.assertIsNone(client.patch(url, json={"target_price": None}, headers=fans["목표있음"]).json()["target_minor"])
        self.assertEqual(client.patch(url, json={"target_price": 1}, headers=login("안찜함")).status_code, 404)
        self.assertTrue(client.get("/api/trending").json()["products"])


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 미설치")
class CalendarAndInbox(unittest.TestCase):
    def test_공지_제목에서_날짜_찾기(self):
        today = date(2026, 12, 15)
        for title, expected in {
            "【抽選販売】12月20日(土) 受付開始": date(2026, 12, 20),
            "受注 11/20(金)〜12/25(金)": date(2026, 12, 25),              # 이미 시작했으면 다음 날짜(마감)
            "1月5日 発売": date(2027, 1, 5),                             # 연말에 본 1월 = 내년
            "New arrivals December 20, 2026": date(2026, 12, 20),
            "Cat Series 11월 13일 동시 발매": date(2026, 11, 13),
            "1/2 scale figure": None, "Marble 12 pack": None, "13月40日": None, "": None,
        }.items():
            self.assertEqual(find_release_date(title, today), expected, title)

    def test_캘린더와_내_일정(self):
        h, other = login("일정러"), login("일정남")
        with SessionLocal() as db:
            db.add(Announcement(feed_name="t", guid="cal-1", franchise_code="sanrio", title="쿠로미 발매",
                                release_on=date(2030, 2, 28)))
            db.commit()
        rows = client.get("/api/calendar?year=2030&month=2").json()
        self.assertEqual([(r["title"], r["release_on"]) for r in rows], [("쿠로미 발매", "2030-02-28")])
        self.assertEqual(client.get("/api/calendar?year=2030&month=3").json(), [])
        self.assertEqual(client.get("/api/calendar?year=2030&month=13").status_code, 422)
        memo = client.post("/api/me/memos", json={"day": "2030-02-01", "title": "팝업스토어"}, headers=h).json()
        self.assertEqual(client.delete(f"/api/me/memos/{memo['id']}", headers=other).status_code, 404)   # 남의 일정
        self.assertEqual(client.get("/api/me/memos", headers=other).json(), [])
        self.assertEqual(client.delete(f"/api/me/memos/{memo['id']}", headers=h).status_code, 204)

    def test_아침_요약은_하루_한_번_구독한_브랜드만(self):
        h, other = login("아침형"), login("다른브랜드")
        client.post("/api/me/subscriptions", json={"key": "bt21:koya"}, headers=h)
        client.post("/api/me/subscriptions", json={"key": "tokidoki:*"}, headers=other)
        client.post("/api/me/memos", json={"day": "2031-05-11", "title": "예약 마감"}, headers=h)
        with SessionLocal() as db:
            db.add(Announcement(feed_name="t", guid="cal-2", franchise_code="bt21", title="코야 인형",
                                release_on=date(2031, 5, 10)))
            db.commit()
            users = db.query(User).all()
            nine = datetime(2031, 5, 10, 9, 5, tzinfo=KST)
            self.assertEqual(worker.morning_digest(db, users, nine - timedelta(hours=1)), 0)   # 아직 8시
            self.assertEqual(worker.morning_digest(db, users, nine), 1)
            self.assertEqual(worker.morning_digest(db, users, nine), 0)                        # 같은 날 두 번 안 보냄
        box = client.get("/api/me/inbox", headers=h).json()
        self.assertEqual((box["unread"], box["items"][0]["kind"]), (1, "release"))
        self.assertIn("오늘 · 코야 인형", box["items"][0]["body"])
        self.assertIn("내일 · 예약 마감", box["items"][0]["body"])
        self.assertEqual(client.get("/api/me/inbox", headers=other).json()["items"], [])

        client.post("/api/me/inbox/read", json={"until": box["items"][0]["created_at"]}, headers=h)
        self.assertEqual(client.get("/api/me/inbox", headers=h).json()["unread"], 0)

    def test_여러_채널로_보낸_알림은_한_줄(self):
        h = login("채널둘")
        user_id = client.get("/api/me", headers=h).json()["id"]
        with SessionLocal() as db:
            for channel in ("telegram", "discord"):
                db.add(Notification(user_id=user_id, channel=channel, text="제목\n내용", status="sent"))
            db.commit()
        box = client.get("/api/me/inbox", headers=h).json()
        self.assertEqual((box["unread"], len(box["items"]), len(box["items"][0]["channels"])), (1, 1, 2))

    def test_조용한_시간은_한국_시간(self):
        h = login("한국시간")
        client.patch("/api/me", json={"quiet_start": 0, "quiet_end": 7}, headers=h)
        user_id = client.get("/api/me", headers=h).json()["id"]
        with SessionLocal() as db:                         # UTC 20시 = 한국 새벽 5시 (서버 시간대와 상관없이)
            crud.notify_user(db, db.get(User, user_id), "t", now=datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc))
            self.assertEqual([n.status for n in db.query(Notification).filter_by(user_id=user_id)], ["held"])

    def test_컬렉션과_탈퇴(self):
        h, other = login("수집가"), login("수집가아님")
        body = {"title": "쿠로미 인형", "character_key": "sanrio:kuromi", "price_krw": 32000, "bought_on": "2026-12-01"}
        item = client.post("/api/me/collection", json=body, headers=h).json()
        self.assertEqual(client.post("/api/me/collection", json=body | {"price_krw": -1}, headers=h).status_code, 422)
        self.assertEqual(client.delete(f"/api/me/collection/{item['id']}", headers=other).status_code, 404)
        self.assertEqual(client.get("/api/me/export", headers=h).json()["collection"][0]["price_krw"], 32000)
        user_id = client.get("/api/me", headers=h).json()["id"]
        self.assertEqual(client.delete("/api/me", headers=h).status_code, 204)
        with SessionLocal() as db:
            self.assertEqual(db.get(User, user_id).collection, [])

    def test_텔레그램_단체방에서는_계정을_못_건드림(self):
        with SessionLocal() as db:
            user = telegram_bot.get_user(db, -903, "예전 단체방")                   # 예전에 단체방으로 만들어진 계정
            for kind in ("group", "supergroup", None):
                chat = {"id": -903, "type": kind}
                tap = {"callback_query": {"message": {"chat": chat}, "from": {}, "data": f"del:{user.id}"}}
                self.assertEqual(telegram_bot.handle_update(db, tap)[1], telegram_bot.PRIVATE_ONLY)
                say = lambda text: telegram_bot.handle_update(db, {"message": {"chat": chat, "from": {}, "text": text}})
                self.assertEqual(say("/delete")[1:], (telegram_bot.PRIVATE_ONLY, None))
                self.assertIsNone(say("안녕"))
            self.assertIsNotNone(crud.chat_owner(db, -903))

    def test_텔레그램_탈퇴는_버튼으로_확인(self):
        with SessionLocal() as db:
            reply, buttons = telegram_bot.handle_text(db, 901, "텔레", "/delete")
            yes = buttons["inline_keyboard"][0][0]["callback_data"]
            self.assertIsNotNone(crud.chat_owner(db, 901))                       # 명령만으로는 안 지워짐
            self.assertIn("이제 쓸 수 없어요", telegram_bot.handle_callback(db, 902, "남", yes)[0])   # 다른 대화방
            self.assertIn("탈퇴했어요", telegram_bot.handle_callback(db, 901, "텔레", yes)[0])
            self.assertIsNone(crud.chat_owner(db, 901))


if __name__ == "__main__":
    unittest.main()
