"""백엔드(FastAPI) 테스트. 메모리 DB 를 쓰므로 파일이 생기지 않습니다.
실행: python -m unittest discover tests -v   (fastapi 가 없으면 이 파일의 테스트는 건너뜀)"""
import os
import sqlite3
import tempfile
import time
import unittest
import warnings
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
_UPLOADS = tempfile.mkdtemp(prefix="kokalim-test-")
# backend 를 불러오기 '전에' 설정해야 함 (설정은 불러올 때 한 번 읽힘)
os.environ.update({"DATABASE_URL": "sqlite://", "UPLOAD_DIR": _UPLOADS, "DEV_LOGIN": "1", "PG_PROVIDER": "mock",
                   "SECRET_KEY": "test-secret", "DISCORD_WEBHOOK": "", "TELEGRAM_BOT_TOKEN": "",
                   "JUSO_ENG_API_KEY": "", "LIVE_EXCHANGE": "0", "MONITOR_CONTACT": ""})

try:
    from fastapi.testclient import TestClient

    from backend.app import address, crud, order_flow, pricing, security, telegram_bot, worker
    from backend.app.database import Base, SessionLocal
    from backend.app.main import app
    from backend.app.models import Notification, Order, StockEvent, Store, StoreFranchise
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

    def sender(self, channel, user, text):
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
        self.db.add(Notification(event_id=event.id, user_id=user_id, channel="console", text="t", status="held"))
        self.db.commit()
        noon = datetime.now(timezone.utc).astimezone().replace(hour=12).astimezone(timezone.utc)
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
        return {"message": {"chat": {"id": chat}, "from": {"first_name": "토끼"}, "text": text}}

    def test_가입_구독_찜(self):
        chat, text, _ = telegram_bot.handle_update(self.db, self.msg("/start"))
        self.assertEqual(chat, 555)
        self.assertIn("/brands", text)
        _, _, buttons = telegram_bot.handle_update(self.db, self.msg("/brands"))
        self.assertIn({"text": "산리오", "callback_data": "b:sanrio"}, [r[0] for r in buttons["inline_keyboard"]])
        cb = {"callback_query": {"message": {"chat": {"id": 555}}, "from": {"first_name": "토끼"},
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


if __name__ == "__main__":
    unittest.main()
