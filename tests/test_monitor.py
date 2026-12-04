"""재입고 감시기 단위 테스트. 실행: python -m unittest discover tests -v"""
import os
import sys
import time
import unittest
import urllib.error
import warnings
from pathlib import Path
from unittest import mock


def setUpModule():
    # 테스트에서 만든 가짜 HTTP 오류 객체가 닫히지 않았다는 경고(실제 문제 아님)는 숨김.
    # (unittest 가 실행을 시작할 때 경고 설정을 다시 하므로, 파일 맨 위가 아니라 여기서 해야 함)
    warnings.filterwarnings("ignore", category=ResourceWarning)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "monitor"))
import monitor  # noqa: E402

SHOP = "https://chiikawamarket.jp"
BEFORE = {"name": "테스트몰", "url": "file:mock/before/chiikawa", "shop_url": SHOP,
          "currency": "JPY", "franchises": ["chiikawa"]}
AFTER = dict(BEFORE, url="file:mock/after/chiikawa")     # 같은 상점(같은 이름)의 '나중' 모습
US_SHOP = "https://www.sanrio.com"
US_BEFORE = {"name": "미국몰", "url": "file:mock/before/sanrio", "shop_url": US_SHOP,
             "currency": "USD", "franchises": ["sanrio"]}
US_AFTER = dict(US_BEFORE, url="file:mock/after/sanrio")
STORES = [BEFORE, US_BEFORE]
WATCHED = {"4570000000001", "4570000000003", "4570000000004"}
NO_ENV_HOOK = {"DISCORD_WEBHOOK": ""}   # 내 PC 에 환경변수가 있어도 테스트 중에 진짜로 보내지 않게
CHIIKAWA = ["chiikawa"]


def run_checks(store, st, watched=WATCHED):
    """신상품·재입고 확인을 한 번 돌리고 이벤트 목록을 돌려줍니다."""
    events = []
    monitor.check_new_products(store, "", st, events)
    monitor.check_watched(store, "", st, watched, events)
    return events


def http_error(code, retry_after=None):
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError("https://example.com", code, "err", headers, None)


def event(kind, characters=(), handle="h1", store="테스트몰", franchises=None):
    characters = list(characters)
    if franchises is None:
        franchises = sorted({c.split(":")[0] for c in characters})
    return {"kind": kind, "store": store, "title": "t", "price": "¥100", "characters": characters,
            "franchises": franchises, "handle": handle, "product_url": "u", "cart_url": "c",
            "limited": False, "available": True}


class Output(unittest.TestCase):
    def test_이모지와_기호를_찍어도_멈추지_않음(self):
        # Windows(cp949)에서 출력을 파이프로 보내면 예전에는 여기서 UnicodeEncodeError 가 났음
        monitor.log("🔔 — ちいかわ　テスト")


class DetectCharacters(unittest.TestCase):
    def test_브랜드명은_캐릭터로_치지_않음(self):
        p = {"title": "ちいかわ マスコット ハチワレ", "tags": ["ちいかわ"]}
        self.assertEqual(monitor.detect_characters(p, CHIIKAWA), ["chiikawa:hachiware"])

    def test_전각_공백_뒤의_브랜드명도_제외(self):
        p = {"title": "ちいかわ　マスコット ハチワレ", "tags": ["ちいかわ"]}
        self.assertEqual(monitor.detect_characters(p, CHIIKAWA), ["chiikawa:hachiware"])

    def test_제목_안의_치이카와는_캐릭터로_인식(self):
        p = {"title": "ちいかわ ちいかわクリニック ウェア", "tags": ["ちいかわ"]}
        self.assertIn("chiikawa:chiikawa", monitor.detect_characters(p, CHIIKAWA))

    def test_여러_캐릭터(self):
        p = {"title": "ちいかわ うさぎ&ラッコ ポーチ", "tags": []}
        self.assertEqual(sorted(monitor.detect_characters(p, CHIIKAWA)), ["chiikawa:rakko", "chiikawa:usagi"])

    def test_문자열_태그도_처리(self):
        p = {"title": "x", "tags": "ちいかわ, ハチワレ, 数量制限"}
        self.assertEqual(monitor.detect_characters(p, CHIIKAWA), ["chiikawa:hachiware"])
        self.assertIn("数量制限", monitor.get_tags(p))

    def test_브랜드를_안_주면_모든_브랜드에서_찾음(self):
        p = {"title": "Hello Kitty and Friends x tokidoki Unicorno Plush", "tags": []}
        self.assertEqual(sorted(monitor.detect_characters(p)), ["sanrio:hello_kitty", "tokidoki:unicorno"])


class DetectCharactersGlobal(unittest.TestCase):
    """2026-12 각 공식몰 사이트맵에서 가져온 실제 영어 상품명으로 확인."""
    CASES = [
        (["sanrio"], "Kuromi x F1 ACADEMY Rhinestone Tee (Black)", ["sanrio:kuromi"]),
        (["sanrio"], "Hello Kitty and Friends Holiday Plush", ["sanrio:hello_kitty"]),
        (["tokidoki", "sanrio"], "Hello Kitty and Friends x tokidoki Cinnamoroll Blind Box",
         ["sanrio:cinnamoroll", "sanrio:hello_kitty"]),
        (["tokidoki"], "Unicorno Die Cut Sticker", ["tokidoki:unicorno"]),
        (["bt21", "linefriends"], "BT21 MANG BABY K-Edition Acrylic Stand Ver.2", ["bt21:mang"]),
        (["bt21", "linefriends"], "BT21 Mango Smoothie Tumbler", []),                     # MANG ≠ Mango
        (["bt21", "linefriends"], "LINE FRIENDS BROWN Tissue Cover", ["linefriends:brown"]),
        (["bt21", "linefriends"], "LINE FRIENDS minini Tote Bag (Brown)", ["linefriends:minini"]),  # 색 Brown 은 X
        (["nagano", "chiikawa"], "ナガノキャラクターズ お財布（くま ブラック）", ["nagano:kuma"]),
    ]

    def test_실제_상품명(self):
        for brands, title, expected in self.CASES:
            with self.subTest(title=title):
                self.assertEqual(sorted(monitor.detect_characters({"title": title, "tags": []}, brands)), expected)

    def test_산리오_태그의_Character_표시도_읽음(self):
        p = {"title": "Holiday Reindeer Hoodie", "tags": ["Apparel", "Character:My Melody"]}
        self.assertEqual(monitor.detect_characters(p, ["sanrio"]), ["sanrio:my_melody"])

    def test_캐릭터_이름표(self):
        self.assertEqual(monitor.character_label("sanrio:kuromi"), "쿠로미(산리오)")
        self.assertEqual(monitor.character_label("chiikawa:chiikawa"), "치이카와")   # 같은 이름은 한 번만
        self.assertEqual(monitor.character_label("unknown:x"), "unknown:x")

    def test_브랜드_사전_형식(self):
        for fcode, franchise in monitor.FRANCHISES.items():
            for ccode, character in franchise["characters"].items():
                with self.subTest(character=f"{fcode}:{ccode}"):
                    self.assertTrue(character["name_ko"] and character["keywords"])
                    self.assertRegex(character["color"], r"^#[0-9a-f]{6}$")


class DetectCharactersRealTitles(unittest.TestCase):
    """2026-12 치이카와 마켓 사이트맵에서 가져온 실제 상품명으로 확인."""
    CASES = [
        ("ちいかわ てくびまくらぬいぐるみ（ちいかわ）", ["chiikawa"]),         # 전각 괄호 안 캐릭터
        ("ちいかわ飯店 クリアファイル（ネオン）", []),                         # 시리즈명은 캐릭터 아님
        ("ちいかわ飯店 ジョッキグラス（うさぎ）", ["usagi"]),
        ("ちいかわ飯店 アクリルキーホルダー（出前ハチワレ）", ["hachiware"]),
        ("ちいかわらんど Tシャツ ちいかわらんど2022 ホワイト", []),           # 시리즈명이 중간에 또 나와도
        ("【予約】ちいかわ ひんやりハンカチ", []),                            # 앞머리 표시 + 캐릭터 없음
        ("ちいかわのマフラータオル（ハチワレ）", ["hachiware"]),               # 'ちいかわの' 접두어
        ("ちいかわ　ぷちミニマスコット　ちいかわ", ["chiikawa"]),              # 끝에 붙은 진짜 캐릭터
        ("ちいかわ 3連アクリルキーホルダー（モモンガ／くりまんじゅう／ラッコ）",
         ["momonga", "kurimanju", "rakko"]),
    ]

    def test_실제_상품명(self):
        for title, expected in self.CASES:
            with self.subTest(title=title):
                found = monitor.detect_characters({"title": title, "tags": ["ちいかわ"]}, CHIIKAWA)
                self.assertEqual(found, [f"chiikawa:{c}" for c in expected])


class Helpers(unittest.TestCase):
    def test_상품_주소를_handle로(self):
        for text in ["4589468448334", f"{SHOP}/products/4589468448334",
                     f"{SHOP}/ko/products/4589468448334?variant=1", " 4589468448334.js "]:
            with self.subTest(text=text):
                self.assertEqual(monitor.to_handle(text), "4589468448334")

    def test_가격_표시(self):
        self.assertEqual(monitor.format_price(198000), "¥1,980")            # .js 는 100배 정수
        self.assertEqual(monitor.format_price("1980"), "¥1,980")            # 문자열은 원래 단위
        self.assertEqual(monitor.format_price(5500, "USD"), "$55.00")       # 달러는 센트까지
        self.assertEqual(monitor.format_price(1695, "USD"), "$16.95")
        self.assertEqual(monitor.format_price(1000, "XYZ"), "XYZ 10.00")    # 모르는 통화는 코드 그대로

    def test_사이트맵_목차에서_상품_사이트맵만_번호순(self):
        index = (MOCK_INDEX := (ROOT / "monitor/mock/before/chiikawa/sitemap.xml").read_text(encoding="utf-8"))
        maps = monitor.product_sitemaps(index)
        self.assertEqual([n for n, _ in maps], [1, 2])             # pages, /ko/ 사본은 빠짐
        self.assertTrue(maps[-1][1].startswith("/sitemap_products_2.xml?from="))
        self.assertIn("sitemap_products", MOCK_INDEX)

    def test_상품_사이트맵에서_handle_꺼내기(self):
        xml = (ROOT / "monitor/mock/before/chiikawa/sitemap_products_2.xml").read_text(encoding="utf-8")
        self.assertEqual(monitor.product_handles(xml),
                         ["4570000000001", "4570000000002", "4570000000003", "4570000000004"])

    def test_DOCTYPE이_든_XML은_거부(self):
        with self.assertRaises(ValueError):
            monitor.parse_xml('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaa">]><x>&a;</x>')


class Checks(unittest.TestCase):
    def test_첫_실행은_알림_없이_기준선만(self):
        st = {}
        self.assertEqual(run_checks(BEFORE, st), [])
        self.assertEqual(len(st["known"]), 4)
        self.assertEqual(st["variants"]["10"], False)

    def test_재입고와_신상품_감지(self):
        st = {}
        run_checks(BEFORE, st)
        events = run_checks(AFTER, st)
        self.assertEqual(sorted(e["kind"] for e in events), ["신상품", "신상품", "재입고", "재입고", "재입고"])

        usagi = next(e for e in events if e["kind"] == "재입고" and "chiikawa:usagi" in e["characters"])
        self.assertTrue(usagi["limited"])
        self.assertEqual(usagi["price"], "¥1,980")
        self.assertEqual(usagi["cart_url"], f"{SHOP}/cart/10:1")

        wear = next(e for e in events if e["handle"] == "4570000000003")
        self.assertTrue(wear["title"].endswith("/ L"))             # 옵션 L 만 재입고

        new = {e["handle"]: e["characters"] for e in events if e["kind"] == "신상품"}
        self.assertEqual(new, {"4570000000005": ["chiikawa:hachiware"], "4570000000006": []})
        # 캐릭터를 못 찾아도 한 브랜드만 파는 상점이면 그 브랜드 상품으로 봄 ('chiikawa:*' 구독자에게 감)
        no_char = next(e for e in events if e["handle"] == "4570000000006")
        self.assertEqual(no_char["franchises"], ["chiikawa"])

    def test_변화_없으면_알림_없음(self):
        st = {}
        run_checks(BEFORE, st)
        run_checks(AFTER, st)
        self.assertEqual(run_checks(AFTER, st), [])

    def test_찜하지_않은_상품은_재고를_확인하지_않음(self):
        st = {}
        with mock.patch.object(monitor, "read_product", wraps=monitor.read_product) as read:
            run_checks(BEFORE, st)                                 # 첫 실행: 사이트맵만 + 찜 3개
        self.assertEqual(sorted(c.args[1] for c in read.call_args_list), sorted(WATCHED))

    def test_신상품이_많으면_나눠서_확인(self):
        st = {}
        run_checks(BEFORE, st, watched=set())
        with mock.patch.object(monitor, "MAX_NEW_PER_RUN", 1):
            first = run_checks(AFTER, st, watched=set())
            second = run_checks(AFTER, st, watched=set())
            third = run_checks(AFTER, st, watched=set())
        self.assertEqual((len(first), len(second), len(third)), (1, 1, 0))

    def test_찜_상품이_많으면_돌아가며_확인(self):
        st = {}
        seen = []
        with mock.patch.object(monitor, "WATCH_PER_RUN", 2), \
             mock.patch.object(monitor, "read_product", side_effect=lambda s, h, c: seen.append(h)):
            for _ in range(3):
                monitor.check_watched(BEFORE, "", st, WATCHED, [])
        self.assertEqual(seen, ["4570000000001", "4570000000003", "4570000000004",
                                "4570000000001", "4570000000003", "4570000000004"])

    def test_도중에_막혀도_찾은_이벤트와_기억은_남음(self):
        st = {}
        run_checks(BEFORE, st, watched=set())
        real = monitor.read_product
        calls = []

        def busy_on_second(store, handle, contact):
            calls.append(handle)
            if len(calls) == 2:
                raise http_error(429)
            return real(store, handle, contact)

        events = []
        with mock.patch.object(monitor, "read_product", side_effect=busy_on_second):
            with self.assertRaises(urllib.error.HTTPError):
                monitor.check_new_products(AFTER, "", st, events)
        self.assertEqual(len(events), 1)                           # 첫 번째 신상품은 알릴 수 있음
        self.assertIn(calls[0], st["known"])                       # 다시 알리지 않도록 기억함
        self.assertNotIn(calls[1], st["known"])                    # 못 본 상품은 다음 회차에 다시

    def test_마지막_사이트맵이_바뀌면_앞_파일도_읽음(self):
        index = """<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <sitemap><loc>https://x.jp/sitemap_products_1.xml</loc></sitemap>
          <sitemap><loc>https://x.jp/sitemap_products_2.xml</loc></sitemap></sitemapindex>"""
        urlset = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>'
        read = []

        def fake_read(store, path, contact):
            read.append(path)
            return index if path == "/sitemap.xml" else urlset

        with mock.patch.object(monitor, "read_url", side_effect=fake_read):
            monitor.check_new_products(BEFORE, "", {"known": [], "sitemap_n": 1}, [])
        self.assertEqual(read, ["/sitemap.xml", "/sitemap_products_1.xml", "/sitemap_products_2.xml"])


@mock.patch.dict(os.environ, NO_ENV_HOOK)
@mock.patch.object(monitor.time, "sleep")     # 테스트 중에는 실제로 기다리지 않음
class Notify(unittest.TestCase):
    def test_신상품은_캐릭터_구독자에게(self, _sleep):
        subs = [{"name": "A", "characters": ["chiikawa:usagi"]},
                {"name": "B", "characters": ["chiikawa:hachiware"]},
                {"name": "C", "characters": ["all"]},
                {"name": "D", "characters": ["usagi"]},            # 예전 형식(브랜드 없이)도 그대로 동작
                {"name": "E", "characters": ["chiikawa:*"]},       # 치이카와 상품 전부
                {"name": "F", "characters": ["sanrio:*"]}]         # 다른 브랜드는 X
        self.assertEqual(monitor.notify([event("신상품", ["chiikawa:usagi"])], subs, [], STORES), 4)

    def test_캐릭터를_못_찾은_신상품은_브랜드_전체_구독자에게(self, _sleep):
        subs = [{"name": "A", "characters": ["chiikawa:*"]}, {"name": "B", "characters": ["chiikawa:usagi"]}]
        ev = event("신상품", [], franchises=["chiikawa"])
        self.assertEqual(monitor.notify([ev], subs, [], STORES), 1)

    def test_재입고는_그_상품을_찜한_사람에게만(self, _sleep):
        subs = [{"name": "A", "characters": ["chiikawa:usagi"], "watch": [f"{SHOP}/products/h1"]},
                {"name": "B", "characters": ["chiikawa:usagi"]},   # 캐릭터는 같아도 찜 안 했으면 X
                {"name": "C", "characters": [], "watch": ["h1"]}]   # handle 만 쓰면 첫 번째 상점
        with mock.patch.object(monitor, "log") as log:
            self.assertEqual(monitor.notify([event("재입고", ["chiikawa:usagi"], "h1")], subs, [], STORES), 2)
        names = [c.args[0] for c in log.call_args_list]
        self.assertTrue(any("A 님" in n for n in names) and any("C 님" in n for n in names))

    def test_다른_몰의_같은_handle은_헷갈리지_않음(self, _sleep):
        subs = [{"name": "A", "watch": [f"{US_SHOP}/products/h1"]},   # 미국 산리오의 h1 만 찜
                {"name": "B", "watch": [f"{SHOP}/products/h1"]}]      # 치이카와 마켓의 h1 만 찜
        us_event = event("재입고", [], "h1", store="미국몰")
        with mock.patch.object(monitor, "log") as log:
            self.assertEqual(monitor.notify([us_event], subs, [], STORES), 1)
        self.assertTrue(any("A 님" in c.args[0] for c in log.call_args_list))

    def test_찜_목록을_상점별로_나눔(self, _sleep):
        user = {"watch": [f"{SHOP}/products/a", "b", "https://www.sanrio.com/products/c",
                          "https://unknown-shop.com/products/d", " "]}         # 설정에 없는 몰은 무시
        self.assertEqual(monitor.watch_list(user, STORES), {("테스트몰", "a"), ("테스트몰", "b"), ("미국몰", "c")})

    def test_같은_채널에는_한_번만_보냄(self, _sleep):
        subs = [{"name": "A", "characters": ["usagi"], "discord_webhook": "h1"},
                {"name": "B", "characters": ["usagi"], "discord_webhook": "h1"},
                {"name": "C", "characters": ["usagi"], "discord_webhook": "h2"}]
        with mock.patch.object(monitor, "send_discord") as send:
            self.assertEqual(monitor.notify([event("신상품", ["chiikawa:usagi"])], subs, [], STORES), 3)
        self.assertEqual(sorted(c.args[0] for c in send.call_args_list), ["h1", "h2"])

    def test_전송_실패는_보낸_것으로_세지_않고_다음에_다시_보냄(self, _sleep):
        subs = [{"name": "A", "characters": ["usagi"], "discord_webhook": "h1"},
                {"name": "B", "characters": ["usagi"], "discord_webhook": "h1"}]
        outbox = []
        with mock.patch.object(monitor, "send_discord", side_effect=OSError("연결 끊김")):
            self.assertEqual(monitor.notify([event("신상품", ["chiikawa:usagi"])], subs, outbox, STORES), 0)
        self.assertEqual(len(outbox), 1)            # 같은 채널이므로 다시 보낼 것도 1건

        with mock.patch.object(monitor, "send_discord") as send:
            monitor.flush_outbox(outbox, subs)
        send.assert_called_once()
        self.assertEqual(outbox, [])

    def test_디스코드_429면_기다렸다가_한_번_더(self, sleep):
        with mock.patch.object(monitor, "send_discord", side_effect=[http_error(429, "3"), None]):
            self.assertTrue(monitor.try_send("h1", "msg"))
        sleep.assert_any_call(3)

    def test_오래된_미전송_알림은_버림(self, _sleep):
        subs = [{"name": "A", "characters": ["usagi"], "discord_webhook": "h1"}]
        outbox = [{"to": "A", "text": "old", "created": time.time() - 2 * 60 * 60}]
        with mock.patch.object(monitor, "send_discord") as send:
            monitor.flush_outbox(outbox, subs)
        send.assert_not_called()
        self.assertEqual(outbox, [])

    def test_품절_신상품은_표시(self, _sleep):
        ev = dict(event("신상품"), available=False)
        self.assertIn("품절", monitor.format_message(ev))

    def test_알림에_상점과_캐릭터_이름표(self, _sleep):
        text = monitor.format_message(event("신상품", ["sanrio:kuromi"], store="산리오 미국"))
        self.assertIn("쿠로미(산리오)", text)
        self.assertIn("산리오 미국", text)


class MultiStore(unittest.TestCase):
    """두 공식몰(치이카와 마켓 JPY, 미국 산리오 USD)을 함께 돌리는 전체 흐름."""

    def test_두_상점을_함께_감시(self):
        cfg = {"stores": [dict(BEFORE, name="치이카와"), dict(US_BEFORE, name="산리오")],
               "subscribers": [{"name": "친구", "characters": ["sanrio:my_melody"],
                                "watch": [f"{US_SHOP}/products/kuromi-plush-8in"]}]}
        state = {}
        with mock.patch.object(monitor, "notify", return_value=0) as notify:
            monitor.run_once(cfg, state)                           # 첫 실행: 두 상점 모두 기준선
            cfg["stores"] = [dict(AFTER, name="치이카와"), dict(US_AFTER, name="산리오")]
            monitor.run_once(cfg, state)
        us_events = notify.call_args_list[-1].args[0]              # 마지막 호출 = 산리오 상점의 이벤트
        kinds = {(e["kind"], e["handle"]) for e in us_events}
        self.assertEqual(kinds, {("재입고", "kuromi-plush-8in"), ("신상품", "my-melody-tote")})
        restock = next(e for e in us_events if e["kind"] == "재입고")
        self.assertEqual(restock["price"], "$25.00")
        self.assertEqual(restock["cart_url"], f"{US_SHOP}/cart/110:1")
        self.assertEqual(restock["characters"], ["sanrio:kuromi"])
        self.assertIn("치이카와", state)
        self.assertIn("산리오", state)                              # 상점마다 기억을 따로


@mock.patch.object(monitor.time, "sleep")
class Http(unittest.TestCase):
    REAL = {"name": "실제몰", "url": "https://shop.example.com"}

    def test_연락처가_없으면_접속하지_않음(self, _sleep):
        with mock.patch.object(monitor, "http_get_text") as get:
            with self.assertRaises(RuntimeError):
                monitor.read_url(self.REAL, "/sitemap.xml", contact="")
        get.assert_not_called()

    def test_User_Agent에_연락처가_들어가고_요청_사이에_쉼(self, sleep):
        with mock.patch.object(monitor, "http_get_text", return_value="ok") as get:
            monitor.read_url(self.REAL, "/sitemap.xml", contact="me@example.com")
        self.assertEqual(get.call_args.args[0], "https://shop.example.com/sitemap.xml")
        self.assertIn("me@example.com", get.call_args.args[1]["User-Agent"])
        sleep.assert_called_once_with(monitor.REQUEST_GAP)

    def test_없어진_상품은_None(self, _sleep):
        with mock.patch.object(monitor, "read_url", side_effect=http_error(404)):
            self.assertIsNone(monitor.read_product(self.REAL, "gone", "me@example.com"))

    def test_429면_쉬었다가_다시_시도(self, sleep):
        ok = mock.MagicMock()
        ok.__enter__.return_value = ok
        ok.read.return_value = "응답".encode("utf-8")
        with mock.patch.object(monitor.urllib.request, "urlopen", side_effect=[http_error(429, "90"), ok]):
            self.assertEqual(monitor.http_get_text("https://shop.example.com/x", {}, "몰"), "응답")
        sleep.assert_called_once_with(90)           # Retry-After(90초)가 기본 대기(30초)보다 길면 그 값을 따름

    def test_마지막_시도에서_실패하면_기다리지_않고_포기(self, sleep):
        with mock.patch.object(monitor.urllib.request, "urlopen", side_effect=[http_error(503)] * 4):
            with self.assertRaises(urllib.error.HTTPError):
                monitor.http_get_text("https://shop.example.com/x", {}, "몰")
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [30, 60, 120])


import collectors.jsonld as jsonld  # noqa: E402

MOCK = ROOT / "monitor" / "mock"

POP = "https://www.popmart.com"
POP_BEFORE = {"name": "팝마트", "url": "file:mock/before/popmart", "shop_url": POP, "currency": "USD",
              "franchises": ["popmart"], "type": "jsonld", "product_prefix": "/us/products/"}
POP_AFTER = dict(POP_BEFORE, url="file:mock/after/popmart")


class JsonLdCollector(unittest.TestCase):
    """Shopify 가 아닌 몰: 상품 페이지 속 JSON-LD(schema.org Product)로 정보를 읽는 수집기."""

    def test_상품_페이지에서_JSON_LD_꺼내기(self):
        html = ('<script type="application/ld+json">{"@type":"Organization"}</script>'
                '<script type="application/ld+json">{"@graph":[{"@type":"Product","name":"Pikachu Plush",'
                '"offers":{"@type":"Offer","price":"3300","availability":"https://schema.org/OutOfStock"}}]}</script>'
                '<script type="application/ld+json">{ 깨진 JSON </script>')
        items = jsonld.extract_jsonld(html)
        self.assertEqual(len(items), 2)                            # 깨진 덩어리는 건너뜀, @graph 는 펼침
        product = jsonld.to_product(items[1], "pikachu")
        self.assertEqual(product["title"], "Pikachu Plush")
        self.assertEqual(product["variants"][0]["available"], False)
        self.assertEqual(product["variants"][0]["price"], "3300")

    def test_옵션이_여럿인_ProductGroup(self):
        item = {"@type": "ProductGroup", "name": "Molly Tee", "hasVariant": [
            {"@type": "Product", "name": "S", "sku": "T-S", "offers": {"price": "30", "availability": "InStock"}},
            {"@type": "Product", "name": "M", "sku": "T-M", "offers": {"price": "30", "availability": "SoldOut"}}]}
        variants = jsonld.to_product(item, "molly-tee")["variants"]
        self.assertEqual([(v["id"], v["title"], v["available"]) for v in variants],
                         [("T-S", "S", True), ("T-M", "M", False)])

    def test_재고_값(self):
        self.assertTrue(jsonld.is_available("https://schema.org/InStock"))
        self.assertTrue(jsonld.is_available("PreOrder"))           # 예약 주문도 '살 수 있음'
        self.assertFalse(jsonld.is_available("https://schema.org/OutOfStock"))
        self.assertFalse(jsonld.is_available(None))

    def test_모의_팝마트_신상품과_재입고(self):
        st, watched = {}, {"labubu-macaron-plush"}
        run_checks(POP_BEFORE, st, watched)                        # 기준선 (사이트맵 목차 → 상품 사이트맵)
        self.assertEqual(sorted(st["known"]), ["labubu-macaron-plush", "skullpanda-night-figure"])
        events = run_checks(POP_AFTER, st, watched)
        kinds = {(e["kind"], e["handle"]) for e in events}
        self.assertEqual(kinds, {("신상품", "crybaby-tears-plush"), ("재입고", "labubu-macaron-plush")})
        restock = next(e for e in events if e["kind"] == "재입고")
        self.assertEqual(restock["characters"], ["popmart:labubu"])
        self.assertEqual(restock["price"], "$27.99")
        self.assertEqual(restock["price_minor"], 2799)
        self.assertEqual(restock["product_url"], f"{POP}/us/products/labubu-macaron-plush")
        self.assertIsNone(restock["cart_url"])                      # 장바구니 바로 담기는 Shopify 만
        self.assertNotIn("장바구니", monitor.format_message(restock))

    def test_찜_주소의_앞부분이_달라도_handle(self):
        user = {"watch": [f"{POP}/us/products/labubu-macaron-plush?ref=x"]}
        self.assertEqual(monitor.watch_list(user, [POP_BEFORE]), {("팝마트", "labubu-macaron-plush")})

    def test_목차의_물음표_주소도_읽음(self):
        # 젤리캣(BigCommerce)처럼 /xmlsitemap.php?type=products&page=1 형식 (XML 안에서는 &amp;)
        index = ('<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                 '<sitemap><loc>https://jellycat.com/xmlsitemap.php?type=pages&amp;page=1</loc></sitemap>'
                 '<sitemap><loc>https://jellycat.com/xmlsitemap.php?type=products&amp;page=1</loc></sitemap>'
                 '</sitemapindex>')
        products = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    '<url><loc>https://jellycat.com/bashful-bunny/</loc></url></urlset>')
        asked = []
        def read(path):
            asked.append(path)
            return index if path == "/xmlsitemap.php" else products
        store = {"sitemap": "/xmlsitemap.php", "sitemap_match": "type=products", "product_prefix": "/"}
        self.assertEqual(jsonld.list_handles(store, read, {}), (["bashful-bunny"], None))
        self.assertEqual(asked, ["/xmlsitemap.php", "/xmlsitemap.php?type=products&page=1"])

    def test_몰이_정한_요청_간격을_지킴(self):
        with mock.patch.object(monitor, "http_get_text", return_value="ok"), \
             mock.patch.object(monitor.time, "sleep") as sleep:
            monitor.read_url({"name": "젤리캣", "url": "https://jellycat.com", "request_gap": 10}, "/x", "c")
        sleep.assert_called_once_with(10)

    def test_모르는_수집기_종류는_오류(self):
        with self.assertRaises(ValueError):
            monitor.get_collector({"name": "x", "type": "ftp"})


class LongestKeywordFirst(unittest.TestCase):
    def test_코리락쿠마_안의_리락쿠마는_따로_잡지_않음(self):
        self.assertEqual(monitor.detect_characters({"title": "コリラックマ ぬいぐるみ"}, ["sanx"]), ["sanx:korilakkuma"])
        self.assertEqual(monitor.detect_characters({"title": "リラックマ ぬいぐるみ"}, ["sanx"]), ["sanx:rilakkuma"])
        self.assertEqual(monitor.detect_characters({"title": "リラックマ&コリラックマ"}, ["sanx"]),
                         ["sanx:rilakkuma", "sanx:korilakkuma"])


class Feeds(unittest.TestCase):
    """공식 공지(RSS/Atom) → 그 브랜드 구독자에게 알림."""

    def test_RSS와_Atom_읽기(self):
        rss = ("<rss><channel><item><title>抽選のお知らせ</title><link>https://x.jp/a</link>"
               "<guid>a1</guid></item></channel></rss>")
        self.assertEqual(monitor.parse_feed(rss), [{"id": "a1", "title": "抽選のお知らせ", "link": "https://x.jp/a"}])
        atom = (MOCK / "after" / "feeds" / "chiikawa.atom").read_text(encoding="utf-8")
        items = monitor.parse_feed(atom)
        self.assertEqual(len(items), 3)
        self.assertTrue(items[0]["link"].endswith("/20261204"))

    def test_새_글만_공지_이벤트(self):
        state = {}
        before = [{"name": "공지", "url": "file:mock/before/feeds/chiikawa.atom", "franchises": ["chiikawa"]}]
        after = [dict(before[0], url="file:mock/after/feeds/chiikawa.atom")]
        events = []
        monitor.check_feeds(before, "", state, events)             # 첫 실행: 기준선
        self.assertEqual(events, [])
        monitor.check_feeds(after, "", state, events)
        self.assertEqual(len(events), 1)
        ev = events[0]
        self.assertEqual((ev["kind"], ev["characters"]), ("공지", ["chiikawa:hachiware"]))
        self.assertIn("📣 [공지]", monitor.format_message(ev))
        events.clear()
        monitor.check_feeds(after, "", state, events)              # 같은 글은 다시 알리지 않음
        self.assertEqual(events, [])

    def test_공지_링크는_같은_사이트의_http_주소만(self):
        feed = "https://chiikawamarket.jp/blogs/info.atom"
        self.assertEqual(monitor.safe_link("https://chiikawamarket.jp/blogs/info/1", feed),
                         "https://chiikawamarket.jp/blogs/info/1")
        self.assertEqual(monitor.safe_link("javascript:alert(1)", feed), "")
        self.assertEqual(monitor.safe_link("https://evil.example/x", feed), "")

    def test_공지는_그_브랜드_팬에게만(self):
        ev = dict(event("공지", franchises=["chiikawa"]), characters=[])
        self.assertTrue(monitor.wants_event({"characters": ["chiikawa:usagi"]}, ev, STORES))
        self.assertFalse(monitor.wants_event({"characters": ["sanrio:kuromi"]}, ev, STORES))


@mock.patch.dict(os.environ, NO_ENV_HOOK)
@mock.patch.object(monitor.time, "sleep")
class QuietAndDedup(unittest.TestCase):
    """조용한 시간(밤에는 모아 두기)과 같은 알림 30분 중복 방지."""
    NIGHT = monitor.datetime(2026, 12, 4, 3, 0)
    MORNING = monitor.datetime(2026, 12, 4, 8, 0)

    def test_조용한_시간_계산(self, _sleep):
        user = {"quiet_hours": [0, 7]}
        self.assertTrue(monitor.in_quiet_hours(user, self.NIGHT))
        self.assertFalse(monitor.in_quiet_hours(user, self.MORNING))
        late = {"quiet_hours": [23, 7]}                            # 자정을 넘기는 경우
        self.assertTrue(monitor.in_quiet_hours(late, monitor.datetime(2026, 12, 4, 23, 30)))
        self.assertFalse(monitor.in_quiet_hours({}, self.NIGHT))

    def test_밤에는_미뤘다가_아침에_보냄(self, _sleep):
        subs = [{"name": "A", "characters": ["chiikawa:usagi"], "quiet_hours": [0, 7]}]
        memory = {}
        sent = monitor.notify([event("신상품", ["chiikawa:usagi"])], subs, [], STORES, memory=memory, now=self.NIGHT)
        self.assertEqual(sent, 0)
        self.assertEqual(len(memory["_held"]), 1)
        with mock.patch.object(monitor, "log") as log:
            monitor.release_held(memory, subs, now=self.MORNING)
        self.assertEqual(memory["_held"], [])
        self.assertIn("미뤄 둔 알림", log.call_args.args[0])

    def test_같은_알림은_30분_안에_한_번만(self, _sleep):
        subs = [{"name": "A", "characters": ["chiikawa:usagi"]}]
        memory = {}
        ev = [event("신상품", ["chiikawa:usagi"])]
        self.assertEqual(monitor.notify(ev, subs, [], STORES, memory=memory, now=self.MORNING), 1)
        self.assertEqual(monitor.notify(ev, subs, [], STORES, memory=memory, now=self.MORNING), 0)
        later = monitor.datetime(2026, 12, 4, 9, 0)                # 1시간 뒤면 다시 보냄
        self.assertEqual(monitor.notify(ev, subs, [], STORES, memory=memory, now=later), 1)


class RunOptions(unittest.TestCase):
    def test_꺼둔_몰은_건너뜀(self):
        cfg = {"stores": [dict(BEFORE, enabled=False)], "subscribers": []}
        state = {}
        monitor.run_once(cfg, state)
        self.assertNotIn(BEFORE["name"], state)

    def test_알림_지연_계산(self):
        ev = {"published_at": "2026-12-04T11:00:00+09:00"}
        sent = monitor.datetime(2026, 12, 4, 2, 3, tzinfo=monitor.timezone.utc)   # = 한국 11:03
        self.assertEqual(monitor.delay_seconds(ev, sent), 180)
        self.assertIsNone(monitor.delay_seconds({}, sent))


if __name__ == "__main__":
    unittest.main()
