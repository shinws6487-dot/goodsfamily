"""
굿즈 재입고 감시기 (1단계 MVP)
-----------------------------------
Shopify 기반 공식몰(예: 치이카와 마켓)을 공식몰에 부담이 적은 두 가지 방법으로 지켜봅니다.

1) 신상품: 상품 사이트맵(sitemap)의 마지막 파일을 읽어 처음 보는 상품을 찾습니다.
   → 상품 제목/태그로 캐릭터(우사기, 하치와레 …)를 판별해 그 캐릭터 구독자에게 알림.
2) 재입고: 구독자가 '찜'한 상품만 /products/{handle}.js 로 재고를 확인합니다.
   → '품절 → 재고 있음'으로 바뀐 옵션(variant)을 그 상품을 찜한 사람에게 알림.

(전체 상품 목록 /products.json 은 공식몰이 429 로 막고 있어서 쓰지 않습니다. 2026-12-03 확인)
알림에는 상품 페이지 링크와 '장바구니 바로 담기' 링크가 들어갑니다.
자동 구매는 하지 않습니다. 구매 버튼은 사용자가 직접 누릅니다.

표준 라이브러리만 사용하므로 설치할 것이 없습니다.

실행 예)
  python monitor.py --once                  # 한 번만 확인
  python monitor.py                         # 계속 감시 (기본 120초 간격)
  python monitor.py --once --config test_config.json   # 모의 데이터로 테스트

실제 공식몰에 접속하려면 config.json 의 "contact" 에 연락처를 꼭 적어야 합니다.
공용 디스코드 웹후크는 프로젝트 폴더의 .env 에 DISCORD_WEBHOOK=... 으로 적습니다.
"""

import argparse
import json
import math
import os
import random
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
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

BRAND_PREFIXES = ["ちいかわ ", "ちいかわの"]  # 거의 모든 상품명 앞에 붙는 브랜드명은 캐릭터 판별에서 제외
# 'ちいかわ'가 들어 있지만 캐릭터가 아니라 매장·시리즈 이름인 것들 (2026-12 사이트맵 제목 1,000개로 확인)
SERIES_NAMES = ["ちいかわらんど", "ちいかわ飯店", "ちいかわカフェ", "ちいかわステーション",
                "ちいかわマーケット", "ちいかわ観光", "ちいかわKANSAI"]
BRAND_TAG = "ちいかわ"          # 거의 모든 상품에 붙는 브랜드 태그도 제외
APP_NAME = "Kokalim/0.1"

REQUEST_GAP = 1.5               # 공식몰에 연달아 요청할 때 사이에 쉬는 시간(초)
MAX_NEW_PER_RUN = 20            # 한 번에 정보를 확인할 신상품 최대 개수 (나머지는 다음 회차에)
WATCH_PER_RUN = 10              # 한 번에 재고를 확인할 찜 상품 최대 개수 (많으면 돌아가며 확인)

OUTBOX_KEY = "_outbox"          # 상태 파일 안에서 '못 보낸 알림'을 넣어 두는 칸 이름
OUTBOX_MAX_AGE = 60 * 60        # 못 보낸 알림은 1시간까지만 다시 시도 (늦은 재입고 알림은 의미 없음)

# 사이트맵 XML 의 이름공간(namespace). 태그 이름 앞에 붙는 긴 주소를 짧게 부르기 위한 표
SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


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


# ---------------------------------------------------------------- 수집: 공통
def user_agent(contact):
    """공식몰이 '누가 접속하는지' 알 수 있게 연락처를 넣은 User-Agent."""
    return f"{APP_NAME} (personal restock watcher; contact: {contact})"


def retry_after_seconds(err):
    """서버가 Retry-After 헤더로 '몇 초 뒤에 다시 오라'고 알려 주면 그 값을 씁니다(최대 10분)."""
    try:
        return min(math.ceil(float(err.headers.get("Retry-After", 0))), 600)
    except (AttributeError, TypeError, ValueError):
        return 0                               # 헤더가 없거나 날짜 형식이면 무시


def http_get_text(url, headers, label):
    """GET 요청으로 받은 내용을 문자열로 돌려줍니다.
    429(너무 자주 요청함)·503(서버 바쁨)이면 점점 오래 쉬었다가 최대 4번까지 시도합니다."""
    attempts = 4
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or attempt == attempts - 1:
                raise                          # 다른 오류이거나 마지막 시도였으면 포기
            wait = max(retry_after_seconds(e), 30 * 2 ** attempt)   # 30 → 60 → 120초
            log(f"{label}: {e.code} 응답, {wait}초 쉬고 다시 시도")
            time.sleep(wait)


def read_url(store, path, contact):
    """상점 주소 + path(예: '/sitemap.xml')의 내용을 문자열로 읽습니다.
    상점 url 이 file: 로 시작하면 인터넷 대신 로컬 폴더에서 읽습니다(테스트용, '?' 뒤는 무시)."""
    base = store["url"]
    if base.startswith("file:"):
        local = BASE / base[5:] / path.split("?")[0].lstrip("/")
        return local.read_text(encoding="utf-8")
    if not contact:
        raise RuntimeError('config.json 의 "contact" 에 연락처를 적어 주세요. '
                           "공식몰에 보내는 User-Agent 에 들어갑니다.")
    text = http_get_text(base.rstrip("/") + path, {"User-Agent": user_agent(contact)}, store["name"])
    time.sleep(REQUEST_GAP)                    # 다음 요청까지 잠깐 쉬기
    return text


def read_product(store, handle, contact):
    """상품 하나의 정보를 /products/{handle}.js 에서 읽습니다. 없어진 상품이면 None."""
    try:
        return json.loads(read_url(store, f"/products/{handle}.js", contact))
    except FileNotFoundError:                  # 테스트용 로컬 폴더에 파일이 없음
        return None
    except urllib.error.HTTPError as e:
        if e.code == 404:                      # 판매 종료 등으로 상품 페이지가 사라짐
            log(f"{store['name']}: 상품 {handle} 을(를) 찾을 수 없음 (404)")
            return None
        raise


def to_handle(text):
    """상품 주소나 handle 을 handle 로 바꿉니다.
    예: 'https://chiikawamarket.jp/products/4589468448334?variant=1' → '4589468448334'"""
    text = text.strip()
    if "/products/" in text:
        text = text.split("/products/", 1)[1]
    return text.split("?")[0].split("/")[0].removesuffix(".js")


# ---------------------------------------------------------------- 수집: 사이트맵
def parse_xml(text):
    """XML 문자열을 읽습니다.
    정상적인 사이트맵에는 DOCTYPE·ENTITY 선언이 없으므로, 있으면 거부합니다.
    (엔티티를 이용해 메모리를 폭발시키는 'XML 폭탄' 같은 공격을 막기 위해)"""
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("사이트맵에 DOCTYPE/ENTITY 선언이 있어 읽지 않습니다")
    return ET.fromstring(text)


def product_sitemaps(index_xml):
    """사이트맵 목차에서 상품 사이트맵의 (번호, 경로) 목록을 번호 순서로 돌려줍니다.
    /ko/, /en/ 같은 언어별 사본과 상품이 아닌 사이트맵(pages, blogs …)은 뺍니다."""
    found = []
    for loc in parse_xml(index_xml).iterfind("sm:sitemap/sm:loc", SITEMAP_NS):
        url = urllib.parse.urlparse(loc.text.strip())
        m = re.fullmatch(r"/sitemap_products_(\d+)\.xml", url.path)
        if m:
            path = url.path + (f"?{url.query}" if url.query else "")
            found.append((int(m.group(1)), path))
    return sorted(found)


def product_handles(sitemap_xml):
    """상품 사이트맵에서 상품 handle 목록을 꺼냅니다. (…/products/4589468448334 → '4589468448334')"""
    handles = []
    for loc in parse_xml(sitemap_xml).iterfind("sm:url/sm:loc", SITEMAP_NS):
        path = urllib.parse.urlparse(loc.text.strip()).path
        if path.startswith("/products/"):
            handles.append(path.split("/")[2])
    return handles


# ---------------------------------------------------------------- 판별
def normalize(text):
    """전각 공백(　)·전각 괄호 등을 보통 문자로 바꿉니다.
    예: 'ちいかわ　マスコット（うさぎ）' → 'ちいかわ マスコット(うさぎ)'"""
    return unicodedata.normalize("NFKC", text or "")


def get_tags(product):
    """태그를 정리된 리스트로 돌려줍니다. Shopify 는 태그를 리스트 또는 '쉼표로 이은 문자열'로 줍니다."""
    tags = product.get("tags") or []
    if isinstance(tags, str):
        tags = tags.split(",")
    return [normalize(t).strip() for t in tags if t.strip()]


def strip_brand(text):
    """캐릭터가 아닌 브랜드·시리즈명을 지웁니다.
    예: '【予約】ちいかわ飯店 クリアファイル(ネオン)' → ' クリアファイル(ネオン)'
        'ちいかわ アクリルマグネット(ハチワレ)'   → 'アクリルマグネット(ハチワレ)'"""
    text = re.sub(r"^(【[^】]*】\s*)+", "", text)      # 맨 앞 【予約】【完売】 같은 표시
    for name in SERIES_NAMES:                          # 시리즈명은 제목 중간에 나와도 지움
        text = text.replace(name, " ")
    for p in BRAND_PREFIXES:                           # 맨 앞 브랜드명 'ちいかわ ' / 'ちいかわの'
        if text.startswith(p):
            text = text[len(p):]
    return text


def detect_characters(product):
    """제목과 태그에서 캐릭터 코드를 찾아 리스트로 돌려줍니다."""
    title = strip_brand(normalize(product.get("title")).strip())
    tag_text = " ".join(strip_brand(t) for t in get_tags(product) if t != BRAND_TAG)
    found = []
    for code, (_, words) in CHARACTERS.items():
        if any(w in title or w in tag_text for w in words):
            found.append(code)
    return found


# ---------------------------------------------------------------- 이벤트 만들기
def format_price(price):
    """가격을 '1,980' 처럼 바꿉니다.
    상품 .js 는 가격을 100배 한 정수로 줍니다(1,980엔 → 198000). 문자열이면 그대로 엔 단위."""
    if isinstance(price, int):
        price = price // 100
    try:
        return f"{int(float(price)):,}"
    except (TypeError, ValueError):
        return str(price)


def make_event(kind, store, product, variant):
    """알림 한 건에 필요한 정보를 모읍니다."""
    base = store["shop_url"] if store["url"].startswith("file:") else store["url"]
    base = base.rstrip("/")
    option = variant.get("title")
    return {
        "kind": kind,
        "store": store["name"],
        "handle": product["handle"],
        "title": product["title"] + ("" if option in (None, "Default Title") else f" / {option}"),
        "price": format_price(variant.get("price")),
        "characters": detect_characters(product),
        "product_url": f"{base}/products/{product['handle']}",
        "cart_url": f"{base}/cart/{variant['id']}:1",
        "limited": "数量制限" in get_tags(product),
        "available": bool(variant.get("available")),
    }


# ---------------------------------------------------------------- 감시 1: 신상품
def check_new_products(store, contact, st, events):
    """마지막 상품 사이트맵에서 처음 보는 상품을 찾아 '신상품' 이벤트를 events 에 넣습니다.
    st 는 이 상점의 상태(dict)입니다. 첫 실행은 기준선만 저장하고 알리지 않습니다.
    도중에 오류가 나도, 그때까지 확인한 상품은 이미 events·st 에 들어 있어 잃지 않습니다."""
    sitemaps = product_sitemaps(read_url(store, "/sitemap.xml", contact))
    if not sitemaps:
        log(f"{store['name']}: 상품 사이트맵을 찾지 못했습니다")
        return
    last_n = sitemaps[-1][0]
    # 상품 ID 순서로 나뉘어 있으므로 새 상품은 마지막 파일에 들어갑니다.
    # 마지막 파일 번호가 바뀌었다면(1,000개가 차서 새 파일이 생김) 바로 앞 파일도 한 번 더 읽습니다.
    changed = st.get("sitemap_n") not in (None, last_n)
    handles = []
    for _, path in (sitemaps[-2:] if changed else sitemaps[-1:]):
        handles += product_handles(read_url(store, path, contact))

    if "known" not in st:                      # 첫 실행: 지금 있는 상품을 기준선으로 저장
        st["known"] = sorted(set(handles))
        st["sitemap_n"] = last_n
        log(f"{store['name']}: 첫 실행 — 상품 {len(handles)}개 기준선 저장")
        return

    known = set(st["known"]) & set(handles)    # 사이트맵에서 빠진 상품은 기억에서도 지움
    new = [h for h in handles if h not in known]
    if len(new) > MAX_NEW_PER_RUN:
        log(f"{store['name']}: 신상품 {len(new)}개 중 {MAX_NEW_PER_RUN}개만 이번에 확인 (나머지는 다음 회차)")
    for handle in new[:MAX_NEW_PER_RUN]:
        product = read_product(store, handle, contact)
        known.add(handle)
        st["known"] = sorted(known)            # 확인한 상품은 바로 기억 (중간에 멈춰도 중복 알림 없음)
        if not product or not product.get("variants"):
            continue
        variants = product["variants"]
        variant = next((v for v in variants if v.get("available")), variants[0])  # 살 수 있는 옵션 우선
        events.append(make_event("신상품", store, product, variant))
    st["known"] = sorted(known)
    st["sitemap_n"] = last_n


# ---------------------------------------------------------------- 감시 2: 찜한 상품 재입고
def check_watched(store, contact, st, handles, events):
    """찜한 상품의 재고를 확인해, '품절 → 재고 있음'이면 '재입고' 이벤트를 events 에 넣습니다.
    공식몰 부담을 줄이려고 한 번에 WATCH_PER_RUN 개씩 돌아가며 확인합니다.
    처음 확인하는 상품은 기준선만 저장합니다."""
    if not handles:
        return
    handles = sorted(handles)
    start = st.get("cursor", 0) % len(handles)
    batch = (handles[start:] + handles[:start])[:WATCH_PER_RUN]   # 지난번에 멈춘 곳부터
    variants = st.setdefault("variants", {})
    for i, handle in enumerate(batch):
        product = read_product(store, handle, contact)
        for v in (product or {}).get("variants", []):
            key = str(v["id"])
            now_ok = bool(v.get("available"))
            before = variants.get(key)
            variants[key] = now_ok
            if before is False and now_ok:
                events.append(make_event("재입고", store, product, v))
        st["cursor"] = (start + i + 1) % len(handles)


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
    if not ev.get("available", True):
        lines.append("※ 지금은 품절(또는 판매 전) 상태입니다")
    return "\n".join(lines)


def webhook_of(user):
    """구독자의 디스코드 웹후크. 개인 웹후크가 없으면 .env 의 DISCORD_WEBHOOK(공용 채널)을 씁니다."""
    return (user or {}).get("discord_webhook") or os.environ.get("DISCORD_WEBHOOK", "")


def watched_handles(user):
    """구독자가 찜한 상품들의 handle 집합."""
    return {to_handle(w) for w in user.get("watch", []) if w.strip()}


def wants_event(user, ev):
    """이 구독자에게 이 알림을 보낼지.
    재입고는 그 상품을 찜한 사람에게만, 신상품은 그 캐릭터를 구독한 사람에게 보냅니다."""
    if ev["kind"] == "재입고":
        return ev["handle"] in watched_handles(user)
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
    """이벤트를 받을 사람에게 알리고, 알림에 성공한 횟수를 돌려줍니다.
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
    watched = set()
    for user in cfg["subscribers"]:
        watched |= watched_handles(user)

    total = 0
    for store in cfg["stores"]:
        st = state.setdefault(store["name"], {})
        events = []
        try:
            check_new_products(store, contact, st, events)
            check_watched(store, contact, st, watched, events)
        except Exception as e:
            # 429 등으로 멈추면 이번 회차는 여기까지. 그때까지 찾은 이벤트는 아래에서 그대로 알립니다.
            log(f"{store['name']}: 확인 중 오류 — {e} (이번 회차는 여기까지)")
        log(f"{store['name']}: 찜 상품 {len(watched)}개 감시 중, 이벤트 {len(events)}건")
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
