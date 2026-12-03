"""docs/create.sql(DB 설계) 테스트. 메모리 안에 임시 DB 를 만들어 확인하므로 파일이 생기지 않습니다.
실행: python -m unittest discover tests -v"""
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "monitor"))
import monitor  # noqa: E402

SQL = (ROOT / "docs" / "create.sql").read_text(encoding="utf-8")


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
        cur.execute("INSERT INTO variants (product_id, shop_variant_id, price_yen, available) VALUES (?, 10, 1980, 0)",
                    (product_id,))
        return user_id, product_id, cur.lastrowid

    def test_표_10개가_만들어짐(self):
        names = {r[0] for r in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual(names, {"users", "characters", "stores", "products", "variants", "product_characters",
                                 "subscriptions", "watches", "stock_events", "notifications"})

    def test_캐릭터_목록이_monitor와_같음(self):
        rows = dict(self.db.execute("SELECT code, name_ja FROM characters"))
        self.assertEqual(rows, {code: words[0] for code, (_, words) in monitor.CHARACTERS.items()})

    def test_찜과_구독(self):
        user_id, product_id, _ = self.add_sample()
        self.db.execute("INSERT INTO watches (user_id, product_id) VALUES (?, ?)", (user_id, product_id))
        self.db.execute("INSERT INTO subscriptions (user_id, character_code) VALUES (?, 'usagi')", (user_id,))
        with self.assertRaises(sqlite3.IntegrityError):         # 같은 상품을 두 번 찜할 수 없음
            self.db.execute("INSERT INTO watches (user_id, product_id) VALUES (?, ?)", (user_id, product_id))

    def test_없는_상품은_찜할_수_없음(self):
        user_id, _, _ = self.add_sample()
        with self.assertRaises(sqlite3.IntegrityError):         # 외래 키 규칙
            self.db.execute("INSERT INTO watches (user_id, product_id) VALUES (?, 999)", (user_id,))

    def test_없는_캐릭터는_구독할_수_없음(self):
        user_id, _, _ = self.add_sample()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO subscriptions (user_id, character_code) VALUES (?, 'pikachu')", (user_id,))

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
