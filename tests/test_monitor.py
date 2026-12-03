"""재입고 감시기 단위 테스트. 실행: python -m unittest discover tests -v"""
import json
import os
import sys
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "monitor"))
import monitor  # noqa: E402

MOCK = ROOT / "monitor" / "mock"
STORE = {"name": "테스트몰", "url": "file:mock/now.json", "shop_url": "https://chiikawamarket.jp"}
EVENT = {"kind": "재입고", "title": "t", "price": "100", "characters": ["usagi"],
         "product_url": "u", "cart_url": "c", "limited": False}
NO_ENV_HOOK = {"DISCORD_WEBHOOK": ""}   # 내 PC 에 환경변수가 있어도 테스트 중에 진짜로 보내지 않게


def products(name):
    return json.loads((MOCK / name).read_text(encoding="utf-8"))["products"]


def http_error(code, retry_after=None):
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError("https://example.com", code, "err", headers, None)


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


class FindEvents(unittest.TestCase):
    def test_첫_실행은_알림_없음(self):
        state = {}
        self.assertEqual(monitor.find_events(STORE, products("before.json"), state), [])

    def test_재입고와_신상품_감지(self):
        state = {}
        monitor.find_events(STORE, products("before.json"), state)
        events = monitor.find_events(STORE, products("after.json"), state)
        kinds = sorted(e["kind"] for e in events)
        self.assertEqual(kinds, ["신상품", "재입고", "재입고", "재입고"])
        usagi = next(e for e in events if "usagi" in e["characters"])
        self.assertTrue(usagi["limited"])
        self.assertTrue(usagi["cart_url"].startswith("https://chiikawamarket.jp/cart/"))

    def test_변화_없으면_알림_없음(self):
        state = {}
        monitor.find_events(STORE, products("before.json"), state)
        monitor.find_events(STORE, products("after.json"), state)
        self.assertEqual(monitor.find_events(STORE, products("after.json"), state), [])

    def test_목록이_잘렸으면_신상품은_보내지_않고_재입고만(self):
        state = {}
        monitor.find_events(STORE, products("before.json"), state)
        events = monitor.find_events(STORE, products("after.json"), state, complete=False)
        self.assertEqual(sorted(e["kind"] for e in events), ["재입고", "재입고", "재입고"])
        # 기준선에는 저장되므로, 다음에 목록을 다 읽어도 같은 상품을 신상품으로 다시 알리지 않음
        self.assertEqual(monitor.find_events(STORE, products("after.json"), state), [])


@mock.patch.dict(os.environ, NO_ENV_HOOK)
@mock.patch.object(monitor.time, "sleep")     # 테스트 중에는 실제로 기다리지 않음
class Notify(unittest.TestCase):
    def test_구독한_캐릭터에게만_보냄(self, _sleep):
        subs = [{"name": "A", "characters": ["usagi"]}, {"name": "B", "characters": ["hachiware"]},
                {"name": "C", "characters": ["all"]}]
        self.assertEqual(monitor.notify([EVENT], subs, []), 2)

    def test_같은_채널에는_한_번만_보냄(self, _sleep):
        subs = [{"name": "A", "characters": ["usagi"], "discord_webhook": "h1"},
                {"name": "B", "characters": ["usagi"], "discord_webhook": "h1"},
                {"name": "C", "characters": ["usagi"], "discord_webhook": "h2"}]
        with mock.patch.object(monitor, "send_discord") as send:
            self.assertEqual(monitor.notify([EVENT], subs, []), 3)
        self.assertEqual(sorted(c.args[0] for c in send.call_args_list), ["h1", "h2"])

    def test_전송_실패는_보낸_것으로_세지_않고_다음에_다시_보냄(self, _sleep):
        subs = [{"name": "A", "characters": ["usagi"], "discord_webhook": "h1"},
                {"name": "B", "characters": ["usagi"], "discord_webhook": "h1"}]
        outbox = []
        with mock.patch.object(monitor, "send_discord", side_effect=OSError("연결 끊김")):
            self.assertEqual(monitor.notify([EVENT], subs, outbox), 0)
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


@mock.patch.object(monitor.time, "sleep")
class Fetch(unittest.TestCase):
    REAL = {"name": "실제몰", "url": "https://shop.example.com"}

    def test_연락처가_없으면_접속하지_않음(self, _sleep):
        with mock.patch.object(monitor, "http_get_json") as get:
            with self.assertRaises(RuntimeError):
                monitor.fetch_products(self.REAL, contact="")
        get.assert_not_called()

    def test_User_Agent에_연락처가_들어감(self, _sleep):
        with mock.patch.object(monitor, "http_get_json", return_value={"products": []}) as get:
            monitor.fetch_products(self.REAL, contact="me@example.com")
        headers = get.call_args.args[1]
        self.assertIn("me@example.com", headers["User-Agent"])

    def test_빈_페이지가_나오면_끝까지_읽은_것(self, _sleep):
        pages = [{"products": [{"id": 1}]}, {"products": [{"id": 2}]}, {"products": []}]
        with mock.patch.object(monitor, "http_get_json", side_effect=pages):
            items, complete = monitor.fetch_products(self.REAL, contact="me@example.com")
        self.assertEqual(len(items), 2)
        self.assertTrue(complete)

    def test_페이지_상한에_닿으면_잘렸다고_알려줌(self, _sleep):
        store = dict(self.REAL, max_pages=2)
        with mock.patch.object(monitor, "http_get_json", return_value={"products": [{"id": 1}]}):
            items, complete = monitor.fetch_products(store, contact="me@example.com")
        self.assertEqual(len(items), 2)
        self.assertFalse(complete)

    def test_429면_쉬었다가_다시_시도(self, sleep):
        ok = mock.MagicMock()
        ok.__enter__.return_value = ok
        ok.read.return_value = b'{"products": []}'
        with mock.patch.object(monitor.urllib.request, "urlopen", side_effect=[http_error(429, "90"), ok]):
            self.assertEqual(monitor.http_get_json("https://shop.example.com/p.json", {}, "몰"), {"products": []})
        sleep.assert_called_once_with(90)           # Retry-After(90초)가 기본 대기(30초)보다 길면 그 값을 따름

    def test_마지막_시도에서_실패하면_기다리지_않고_포기(self, sleep):
        with mock.patch.object(monitor.urllib.request, "urlopen", side_effect=[http_error(503)] * 4):
            with self.assertRaises(urllib.error.HTTPError):
                monitor.http_get_json("https://shop.example.com/p.json", {}, "몰")
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [30, 60, 120])


if __name__ == "__main__":
    unittest.main()
