"""재입고 감시기 단위 테스트. 실행: python -m unittest discover tests -v"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "monitor"))
import monitor  # noqa: E402

MOCK = ROOT / "monitor" / "mock"
STORE = {"name": "테스트몰", "url": "file:mock/now.json", "shop_url": "https://chiikawamarket.jp"}


def products(name):
    return json.loads((MOCK / name).read_text(encoding="utf-8"))["products"]


class DetectCharacters(unittest.TestCase):
    def test_브랜드명은_캐릭터로_치지_않음(self):
        p = {"title": "ちいかわ マスコット ハチワレ", "tags": ["ちいかわ"]}
        self.assertEqual(monitor.detect_characters(p), ["hachiware"])

    def test_제목_안의_치이카와는_캐릭터로_인식(self):
        p = {"title": "ちいかわ ちいかわクリニック ウェア", "tags": ["ちいかわ"]}
        self.assertIn("chiikawa", monitor.detect_characters(p))

    def test_여러_캐릭터(self):
        p = {"title": "ちいかわ うさぎ&ラッコ ポーチ", "tags": []}
        self.assertEqual(sorted(monitor.detect_characters(p)), ["rakko", "usagi"])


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


class Notify(unittest.TestCase):
    def test_구독한_캐릭터에게만_보냄(self):
        ev = {"kind": "재입고", "title": "t", "price": "100", "characters": ["usagi"],
              "product_url": "u", "cart_url": "c", "limited": False}
        subs = [{"name": "A", "characters": ["usagi"]}, {"name": "B", "characters": ["hachiware"]},
                {"name": "C", "characters": ["all"]}]
        self.assertEqual(monitor.notify([ev], subs), 2)


if __name__ == "__main__":
    unittest.main()
