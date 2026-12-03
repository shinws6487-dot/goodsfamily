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
BEFORE = {"name": "테스트몰", "url": "file:mock/before", "shop_url": SHOP}
AFTER = dict(BEFORE, url="file:mock/after")     # 같은 상점(같은 이름)의 '나중' 모습
WATCHED = {"4570000000001", "4570000000003", "4570000000004"}
NO_ENV_HOOK = {"DISCORD_WEBHOOK": ""}   # 내 PC 에 환경변수가 있어도 테스트 중에 진짜로 보내지 않게


def run_checks(store, st, watched=WATCHED):
    """신상품·재입고 확인을 한 번 돌리고 이벤트 목록을 돌려줍니다."""
    events = []
    monitor.check_new_products(store, "", st, events)
    monitor.check_watched(store, "", st, watched, events)
    return events


def http_error(code, retry_after=None):
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError("https://example.com", code, "err", headers, None)


def event(kind, characters=(), handle="h1"):
    return {"kind": kind, "title": "t", "price": "100", "characters": list(characters), "handle": handle,
            "product_url": "u", "cart_url": "c", "limited": False, "available": True}


class Output(unittest.TestCase):
    def test_이모지와_기호를_찍어도_멈추지_않음(self):
        # Windows(cp949)에서 출력을 파이프로 보내면 예전에는 여기서 UnicodeEncodeError 가 났음
        monitor.log("🔔 — ちいかわ　テスト")


class DetectCharacters(unittest.TestCase):
    def test_브랜드명은_캐릭터로_치지_않음(self):
        p = {"title": "ちいかわ マスコット ハチワレ", "tags": ["ちいかわ"]}
        self.assertEqual(monitor.detect_characters(p), ["hachiware"])

    def test_전각_공백_뒤의_브랜드명도_제외(self):
        p = {"title": "ちいかわ　マスコット ハチワレ", "tags": ["ちいかわ"]}
        self.assertEqual(monitor.detect_characters(p), ["hachiware"])

    def test_제목_안의_치이카와는_캐릭터로_인식(self):
        p = {"title": "ちいかわ ちいかわクリニック ウェア", "tags": ["ちいかわ"]}
        self.assertIn("chiikawa", monitor.detect_characters(p))

    def test_여러_캐릭터(self):
        p = {"title": "ちいかわ うさぎ&ラッコ ポーチ", "tags": []}
        self.assertEqual(sorted(monitor.detect_characters(p)), ["rakko", "usagi"])

    def test_문자열_태그도_처리(self):
        p = {"title": "x", "tags": "ちいかわ, ハチワレ, 数量制限"}
        self.assertEqual(monitor.detect_characters(p), ["hachiware"])
        self.assertIn("数量制限", monitor.get_tags(p))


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
                self.assertEqual(monitor.detect_characters({"title": title, "tags": ["ちいかわ"]}), expected)


class Helpers(unittest.TestCase):
    def test_상품_주소를_handle로(self):
        for text in ["4589468448334", f"{SHOP}/products/4589468448334",
                     f"{SHOP}/ko/products/4589468448334?variant=1", " 4589468448334.js "]:
            with self.subTest(text=text):
                self.assertEqual(monitor.to_handle(text), "4589468448334")

    def test_가격_표시(self):
        self.assertEqual(monitor.format_price(198000), "1,980")    # .js 는 100배 정수
        self.assertEqual(monitor.format_price("1980"), "1,980")    # 문자열은 엔 단위 그대로

    def test_사이트맵_목차에서_상품_사이트맵만_번호순(self):
        index = (MOCK_INDEX := (ROOT / "monitor/mock/before/sitemap.xml").read_text(encoding="utf-8"))
        maps = monitor.product_sitemaps(index)
        self.assertEqual([n for n, _ in maps], [1, 2])             # pages, /ko/ 사본은 빠짐
        self.assertTrue(maps[-1][1].startswith("/sitemap_products_2.xml?from="))
        self.assertIn("sitemap_products", MOCK_INDEX)

    def test_상품_사이트맵에서_handle_꺼내기(self):
        xml = (ROOT / "monitor/mock/before/sitemap_products_2.xml").read_text(encoding="utf-8")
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

        usagi = next(e for e in events if e["kind"] == "재입고" and "usagi" in e["characters"])
        self.assertTrue(usagi["limited"])
        self.assertEqual(usagi["price"], "1,980")
        self.assertEqual(usagi["cart_url"], f"{SHOP}/cart/10:1")

        wear = next(e for e in events if e["handle"] == "4570000000003")
        self.assertTrue(wear["title"].endswith("/ L"))             # 옵션 L 만 재입고

        new = {e["handle"]: e["characters"] for e in events if e["kind"] == "신상품"}
        self.assertEqual(new, {"4570000000005": ["hachiware"], "4570000000006": []})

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
        subs = [{"name": "A", "characters": ["usagi"]}, {"name": "B", "characters": ["hachiware"]},
                {"name": "C", "characters": ["all"]}]
        self.assertEqual(monitor.notify([event("신상품", ["usagi"])], subs, []), 2)

    def test_재입고는_그_상품을_찜한_사람에게만(self, _sleep):
        subs = [{"name": "A", "characters": ["usagi"], "watch": [f"{SHOP}/products/h1"]},
                {"name": "B", "characters": ["usagi"]},            # 캐릭터는 같아도 찜 안 했으면 X
                {"name": "C", "characters": [], "watch": ["h1"]}]
        with mock.patch.object(monitor, "log") as log:
            self.assertEqual(monitor.notify([event("재입고", ["usagi"], "h1")], subs, []), 2)
        names = [c.args[0] for c in log.call_args_list]
        self.assertTrue(any("A 님" in n for n in names) and any("C 님" in n for n in names))

    def test_같은_채널에는_한_번만_보냄(self, _sleep):
        subs = [{"name": "A", "characters": ["usagi"], "discord_webhook": "h1"},
                {"name": "B", "characters": ["usagi"], "discord_webhook": "h1"},
                {"name": "C", "characters": ["usagi"], "discord_webhook": "h2"}]
        with mock.patch.object(monitor, "send_discord") as send:
            self.assertEqual(monitor.notify([event("신상품", ["usagi"])], subs, []), 3)
        self.assertEqual(sorted(c.args[0] for c in send.call_args_list), ["h1", "h2"])

    def test_전송_실패는_보낸_것으로_세지_않고_다음에_다시_보냄(self, _sleep):
        subs = [{"name": "A", "characters": ["usagi"], "discord_webhook": "h1"},
                {"name": "B", "characters": ["usagi"], "discord_webhook": "h1"}]
        outbox = []
        with mock.patch.object(monitor, "send_discord", side_effect=OSError("연결 끊김")):
            self.assertEqual(monitor.notify([event("신상품", ["usagi"])], subs, outbox), 0)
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


if __name__ == "__main__":
    unittest.main()
