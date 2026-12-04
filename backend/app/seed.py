"""기본 데이터 넣기: 브랜드·캐릭터(monitor/franchises.json), 공식몰(monitor/config.example.json), 창고(data/warehouses.json).
서버가 켜질 때마다 실행되지만, 이미 있는 것은 고치기만 하고 두 번 넣지 않습니다(upsert)."""
import json
from pathlib import Path

from sqlalchemy import select

from .mon import monitor
from .models import Character, Franchise, Store, StoreFranchise, Warehouse
from .settings import ROOT

STORE_KEYS = {"name", "url", "currency", "franchises", "type", "enabled", "verified"}


def seed(db, stores_file=ROOT / "monitor" / "config.example.json"):
    for fcode, f in monitor.FRANCHISES.items():
        fr = db.get(Franchise, fcode) or Franchise(code=fcode)
        fr.name_ko = f["name_ko"]
        db.add(fr)
        for n, (ccode, c) in enumerate(f["characters"].items()):
            ch = db.get(Character, (fcode, ccode)) or Character(franchise_code=fcode, code=ccode)
            ch.name_ko, ch.name_original, ch.color, ch.sort = c["name_ko"], c["keywords"][0], c["color"], n
            db.add(ch)
    db.flush()

    for s in json.loads(Path(stores_file).read_text(encoding="utf-8"))["stores"]:
        store = db.scalar(select(Store).where(Store.base_url == s["url"])) or Store(base_url=s["url"])
        store.name, store.currency = s["name"], s["currency"]
        store.platform = s.get("type", "shopify")
        store.enabled = s.get("enabled", True)
        store.options = json.dumps({k: v for k, v in s.items() if k not in STORE_KEYS}, ensure_ascii=False)
        db.add(store)
        db.flush()
        have = set(store.franchise_codes)
        for fcode in s["franchises"]:
            if fcode not in have:
                store.franchise_links.append(StoreFranchise(franchise_code=fcode))

    for w in json.loads((Path(__file__).parent / "data" / "warehouses.json").read_text(encoding="utf-8")):
        row = db.scalar(select(Warehouse).where(Warehouse.code == w["code"])) or Warehouse(code=w["code"])
        row.name, row.country, row.address, row.note = w["name"], w["country"], w["address"], w["note"]
        db.add(row)
    db.commit()
