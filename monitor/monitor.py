"""
굿즈 재입고 감시기 (1단계 MVP)
-----------------------------------
- Shopify 기반 공식몰(예: 치이카와 마켓)의 /products.json 을 주기적으로 읽어
  '품절 → 재고 있음' 으로 바뀐 옵션(variant)과 새로 올라온 상품을 찾습니다.
- 상품 제목/태그로 캐릭터(우사기, 하치와레 …)를 판별하고,
  그 캐릭터를 구독한 사람에게만 알림을 보냅니다.
- 알림에는 상품 페이지 링크와 '장바구니 바로 담기' 링크가 들어갑니다.
  (자동 구매는 하지 않습니다. 구매 버튼은 사용자가 직접 누릅니다.)

표준 라이브러리만 사용하므로 설치할 것이 없습니다.

실행 예)
  python monitor.py --once                  # 한 번만 확인
  python monitor.py                         # 계속 감시 (기본 120초 간격)
  python monitor.py --once --config test_config.json   # 모의 데이터로 테스트
"""

import argparse
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent

# 캐릭터 사전: 코드 → (한국어 이름, 일본어 표기들)
CHARACTERS = {
    "chiikawa":  ("치이카와",     ["ちいかわ"]),
    "hachiware": ("하치와레",     ["ハチワレ"]),
    "usagi":     ("우사기",       ["うさぎ"]),
    "momonga":   ("모몽가",       ["モモンガ"]),
    "kurimanju": ("쿠리만쥬",     ["くりまんじゅう"]),
    "rakko":     ("랏코",         ["ラッコ"]),
    "shisa":     ("시사",         ["シーサー"]),
    "furuhonya": ("후루혼야",     ["古本屋"]),
}

BRAND_PREFIXES = ["ちいかわ "]  # 거의 모든 상품명 앞에 붙는 브랜드명은 캐릭터 판별에서 제외
USER_AGENT = "GoodsRestockWatcher/0.1 (personal project; contact: you@example.com)"


def log(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(path, data):
    tmp = Path(str(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


# ---------------------------------------------------------------- 수집
def fetch_products(store, max_pages=10):
    """상점의 전체 상품 목록을 가져옵니다. url 이 file: 로 시작하면 로컬 파일(테스트용)."""
    url = store["url"]
    if url.startswith("file:"):
        return load_json(BASE / url[5:], {"products": []})["products"]

    products = []
    for page in range(1, max_pages + 1):
        req = urllib.request.Request(
            f"{url.rstrip('/')}/products.json?limit=250&page={page}",
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    batch = json.load(r).get("products", [])
                break
            except urllib.error.HTTPError as e:
                if e.code in (429, 503):           # 너무 자주 요청함 → 점점 오래 쉬기
                    wait = 30 * (2 ** attempt)
                    log(f"{store['name']}: {e.code} 응답, {wait}초 대기")
                    time.sleep(wait)
                    continue
                raise
        else:
            raise RuntimeError("재시도 횟수 초과")
        if not batch:
            break
        products.extend(batch)
        time.sleep(1.5)                            # 페이지 사이에도 잠깐 쉬기
    return products


# ---------------------------------------------------------------- 판별
def detect_characters(product):
    """제목과 태그에서 캐릭터 코드를 찾아 리스트로 돌려줍니다."""
    title = product.get("title", "")
    for p in BRAND_PREFIXES:
        if title.startswith(p):
            title = title[len(p):]
    tags = product.get("tags", [])
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]
    tag_text = " ".join(t for t in tags if t != "ちいかわ")  # 브랜드 태그 제외
    found = []
    for code, (_, words) in CHARACTERS.items():
        if any(w in title or w in tag_text for w in words):
            found.append(code)
    return found


def find_events(store, products, state):
    """이전 상태(state)와 비교해 재입고/신상품 이벤트를 만듭니다."""
    prev = state.setdefault(store["name"], {})
    first_run = not prev
    events = []
    for p in products:
        chars = detect_characters(p)
        for v in p.get("variants", []):
            key = str(v["id"])
            now_ok = bool(v.get("available"))
            before = prev.get(key)
            prev[key] = now_ok
            if first_run:
                continue                           # 첫 실행은 기준선만 저장 (알림 폭탄 방지)
            kind = None
            if before is False and now_ok:
                kind = "재입고"
            elif before is None and now_ok:
                kind = "신상품"
            if kind:
                base = store["url"] if not store["url"].startswith("file:") else store["shop_url"]
                events.append({
                    "kind": kind,
                    "store": store["name"],
                    "title": p["title"] + ("" if v.get("title") in (None, "Default Title") else f" / {v['title']}"),
                    "price": v.get("price"),
                    "characters": chars,
                    "product_url": f"{base.rstrip('/')}/products/{p['handle']}",
                    "cart_url": f"{base.rstrip('/')}/cart/{v['id']}:1",
                    "limited": "数量制限" in (p.get("tags") or []),
                })
    if first_run:
        log(f"{store['name']}: 첫 실행 — 옵션 {len(prev)}개 기준선 저장")
    return events


# ---------------------------------------------------------------- 알림
def format_message(ev):
    names = ", ".join(CHARACTERS[c][0] for c in ev["characters"]) or "기타"
    lines = [
        f"🔔 [{ev['kind']}] {names}",
        f"{ev['title']}  ¥{ev['price']}",
        f"상품 페이지: {ev['product_url']}",
        f"장바구니 바로 담기: {ev['cart_url']}",
    ]
    if ev["limited"]:
        lines.append("※ 1인 구매 수량 제한 상품")
    return "\n".join(lines)


def send_discord(webhook, text):
    req = urllib.request.Request(
        webhook, data=json.dumps({"content": text}).encode(),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
    )
    urllib.request.urlopen(req, timeout=10).read()


def notify(events, subscribers):
    sent = 0
    for ev in events:
        for user in subscribers:
            wants = set(user.get("characters", []))
            if "all" not in wants and not wants.intersection(ev["characters"]):
                continue
            text = format_message(ev)
            hook = user.get("discord_webhook") or os.environ.get("DISCORD_WEBHOOK", "")
            if hook:
                try:
                    send_discord(hook, text)
                except Exception as e:             # 알림 실패가 감시 전체를 멈추면 안 됨
                    log(f"디스코드 전송 실패({user['name']}): {e}")
            log(f"→ {user['name']} 님에게 알림\n{text}\n")
            sent += 1
    return sent


# ---------------------------------------------------------------- 실행
def run_once(cfg, state):
    total = 0
    for store in cfg["stores"]:
        try:
            products = fetch_products(store)
        except Exception as e:
            log(f"{store['name']}: 가져오기 실패 — {e}")
            continue
        events = find_events(store, products, state)
        log(f"{store['name']}: 상품 {len(products)}개 확인, 이벤트 {len(events)}건")
        total += notify(events, cfg["subscribers"])
    return total


def main():
    ap = argparse.ArgumentParser(description="굿즈 재입고 감시기")
    ap.add_argument("--config", default="config.json", help="없으면 config.example.json 을 복사해서 만드세요")
    ap.add_argument("--state", default=None, help="상태 파일 (기본: 설정파일이름_state.json)")
    ap.add_argument("--once", action="store_true", help="한 번만 확인하고 종료")
    args = ap.parse_args()

    cfg_path = BASE / args.config
    cfg = load_json(cfg_path, None)
    if cfg is None:
        sys.exit(f"설정 파일이 없습니다: {cfg_path}")
    state_path = BASE / (args.state or cfg_path.stem + "_state.json")
    state = load_json(state_path, {})

    interval = max(60, int(cfg.get("interval_seconds", 120)))  # 60초 미만은 허용하지 않음
    while True:
        run_once(cfg, state)
        save_json(state_path, state)
        if args.once:
            break
        time.sleep(interval + random.uniform(0, 15))


if __name__ == "__main__":
    main()
