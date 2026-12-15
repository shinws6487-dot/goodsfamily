"""
굿즈 재입고 감시기
-----------------------------------
전 세계 굿즈 공식몰(치이카와 마켓, 산리오, 라인프렌즈, 토키도키, 포켓몬센터 …)을
공식몰에 부담이 적은 방법으로 지켜봅니다. 공식몰마다 정보를 꺼내는 방법은 collectors/ 의
수집기가 맡습니다(Shopify: 사이트맵 + 상품 .js / 그 밖의 몰: 사이트맵 + 상품 페이지의 JSON-LD).

1) 신상품: 상품 사이트맵(sitemap)의 마지막 파일을 읽어 처음 보는 상품을 찾습니다.
   → 상품 제목/태그로 브랜드·캐릭터(우사기, 쿠로미, 코야 …)를 판별해 그 캐릭터 구독자에게 알림.
     브랜드·캐릭터 사전은 franchises.json, 감시할 공식몰은 config.json 의 stores 에 있습니다.
2) 재입고: 구독자가 '찜'한 상품만 /products/{handle}.js 로 재고를 확인합니다.
   → '품절 → 재고 있음'으로 바뀐 옵션(variant)을 그 상품을 찜한 사람에게 알림.
3) 공지: 공식몰 블로그의 RSS/Atom 피드에서 새 글(예약·추첨 안내)을 찾아 그 브랜드 구독자에게 알림.

받는 사람마다 '조용한 시간'(예: 밤 0시~7시)을 정할 수 있고, 그동안의 알림은 모아 두었다가 아침에 보냅니다.
같은 알림이 짧은 시간에 두 번 가지 않게 30분 동안 기억합니다.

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
from datetime import datetime, timezone
from pathlib import Path

from collectors import get_collector
from collectors.common import SITEMAP_NS, parse_xml, product_handles   # noqa: F401 (테스트·다른 모듈에서 씀)
from collectors.shopify import product_sitemaps                         # noqa: F401

# Windows 는 출력을 파일·파이프로 보낼 때(로그 파일, 작업 스케줄러, Claude Code 등)
# 기본 인코딩이 cp949 라서 🔔 같은 이모지나 '—' 기호를 찍다가 프로그램이 멈춥니다.
# 그래서 항상 UTF-8 로 출력하도록 바꿉니다.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).resolve().parent

# 브랜드(작품)·캐릭터 사전. 내용은 franchises.json 에 있습니다. ("_" 로 시작하는 칸은 설명이라 뺌)
# 예: FRANCHISES["sanrio"]["characters"]["kuromi"] → {"name_ko": "쿠로미", "keywords": [...], "color": ...}
FRANCHISES = {k: v for k, v in json.loads((BASE / "franchises.json").read_text(encoding="utf-8")).items()
              if not k.startswith("_")}

APP_NAME = "Kokalim/0.1"
CURRENCY_SIGNS = {"JPY": "¥", "USD": "$", "EUR": "€", "KRW": "₩", "GBP": "£"}

REQUEST_GAP = 1.5               # 공식몰에 연달아 요청할 때 사이에 쉬는 시간(초)
MAX_NEW_PER_RUN = 20            # 한 번에 정보를 확인할 신상품 최대 개수 (나머지는 다음 회차에)
WATCH_PER_RUN = 10              # 한 번에 재고를 확인할 찜 상품 최대 개수 (많으면 돌아가며 확인)

OUTBOX_KEY = "_outbox"          # 상태 파일 안에서 '못 보낸 알림'을 넣어 두는 칸 이름
OUTBOX_MAX_AGE = 60 * 60        # 못 보낸 알림은 1시간까지만 다시 시도 (늦은 재입고 알림은 의미 없음)
SENT_KEY = "_sent"              # 최근에 보낸 알림 기록 (중복 방지)
DEDUP_SECONDS = 30 * 60         # 같은 사람에게 같은 알림은 30분 안에 다시 보내지 않음 (재고가 깜빡일 때)
HELD_KEY = "_held"              # 조용한 시간이라 미뤄 둔 알림
HELD_MAX_AGE = 10 * 60 * 60     # 미뤄 둔 알림은 10시간까지만 보관
FEED_SEEN_MAX = 200             # 피드마다 기억할 글 개수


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
    time.sleep(max(REQUEST_GAP, store.get("request_gap", 0)))   # 다음 요청까지 쉬기 (몰이 정한 Crawl-delay 가 더 길면 그만큼)
    return text


def reader(store, contact):
    """수집기에게 넘겨줄 '읽기 함수'. 수집기는 경로만 알면 되고, 요청 간격·연락처는 여기서 처리합니다."""
    return lambda path: read_url(store, path, contact)


def read_product(store, handle, contact):
    """상품 하나의 정보를 수집기로 읽습니다(Shopify 는 /products/{handle}.js). 없어진 상품이면 None."""
    try:
        return get_collector(store).fetch_product(store, handle, reader(store, contact))
    except FileNotFoundError:                  # 테스트용 로컬 폴더에 파일이 없음
        return None
    except urllib.error.HTTPError as e:
        if e.code == 404:                      # 판매 종료 등으로 상품 페이지가 사라짐
            log(f"{store['name']}: 상품 {handle} 을(를) 찾을 수 없음 (404)")
            return None
        raise


def to_handle(text, prefix="/products/"):
    """상품 주소나 handle 을 handle 로 바꿉니다.
    예: 'https://chiikawamarket.jp/products/4589468448334?variant=1' → '4589468448334'"""
    text = text.strip()
    for p in (prefix, "/products/"):
        if p in text:
            text = text.split(p, 1)[1]
            break
    return text.split("?")[0].split("#")[0].split("/")[0].removesuffix(".js")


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


def strip_brand(text, franchise):
    """이 브랜드에서 캐릭터가 아닌 브랜드·시리즈명을 지웁니다. (지울 말은 franchises.json 에)
    예: '【予約】ちいかわ飯店 クリアファイル(ネオン)' → ' クリアファイル(ネオン)'
        'ちいかわ アクリルマグネット(ハチワレ)'   → 'アクリルマグネット(ハチワレ)'"""
    text = re.sub(r"^(【[^】]*】\s*)+", "", text)      # 맨 앞 【予約】【完売】 같은 표시
    for word in franchise.get("strip_words", []):     # 시리즈명은 제목 중간에 나와도 지움
        text = text.replace(word, " ")
    for p in franchise.get("strip_prefixes", []):     # 맨 앞 브랜드명 'ちいかわ ' 등
        if text.startswith(p):
            text = text[len(p):]
    return text


def has_keyword(text, keyword):
    """text 안에 keyword 가 있는지 확인합니다.
    - 일본어·한국어: 그냥 들어 있으면 OK ('ちいかわクリニック' 안의 'ちいかわ'도 OK)
    - 영어: 단어 단위로만 (MANG 이 Mango 에, VAN 이 Vans 에 걸리지 않게).
      보통은 대소문자를 무시하지만, 전부 대문자(KOYA, BROWN)면 대소문자까지 같아야 함
      (라인프렌즈 상품명의 색 이름 'Brown' 과 캐릭터 'BROWN' 을 구분하려고)"""
    if not keyword.isascii():
        return keyword in text
    flags = 0 if keyword.isupper() else re.IGNORECASE
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(keyword)}(?![A-Za-z0-9])", text, flags) is not None


def store_franchises(store):
    """이 상점에서 파는 브랜드 코드 목록 (config 에 없으면 모든 브랜드). 사전에 없는 코드는 뺍니다."""
    return [f for f in store.get("franchises", list(FRANCHISES)) if f in FRANCHISES]


def detect_characters(product, franchise_codes=None):
    """제목과 태그에서 캐릭터를 찾아 '브랜드:캐릭터' 목록으로 돌려줍니다.
    예: 'Kuromi Plush' → ['sanrio:kuromi'],  'ちいかわ マスコット(ハチワレ)' → ['chiikawa:hachiware']
    franchise_codes: 이 상점에서 파는 브랜드들 (없으면 모든 브랜드에서 찾음)"""
    title = normalize(product.get("title")).strip()
    tags = get_tags(product)
    found = []
    for fcode in franchise_codes or FRANCHISES:
        franchise = FRANCHISES[fcode]
        text = strip_brand(title, franchise)
        tag_text = " ".join(strip_brand(t, franchise) for t in tags if t not in franchise.get("ignore_tags", []))
        # 긴 키워드부터 찾고, 찾은 일본어 키워드는 지워 둡니다.
        # 'コリラックマ'(코리락쿠마) 안에 'リラックマ'(리락쿠마)가 들어 있어서 둘 다 걸리는 것을 막으려고.
        pairs = sorted(((kw, ccode) for ccode, ch in franchise["characters"].items() for kw in ch["keywords"]),
                       key=lambda pair: -len(pair[0]))
        hits = set()
        for kw, ccode in pairs:
            if has_keyword(text, kw) or has_keyword(tag_text, kw):
                hits.add(ccode)
                if not kw.isascii():
                    text, tag_text = text.replace(kw, " "), tag_text.replace(kw, " ")
        found += [f"{fcode}:{c}" for c in franchise["characters"] if c in hits]   # 사전 순서대로
    return found


def character_label(key):
    """'sanrio:kuromi' → '쿠로미(산리오)'. 캐릭터 이름과 브랜드 이름이 같으면 한 번만."""
    fcode, _, ccode = key.partition(":")
    franchise = FRANCHISES.get(fcode, {})
    character = franchise.get("characters", {}).get(ccode)
    if not character:
        return key
    if character["name_ko"] == franchise["name_ko"]:
        return character["name_ko"]
    return f"{character['name_ko']}({franchise['name_ko']})"


# ---------------------------------------------------------------- 이벤트 만들기
def format_price(price, currency="JPY"):
    """가격을 통화 기호와 함께 '¥1,980', '$55.00' 처럼 바꿉니다.
    상품 .js 는 가격을 100배 한 정수로 줍니다(¥1,980 → 198000, $55.00 → 5500).
    문자열이면 이미 원래 단위입니다."""
    sign = CURRENCY_SIGNS.get(currency, currency + " ")
    try:
        amount = price / 100 if isinstance(price, int) else float(price)
    except (TypeError, ValueError):
        return str(price)
    if currency in ("JPY", "KRW"):                     # 소수점이 없는 통화
        return f"{sign}{amount:,.0f}"
    return f"{sign}{amount:,.2f}"


def price_minor(price):
    """가격을 '100배 정수'로 맞춥니다(DB 저장용). 198000 → 198000, '27.99' → 2799, 없으면 None"""
    if isinstance(price, int):
        return price
    try:
        return round(float(price) * 100)
    except (TypeError, ValueError):
        return None


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def make_event(kind, store, product, variant):
    """알림 한 건에 필요한 정보를 모읍니다."""
    base = store["shop_url"] if store["url"].startswith("file:") else store["url"]
    base = base.rstrip("/")
    prefix = store.get("product_prefix", "/products/")
    option = variant.get("title")
    brands = store_franchises(store)
    characters = detect_characters(product, brands)
    # 어느 브랜드 상품인지: 찾은 캐릭터의 브랜드, 못 찾았으면 한 브랜드만 파는 상점일 때 그 브랜드
    franchises = sorted({c.split(":")[0] for c in characters}) or (brands if len(brands) == 1 else [])
    return {
        "kind": kind,
        "store": store["name"],
        "handle": product["handle"],
        "title": product["title"] + ("" if option in (None, "Default Title") else f" / {option}"),
        "price": format_price(variant.get("price"), store.get("currency", "JPY")),
        "characters": characters,
        "franchises": franchises,
        "product_url": f"{base}{prefix}{product['handle']}",
        "cart_url": get_collector(store).cart_url(base, variant),
        "limited": "数量制限" in get_tags(product),
        "available": bool(variant.get("available")),
        # 아래는 DB 저장·알림 지연 측정용 (backend 의 worker 가 씀)
        "variant_id": str(variant.get("id", "")),
        "variant_title": variant.get("title"),
        "price_minor": price_minor(variant.get("price")),
        "currency": store.get("currency", "JPY"),
        "tags": get_tags(product),
        "published_at": product.get("published_at"),   # 공식몰이 상품을 공개한 시각 (Shopify .js 에 있음)
        "detected_at": now_iso(),                       # 감시기가 찾은 시각
    }


# ---------------------------------------------------------------- 감시 1: 신상품
def check_new_products(store, contact, st, events):
    """마지막 상품 사이트맵에서 처음 보는 상품을 찾아 '신상품' 이벤트를 events 에 넣습니다.
    st 는 이 상점의 상태(dict)입니다. 첫 실행은 기준선만 저장하고 알리지 않습니다.
    도중에 오류가 나도, 그때까지 확인한 상품은 이미 events·st 에 들어 있어 잃지 않습니다."""
    handles, last_n = get_collector(store).list_handles(store, reader(store, contact), st)
    if handles is None:
        log(f"{store['name']}: 상품 사이트맵을 찾지 못했습니다")
        return

    if "known" not in st:                      # 첫 실행: 지금 있는 상품을 기준선으로 저장
        st["known"] = sorted(set(handles))
        st["sitemap_n"] = last_n
        log(f"{store['name']}: 첫 실행 — 상품 {len(handles)}개 기준선 저장")
        return

    known = set(st["known"]) & set(handles)    # 사이트맵에서 빠진 상품은 기억에서도 지움
    new = [h for h in handles if h not in known]
    limit = store.get("max_new_per_run", MAX_NEW_PER_RUN)        # 요청 간격이 긴 몰은 한 번에 조금씩
    if len(new) > limit:
        log(f"{store['name']}: 신상품 {len(new)}개 중 {limit}개만 이번에 확인 (나머지는 다음 회차)")
    for handle in new[:limit]:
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
def check_watched(store, contact, st, handles, events, seen=None):
    """찜한 상품의 재고·가격을 확인해, '품절 → 재고 있음'이면 '재입고', 살 수 있는데 값이 내렸으면 '가격인하' 이벤트를 넣습니다.
    seen 리스트를 주면 읽은 상품 정보를 그대로 담아 줍니다 (백엔드가 DB 에 가격 기록을 남길 때 씀 — 공식몰에 다시 묻지 않으려고).
    공식몰 부담을 줄이려고 한 번에 WATCH_PER_RUN 개씩 돌아가며 확인합니다.
    처음 확인하는 상품은 기준선만 저장합니다."""
    if not handles:
        return
    handles = sorted(handles)
    start = st.get("cursor", 0) % len(handles)
    batch = (handles[start:] + handles[:start])[:WATCH_PER_RUN]   # 지난번에 멈춘 곳부터
    variants = st.setdefault("variants", {})
    prices = st.setdefault("prices", {})                          # 옵션 번호 → 지난번 가격(100배 정수)
    for i, handle in enumerate(batch):
        product = read_product(store, handle, contact)
        if product and seen is not None:
            seen.append(product)
        for v in (product or {}).get("variants", []):
            key = str(v["id"])
            now_ok = bool(v.get("available"))
            before = variants.get(key)
            variants[key] = now_ok
            price, old_price = price_minor(v.get("price")), prices.get(key)
            if price:
                prices[key] = price
            if before is False and now_ok:
                events.append(make_event("재입고", store, product, v))
            elif now_ok and price and old_price and price < old_price:
                events.append(make_event("가격인하", store, product, v) | {
                    "old_price": format_price(old_price, store.get("currency", "JPY")), "old_price_minor": old_price})
        st["cursor"] = (start + i + 1) % len(handles)


# ---------------------------------------------------------------- 알림
def format_message(ev):
    names = ", ".join(character_label(c) for c in ev["characters"])
    if ev["kind"] == "공지":
        brands = ", ".join(FRANCHISES[f]["name_ko"] for f in ev.get("franchises", []) if f in FRANCHISES)
        return "\n".join([f"📣 [공지] {brands or ev['store']}" + (f" · {names}" if names else ""),
                          f"🛍 {ev['store']}", ev["title"], f"자세히: {ev['product_url']}"])
    lines = [
        f"🔔 [{ev['kind']}] {names or '기타'}",
        f"🛍 {ev['store']}",
        f"{ev['title']}  {ev['price']}".rstrip() + (f" (전 {ev['old_price']})" if ev.get("old_price") else ""),
    ]
    if ev.get("name_ko"):                          # 백엔드 AI 가 정리한 한국어 이름
        lines.append(f"({ev['name_ko']})")
    lines.append(f"상품 페이지: {ev['product_url']}")
    if ev.get("cart_url"):
        lines.append(f"장바구니 바로 담기: {ev['cart_url']}")
    if ev["limited"]:
        lines.append("※ 1인 구매 수량 제한 상품")
    if not ev.get("available", True):
        lines.append("※ 지금은 품절(또는 판매 전) 상태입니다")
    return "\n".join(lines)


def webhook_of(user):
    """구독자의 디스코드 웹후크. 개인 웹후크가 없으면 .env 의 DISCORD_WEBHOOK(공용 채널)을 씁니다."""
    return (user or {}).get("discord_webhook") or os.environ.get("DISCORD_WEBHOOK", "")


def store_host(store):
    """상점 주소의 도메인. 'https://www.sanrio.com' → 'sanrio.com' (www. 는 뺌)"""
    url = store["shop_url"] if store["url"].startswith("file:") else store["url"]
    return urllib.parse.urlparse(url).netloc.removeprefix("www.")


def watch_list(user, stores):
    """구독자가 찜한 상품을 (상점 이름, handle) 집합으로 돌려줍니다.
    상품 주소로 적으면 주소의 도메인으로 상점을 찾고, handle 만 적으면 첫 번째 상점의 상품으로 봅니다.
    (여러 공식몰을 함께 보므로, 다른 몰에 같은 handle 이 있어도 헷갈리지 않게)"""
    result = set()
    for entry in user.get("watch", []):
        entry = entry.strip()
        if not entry:
            continue
        if "://" in entry:
            host = urllib.parse.urlparse(entry).netloc.removeprefix("www.")
            store = next((s for s in stores if store_host(s) == host), None)   # 설정에 없는 몰이면 무시
        else:
            store = stores[0] if stores else None
        if store:
            result.add((store["name"], to_handle(entry, store.get("product_prefix", "/products/"))))
    return result


def wants_character(wants, key):
    """구독 목록(wants)이 이 캐릭터('브랜드:캐릭터')를 원하는지.
    'sanrio:kuromi' = 쿠로미만, 'usagi' 처럼 브랜드 없이 쓰면 어느 브랜드든 그 캐릭터(예전 설정 호환)"""
    fcode, _, ccode = key.partition(":")
    return key in wants or ccode in wants


def wants_event(user, ev, stores):
    """이 구독자에게 이 알림을 보낼지.
    - 재입고·가격인하: 그 상품을 찜한 사람에게만
    - 신상품: 그 캐릭터를 구독한 사람에게. 'all' = 전부, 'sanrio:*' = 산리오 상품 전부
    - 공지: 그 브랜드의 캐릭터를 하나라도 구독한 사람에게 (예약·추첨 소식은 브랜드 팬 모두에게 중요)"""
    if ev["kind"] in ("재입고", "가격인하"):
        return (ev["store"], ev["handle"]) in watch_list(user, stores)
    wants = set(user.get("characters", []))
    if wants & {"all", "*"}:
        return True
    if ev["kind"] == "공지":
        return any(w.startswith(f + ":") for w in wants for f in ev.get("franchises", []))
    if any(f"{f}:*" in wants for f in ev.get("franchises", [])):
        return True
    return any(wants_character(wants, key) for key in ev["characters"])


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


def in_quiet_hours(user, now):
    """구독자의 조용한 시간인지. quiet_hours: [시작 시, 끝 시] 예) [0, 7] = 밤 0시~아침 7시, [23, 7] = 밤 11시~아침 7시"""
    qh = user.get("quiet_hours")
    if not qh:
        return False
    start, end = qh
    h = now.hour
    return start <= h < end if start <= end else (h >= start or h < end)


def event_key(user, ev):
    """중복 확인용 이름표: 누구에게 · 무슨 알림 · 어느 몰 · 어느 상품(옵션)"""
    return "|".join([user["name"], ev["kind"], ev["store"], ev["handle"], ev.get("variant_id", "")])


def notify(events, subscribers, outbox, stores, memory=None, now=None):
    """이벤트를 받을 사람에게 알리고, 알림에 성공한 횟수를 돌려줍니다.
    - stores: 설정의 상점 목록 (찜한 상품 주소가 어느 상점 것인지 찾을 때 씀)
    - 여러 구독자가 같은 디스코드 채널(웹후크)을 쓰면 같은 메시지는 한 번만 보냅니다.
    - 디스코드 전송에 실패한 메시지는 outbox 에 넣어 두었다가 다음 실행 때 다시 보냅니다.
    - memory(상태 dict)를 주면: 30분 안에 같은 알림은 다시 보내지 않고, 조용한 시간이면 미뤄 둡니다."""
    memory = {} if memory is None else memory
    now = now or datetime.now()
    sent_log = memory.setdefault(SENT_KEY, {})
    held = memory.setdefault(HELD_KEY, [])
    for key, ts in list(sent_log.items()):         # 오래된 기록은 지움
        if now.timestamp() - ts > DEDUP_SECONDS:
            del sent_log[key]
    results = {}                                   # (웹후크, 메시지) → 전송 성공 여부
    sent = 0
    for ev in events:
        text = format_message(ev)
        for user in subscribers:
            if not wants_event(user, ev, stores):
                continue
            key = event_key(user, ev)
            if key in sent_log:
                log(f"→ {user['name']} 님에게 30분 안에 보낸 같은 알림이라 건너뜀")
                continue
            sent_log[key] = now.timestamp()
            if in_quiet_hours(user, now):
                held.append({"to": user["name"], "text": text, "created": now.timestamp()})
                log(f"→ {user['name']} 님은 조용한 시간이라 알림을 미뤄 둠")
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


def release_held(memory, subscribers, now=None):
    """조용한 시간이 끝난 구독자에게 미뤄 둔 알림을 보냅니다. 보내지 못하면 반송함(outbox)으로."""
    now = now or datetime.now()
    held = memory.setdefault(HELD_KEY, [])
    outbox = memory.setdefault(OUTBOX_KEY, [])
    remaining = []
    for item in held:
        if now.timestamp() - item["created"] > HELD_MAX_AGE:
            continue                               # 너무 오래된 알림은 버림
        user = next((u for u in subscribers if u["name"] == item["to"]), None)
        if not user:
            continue
        if in_quiet_hours(user, now):
            remaining.append(item)                 # 아직 조용한 시간
            continue
        hook = webhook_of(user)
        if hook and not try_send(hook, item["text"]):
            outbox.append({"to": item["to"], "text": item["text"], "created": time.time()})
            continue
        log(f"→ {item['to']} 님에게 미뤄 둔 알림\n{item['text']}\n")
    held[:] = remaining


# ---------------------------------------------------------------- 감시 3: 공식 공지 (RSS/Atom)
ATOM = "{http://www.w3.org/2005/Atom}"


def parse_feed(text):
    """RSS 2.0 또는 Atom 피드에서 글 목록 [{id, title, link}] 을 꺼냅니다. (최신 글이 앞)"""
    root = parse_xml(text)
    items = []
    for it in root.iter("item"):                   # RSS
        link = (it.findtext("link") or "").strip()
        items.append({"id": (it.findtext("guid") or link).strip(), "title": (it.findtext("title") or "").strip(),
                      "link": link})
    for it in root.iter(ATOM + "entry"):           # Atom (Shopify 블로그는 /blogs/{이름}.atom)
        link_el = it.find(ATOM + "link")
        link = link_el.get("href", "") if link_el is not None else ""
        items.append({"id": (it.findtext(ATOM + "id") or link).strip(),
                      "title": (it.findtext(ATOM + "title") or "").strip(), "link": link})
    return items


def safe_link(link, feed_url):
    """공지 글의 링크를 믿어도 되는지: http(s) 주소이고, 피드와 같은 사이트일 때만 그대로 씁니다.
    (피드에 'javascript:…' 같은 주소가 섞여 오면 알림·화면의 링크가 스크립트가 될 수 있으므로)"""
    u = urllib.parse.urlparse(link or "")
    if u.scheme not in ("http", "https") or not u.netloc:
        return ""
    feed = urllib.parse.urlparse(feed_url)
    if feed.scheme in ("http", "https") and feed.netloc.removeprefix("www.") != u.netloc.removeprefix("www."):
        return ""
    return link


def check_feeds(feeds, contact, state, events):
    """공식 공지 피드에서 새 글을 찾아 '공지' 이벤트를 events 에 넣습니다. 첫 실행은 기준선만 저장."""
    for feed in feeds:
        st = state.setdefault("feed:" + feed["name"], {})
        try:
            items = parse_feed(read_url({"name": feed["name"], "url": feed["url"]}, "", contact))
        except Exception as e:
            log(f"{feed['name']}: 피드 확인 중 오류 — {e}")
            continue
        ids = [i["id"] for i in items]
        if "seen" not in st:
            st["seen"] = ids[:FEED_SEEN_MAX]
            log(f"{feed['name']}: 첫 실행 — 글 {len(ids)}개 기준선 저장")
            continue
        seen = set(st["seen"])
        for item in items:
            if item["id"] in seen:
                continue
            events.append({
                "kind": "공지", "store": feed["name"], "handle": item["id"], "title": item["title"],
                "price": "", "characters": detect_characters({"title": item["title"]}, feed.get("franchises")),
                "franchises": feed.get("franchises", []), "product_url": safe_link(item["link"], feed["url"]), "cart_url": None,
                "limited": False, "available": True, "detected_at": now_iso(),
            })
        st["seen"] = (ids + [x for x in st["seen"] if x not in ids])[:FEED_SEEN_MAX]


# ---------------------------------------------------------------- 알림 지연 측정
def delay_seconds(ev, sent_at=None):
    """공식몰 공개 시각(published_at) → 알림 보낸 시각까지 몇 초 걸렸는지. 공개 시각을 모르면 None"""
    try:
        published = datetime.fromisoformat(ev["published_at"])
    except (KeyError, TypeError, ValueError):
        return None
    sent_at = sent_at or datetime.now(timezone.utc)
    return round((sent_at - published).total_seconds())


def record_latency(path, events):
    """알림 지연을 CSV 파일에 한 줄씩 남깁니다: 감지 시각, 몰, 종류, 상품, 공개→알림(초)"""
    if not path or not events:
        return
    new_file = not Path(path).exists()
    with open(path, "a", encoding="utf-8") as f:
        if new_file:
            f.write("detected_at,store,kind,handle,published_to_notify_sec\n")
        for ev in events:
            d = delay_seconds(ev)
            f.write(f"{ev.get('detected_at', '')},{ev['store']},{ev['kind']},{ev['handle']},{'' if d is None else d}\n")


# ---------------------------------------------------------------- 실행
def run_once(cfg, state):
    outbox = state.setdefault(OUTBOX_KEY, [])
    flush_outbox(outbox, cfg["subscribers"])
    release_held(state, cfg["subscribers"])
    contact = cfg.get("contact", "").strip()
    stores = [s for s in cfg["stores"] if s.get("enabled", True)]   # "enabled": false 인 몰은 건너뜀
    watched = set()                                # (상점 이름, handle) — 모든 구독자의 찜
    for user in cfg["subscribers"]:
        watched |= watch_list(user, stores)

    total = 0
    for store in stores:                           # 상점마다 따로: 한 곳이 막혀도 다른 곳은 계속
        st = state.setdefault(store["name"], {})
        handles = {h for name, h in watched if name == store["name"]}
        events = []
        try:
            check_new_products(store, contact, st, events)
            check_watched(store, contact, st, handles, events)
        except Exception as e:
            # 429 등으로 멈추면 이 상점은 이번 회차는 여기까지. 그때까지 찾은 이벤트는 아래에서 그대로 알립니다.
            log(f"{store['name']}: 확인 중 오류 — {e} (이번 회차는 여기까지)")
        log(f"{store['name']}: 찜 상품 {len(handles)}개 감시 중, 이벤트 {len(events)}건")
        total += notify(events, cfg["subscribers"], outbox, stores, memory=state)
        record_latency(cfg.get("latency_log") and BASE / cfg["latency_log"], events)

    events = []
    check_feeds(cfg.get("feeds", []), contact, state, events)
    if events:
        total += notify(events, cfg["subscribers"], outbox, stores, memory=state)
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
