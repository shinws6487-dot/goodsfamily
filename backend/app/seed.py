"""기본 데이터 넣기: 브랜드·캐릭터(monitor/franchises.json), 공식몰(monitor/config.example.json), 창고(data/warehouses.json).
서버가 켜질 때마다 실행되지만, 이미 있는 것은 고치기만 하고 두 번 넣지 않습니다(upsert).
설정에서 빠진 공식몰(예: 주소가 바뀐 몰의 예전 줄)은 정리합니다 — 상품 기록이 없으면 지우고, 있으면 '은퇴'로 숨김."""
import json
from pathlib import Path

from sqlalchemy import select

from .mon import monitor
from .models import Character, Franchise, Product, Store, StoreFranchise, Warehouse
from .settings import ROOT

STORE_KEYS = {"name", "url", "currency", "franchises", "type", "enabled"}   # 나머지(note, kind, verified …)는 options 로


def retire_missing(db, urls):
    """설정에 없는 공식몰 정리. (테스트·관리자가 만든 file: 상점은 건드리지 않음)
    상품 기록이 있으면 지우지 않고 은퇴 표시 → 예전 입고 소식·찜·주문 기록은 그대로 남음"""
    for store in db.scalars(select(Store)).all():
        if store.base_url in urls or not store.base_url.startswith("http"):
            continue
        if db.scalar(select(Product.id).where(Product.store_id == store.id).limit(1)) is None:
            db.delete(store)
        else:
            store.enabled = False
            store.options = json.dumps(store.opts | {"retired": True}, ensure_ascii=False)
    db.flush()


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

    configured = json.loads(Path(stores_file).read_text(encoding="utf-8"))["stores"]
    for s in configured:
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
        for link in list(store.franchise_links):                 # 설정에서 뺀 브랜드 연결도 정리
            if link.franchise_code not in s["franchises"]:
                store.franchise_links.remove(link)
    retire_missing(db, {s["url"] for s in configured})

    for w in json.loads((Path(__file__).parent / "data" / "warehouses.json").read_text(encoding="utf-8")):
        row = db.scalar(select(Warehouse).where(Warehouse.code == w["code"])) or Warehouse(code=w["code"])
        row.name, row.country, row.address, row.note = w["name"], w["country"], w["address"], w["note"]
        db.add(row)
    db.commit()
