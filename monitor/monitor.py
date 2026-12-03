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

실제 공식몰에 접속하려면 config.json 의 "contact" 에 연락처(이메일)를 꼭 적어야 합니다.
공용 디스코드 웹후크는 프로젝트 폴더의 .env 에 DISCORD_WEBHOOK=... 으로 적습니다.
"""

import argparse
import json
import math
import os
import random
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

# Windows 는 출력을 파일·파이프로 보낼 때(로그 파일, 작업 스케줄러, Claude Code 등)
# 기본 인코딩이 cp949 라서 🔔 같은 이모지나 '—' 기호를 찍다가 프로그램이 멈춥니다.
# 그래서 항상 UTF-8 로 출력하도록 바꿉니다.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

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
BRAND_TAG = "ちいかわ"          # 거의 모든 상품에 붙는 브랜드 태그도 제외
APP_NAME = "Kokalim/0.1"
MAX_PAGES = 40                  # 한 번에 최대 40페이지 × 250개 = 1만 개까지 읽음
OUTBOX_KEY = "_outbox"          # 상태 파일 안에서 '못 보낸 알림'을 넣어 두는 칸 이름
OUTBOX_MAX_AGE = 60 * 60        # 못 보낸 알림은 1시간까지만 다시 시도 (늦은 재입고 알림은 의미 없음)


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
    tmp.replace(path)                          # 다 쓴 뒤에 바꿔치기 → 쓰다 멈춰도 원본이 안 깨짐


def load_env_file(path):
    """.env 파일의 KEY=VALUE 줄을 환경변수로 읽어 들입니다. 이미 설정된 환경변수는 덮어쓰지 않습니다."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


# ---------------------------------------------------------------- 수집
def user_agent(contact):
    """공식몰이 '누가 접속하는지' 알 수 있게 연락처를 넣은 User-Agent."""
    return f"{APP_NAME} (personal restock watcher; contact: {contact})"


def retry_after_seconds(err):
    """서버가 Retry-After 헤더로 '몇 초 뒤에 다시 오라'고 알려 주면 그 값을 씁니다(최대 10분)."""
    try:
        return min(math.ceil(float(err.headers.get("Retry-After", 0))), 600)
    except (AttributeError, TypeError, ValueError):
        return 0                               # 헤더가 없거나 날짜 형식이면 무시


def http_get_json(url, headers, label):
    """GET 요청으로 JSON 을 받습니다.
    429(너무 자주 요청함)·503(서버 바쁨)이면 점점 오래 쉬었다가 최대 4번까지 시도합니다."""
    attempts = 4
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or attempt == attempts - 1:
                raise                          # 다른 오류이거나 마지막 시도였으면 포기
            wait = max(retry_after_seconds(e), 30 * 2 ** attempt)   # 30 → 60 → 120초
            log(f"{label}: {e.code} 응답, {wait}초 쉬고 다시 시도")
            time.sleep(wait)


def fetch_products(store, contact=""):
    """상점의 전체 상품 목록을 가져옵니다.
    돌려주는 값: (상품 리스트, 목록을 끝까지 다 읽었는지 여부)
    url 이 file: 로 시작하면 로컬 파일(테스트용)."""
    url = store["url"]
    if url.startswith("file:"):
        return load_json(BASE / url[5:], {"products": []})["products"], True
    if not contact:
        raise RuntimeError('config.json 의 "contact" 에 연락처(이메일)를 적어 주세요. '
                           "공식몰에 보내는 User-Agent 에 들어갑니다.")

    headers = {"User-Agent": user_agent(contact), "Accept": "application/json"}
    max_pages = int(store.get("max_pages", MAX_PAGES))
    products = []
    for page in range(1, max_pages + 1):
        data = http_get_json(f"{url.rstrip('/')}/products.json?limit=250&page={page}",
                             headers, store["name"])
        batch = data.get("products", [])
        if not batch:                          # 빈 페이지 = 끝까지 다 읽음
            return products, True
        # (250개보다 적게 와도 바로 끝내지 않습니다. 상점이 한 페이지 개수를 더 작게
        #  제한할 수도 있어서, 빈 페이지가 나올 때까지 읽는 쪽이 안전합니다.)
        products.extend(batch)
        time.sleep(1.5)                        # 페이지 사이에도 잠깐 쉬기
    log(f"⚠ {store['name']}: {max_pages}페이지 상한에 닿았습니다. 상품이 더 있을 수 있으니 "
        f"설정의 max_pages 를 늘려 주세요. (이번에는 신상품 알림을 보내지 않습니다)")
    return products, False


# ---------------------------------------------------------------- 판별
def normalize(text):
    """전각 공백(　)·전각 영숫자 등을 보통 문자로 바꿉니다.
    예: 'ちいかわ　マスコット'(전각 공백) → 'ちいかわ マスコット'"""
    return unicodedata.normalize("NFKC", text or "")


def get_tags(product):
    """태그를 정리된 리스트로 돌려줍니다. Shopify 는 태그를 리스트 또는 '쉼표로 이은 문자열'로 줍니다."""
    tags = product.get("tags") or []
    if isinstance(tags, str):
        tags = tags.split(",")
    return [normalize(t).strip() for t in tags if t.strip()]


def detect_characters(product):
    """제목과 태그에서 캐릭터 코드를 찾아 리스트로 돌려줍니다."""
    title = normalize(product.get("title")).strip()
    for p in BRAND_PREFIXES:
        if title.startswith(p):
            title = title[len(p):]
    tag_text = " ".join(t for t in get_tags(product) if t != BRAND_TAG)
    found = []
    for code, (_, words) in CHARACTERS.items():
        if any(w in title or w in tag_text for w in words):
            found.append(code)
    return found


def find_events(store, products, state, complete=True):
    """이전 상태(state)와 비교해 재입고/신상품 이벤트를 만듭니다.
    complete=False(목록을 끝까지 못 읽음)이면, 처음 보는 옵션이 진짜 신상품인지
    목록이 잘려서 처음 보이는 것인지 구분할 수 없으므로 신상품 이벤트는 만들지 않습니다."""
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
            elif before is None and now_ok and complete:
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
                    "limited": "数量制限" in get_tags(p),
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


def webhook_of(user):
    """구독자의 디스코드 웹후크. 개인 웹후크가 없으면 .env 의 DISCORD_WEBHOOK(공용 채널)을 씁니다."""
    return (user or {}).get("discord_webhook") or os.environ.get("DISCORD_WEBHOOK", "")


def wants_event(user, ev):
    """이 구독자가 이 이벤트의 캐릭터를 구독했는지."""
    wants = set(user.get("characters", []))
    return "all" in wants or bool(wants & set(ev["characters"]))


def send_discord(webhook, text):
    req = urllib.request.Request(
        webhook, data=json.dumps({"content": text}).encode(),
        headers={"Content-Type": "application/json", "User-Agent": APP_NAME},
    )
    urllib.request.urlopen(req, timeout=10).read()


def try_send(webhook, text):
    """디스코드로 보내고 성공 여부(True/False)를 돌려줍니다.
    디스코드는 웹후크 하나당 짧은 시간에 몇 개만 받아 주므로(429 응답),
    그때는 알려 준 시간만큼 기다렸다가 한 번 더 보냅니다."""
    for attempt in range(2):
        try:
            send_discord(webhook, text)
            time.sleep(0.5)                        # 연달아 보낼 때 속도 제한에 덜 걸리도록
            return True
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 0:
                time.sleep(min(retry_after_seconds(e) or 2, 30))
                continue
            log(f"디스코드 전송 실패: {e}")
            return False
        except Exception as e:                     # 네트워크 오류 등. 알림 실패가 감시 전체를 멈추면 안 됨
            log(f"디스코드 전송 실패: {e}")
            return False
    return False


def notify(events, subscribers, outbox):
    """이벤트를 구독한 사람에게 알리고, 알림에 성공한 횟수를 돌려줍니다.
    - 여러 구독자가 같은 디스코드 채널(웹후크)을 쓰면 같은 메시지는 한 번만 보냅니다.
    - 디스코드 전송에 실패한 메시지는 outbox 에 넣어 두었다가 다음 실행 때 다시 보냅니다."""
    results = {}                                   # (웹후크, 메시지) → 전송 성공 여부
    sent = 0
    for ev in events:
        text = format_message(ev)
        for user in subscribers:
            if not wants_event(user, ev):
                continue
            hook = webhook_of(user)
            ok = True                              # 웹후크가 없으면 콘솔 출력만 하므로 항상 성공
            if hook:
                key = (hook, text)
                if key not in results:
                    results[key] = try_send(hook, text)
                    if not results[key]:
                        outbox.append({"to": user["name"], "text": text, "created": time.time()})
                ok = results[key]
            if ok:
                log(f"→ {user['name']} 님에게 알림\n{text}\n")
                sent += 1
            else:
                log(f"→ {user['name']} 님 알림 전송 실패 — 다음 실행 때 다시 보냅니다")
    return sent


def flush_outbox(outbox, subscribers):
    """지난번에 보내지 못한 알림을 다시 보냅니다. 1시간이 지난 알림은 버립니다."""
    remaining = []
    for item in outbox:
        if time.time() - item.get("created", 0) > OUTBOX_MAX_AGE:
            log(f"{item['to']} 님에게 못 보낸 알림이 1시간을 넘어 버립니다")
            continue
        user = next((u for u in subscribers if u["name"] == item["to"]), None)
        hook = webhook_of(user) if user else ""
        if not hook:
            continue                               # 구독을 그만뒀거나 웹후크가 없어졌으면 버림
        if try_send(hook, item["text"]):
            log(f"→ {item['to']} 님에게 못 보냈던 알림을 다시 보냄")
        else:
            remaining.append(item)
    outbox[:] = remaining                          # 리스트를 새로 만들지 않고 내용만 바꿈 (state 와 연결 유지)


# ---------------------------------------------------------------- 실행
def run_once(cfg, state):
    outbox = state.setdefault(OUTBOX_KEY, [])
    flush_outbox(outbox, cfg["subscribers"])
    contact = cfg.get("contact", "").strip()
    total = 0
    for store in cfg["stores"]:
        try:
            products, complete = fetch_products(store, contact)
        except Exception as e:
            log(f"{store['name']}: 가져오기 실패 — {e}")
            continue
        events = find_events(store, products, state, complete)
        log(f"{store['name']}: 상품 {len(products)}개 확인, 이벤트 {len(events)}건")
        total += notify(events, cfg["subscribers"], outbox)
    return total


def main():
    ap = argparse.ArgumentParser(description="굿즈 재입고 감시기")
    ap.add_argument("--config", default="config.json", help="없으면 config.example.json 을 복사해서 만드세요")
    ap.add_argument("--state", default=None, help="상태 파일 (기본: 설정파일이름_state.json)")
    ap.add_argument("--once", action="store_true", help="한 번만 확인하고 종료")
    args = ap.parse_args()

    load_env_file(BASE.parent / ".env")            # 프로젝트 폴더의 .env (비밀값)
    cfg_path = BASE / args.config
    cfg = load_json(cfg_path, None)
    if cfg is None:
        sys.exit(f"설정 파일이 없습니다: {cfg_path}")
    state_path = BASE / (args.state or cfg_path.stem + "_state.json")
    state = load_json(state_path, {})

    interval = max(60, int(cfg.get("interval_seconds", 120)))  # 60초 미만은 허용하지 않음
    while True:
        try:
            run_once(cfg, state)
        finally:
            save_json(state_path, state)       # 도중에 오류가 나도 지금까지의 기준선은 저장
        if args.once:
            break
        time.sleep(interval + random.uniform(0, 15))


if __name__ == "__main__":
    main()
