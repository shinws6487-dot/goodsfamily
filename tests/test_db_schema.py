"""docs/create.sql(DB 설계) 테스트. 메모리 안에 임시 DB 를 만들어 확인하므로 파일이 생기지 않습니다.
실행: python -m unittest discover tests -v"""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "monitor"))
import monitor  # noqa: E402

SQL = (ROOT / "docs" / "create.sql").read_text(encoding="utf-8")
EXAMPLE = json.loads((ROOT / "monitor" / "config.example.json").read_text(encoding="utf-8"))


class Schema(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")       # 메모리 DB: 테스트가 끝나면 사라짐
        self.db.executescript(SQL)
        self.db.execute("PRAGMA foreign_keys = ON")

    def tearDown(self):
        self.db.close()

    def add_sample(self):
        """가짜 사용자 1명, 상품 1개(옵션 1개)를 넣고 (user_id, product_id, variant_id) 를 돌려줍니다."""
        cur = self.db.cursor()
        cur.execute("INSERT INTO users (nickname) VALUES ('테스트')")
        user_id = cur.lastrowid
        cur.execute("INSERT INTO products (store_id, handle, title) VALUES (1, '4570000000001', 'ぬいぐるみ')")
        product_id = cur.lastrowid
        cur.execute("INSERT INTO variants (product_id, shop_variant_id, price_minor, available) VALUES (?, 10, 198000, 0)",
                    (product_id,))
        return user_id, product_id, cur.lastrowid

    def test_표_18개가_만들어짐(self):
        names = {r[0] for r in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual(names, {"users", "franchises", "characters", "stores", "store_franchises", "products",
                                 "variants", "product_characters", "subscriptions", "brand_subscriptions",
                                 "watches", "stock_events", "notifications", "announcements",
                                 "push_subscriptions", "price_history", "calendar_memos", "collection_items"})

    def test_브랜드·캐릭터가_franchises_json과_같음(self):
        rows = {(f, c): (name, color) for f, c, name, color in
                self.db.execute("SELECT franchise_code, code, name_ko, color FROM characters")}
        expected = {(f, c): (d["name_ko"], d["color"])
                    for f, fr in monitor.FRANCHISES.items() for c, d in fr["characters"].items()}
        self.assertEqual(rows, expected)

    def test_상점·통화·브랜드가_설정_예시와_같음(self):
        rows = {url: cur for url, cur in self.db.execute("SELECT base_url, currency FROM stores")}
        self.assertEqual(rows, {s["url"]: s["currency"] for s in EXAMPLE["stores"]})
        pairs = set(self.db.execute(
            "SELECT s.base_url, f.franchise_code FROM store_franchises f JOIN stores s ON s.id = f.store_id"))
        self.assertEqual(pairs, {(s["url"], f) for s in EXAMPLE["stores"] for f in s["franchises"]})

    def test_찜과_구독(self):
        user_id, product_id, _ = self.add_sample()
        self.db.execute("INSERT INTO watches (user_id, product_id) VALUES (?, ?)", (user_id, product_id))
        self.db.execute("INSERT INTO subscriptions (user_id, franchise_code, character_code) "
                        "VALUES (?, 'chiikawa', 'usagi')", (user_id,))
        self.db.execute("INSERT INTO brand_subscriptions (user_id, franchise_code) VALUES (?, 'sanrio')", (user_id,))
        with self.assertRaises(sqlite3.IntegrityError):         # 같은 상품을 두 번 찜할 수 없음
            self.db.execute("INSERT INTO watches (user_id, product_id) VALUES (?, ?)", (user_id, product_id))

    def test_없는_상품은_찜할_수_없음(self):
        user_id, _, _ = self.add_sample()
        with self.assertRaises(sqlite3.IntegrityError):         # 외래 키 규칙
            self.db.execute("INSERT INTO watches (user_id, product_id) VALUES (?, 999)", (user_id,))

    def test_없는_캐릭터는_구독할_수_없음(self):
        user_id, _, _ = self.add_sample()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO subscriptions (user_id, franchise_code, character_code) "
                            "VALUES (?, 'sanrio', 'pikachu')", (user_id,))

    def test_다른_브랜드의_캐릭터와_섞이지_않음(self):
        _, product_id, _ = self.add_sample()
        self.db.execute("INSERT INTO product_characters VALUES (?, 'sanrio', 'kuromi')", (product_id,))
        with self.assertRaises(sqlite3.IntegrityError):         # 쿠로미는 치이카와 브랜드에 없음
            self.db.execute("INSERT INTO product_characters VALUES (?, 'chiikawa', 'kuromi')", (product_id,))

    def test_이벤트_종류는_new_restock만(self):
        _, product_id, _ = self.add_sample()
        with self.assertRaises(sqlite3.IntegrityError):         # CHECK 규칙
            self.db.execute("INSERT INTO stock_events (kind, product_id) VALUES ('sale', ?)", (product_id,))

    def test_같은_알림은_한_번만(self):
        user_id, product_id, variant_id = self.add_sample()
        cur = self.db.execute("INSERT INTO stock_events (kind, product_id, variant_id) VALUES ('restock', ?, ?)",
                              (product_id, variant_id))
        event_id = cur.lastrowid
        self.db.execute("INSERT INTO notifications (event_id, user_id, channel) VALUES (?, ?, 'discord')",
                        (event_id, user_id))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO notifications (event_id, user_id, channel) VALUES (?, ?, 'discord')",
                            (event_id, user_id))

    def test_사용자를_지우면_찜도_같이_지워짐(self):
        user_id, product_id, _ = self.add_sample()
        self.db.execute("INSERT INTO watches (user_id, product_id) VALUES (?, ?)", (user_id, product_id))
        self.db.execute("DELETE FROM users WHERE id = ?", (user_id,))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM watches").fetchone()[0], 0)   # ON DELETE CASCADE


if __name__ == "__main__":
    unittest.main()
