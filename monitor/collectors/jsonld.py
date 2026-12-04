"""JSON-LD 수집기 — Shopify 가 아닌 공식몰용 (산리오 일본, 포켓몬센터, 팝마트, 젤리캣 …)

대부분의 쇼핑몰은 검색엔진(구글)에 상품 정보를 알려 주려고 상품 페이지 HTML 안에
<script type="application/ld+json"> 으로 schema.org 'Product' 정보를 넣어 둡니다.
(구글 검색 결과에 가격·재고가 보이는 이유) 이 수집기는 그것을 읽습니다.

  상품 이름  → "name"
  가격       → "offers" 의 "price" (문자열, 예: "27.99")
  재고       → "offers" 의 "availability" (예: https://schema.org/InStock)

config 의 상점 예)
  {"type": "jsonld", "sitemap": "/sitemap.xml", "product_prefix": "/us/products/", "sitemap_match": "product"}
  - sitemap: 사이트맵 위치 (목차이면 주소에 sitemap_match 가 들어간 사이트맵만 읽음)
  - product_prefix: 상품 주소의 앞부분. handle = 그 뒷부분 첫 조각
  - sitemap_match: 목차 안의 사이트맵 주소(경로+물음표 뒤)에 이 글자가 있으면 읽음. 예) 젤리캣 'type=products'
  - request_gap: robots.txt 의 Crawl-delay 처럼 몰이 원하는 요청 간격(초). 예) 젤리캣 10
장바구니 바로 담기 주소는 사이트마다 달라서 만들지 않습니다(상품 페이지 링크만).
"""
import html
import json
import re
import urllib.parse

from .common import SITEMAP_NS, parse_xml, product_handles

# 살 수 있는 상태로 보는 재고 값 (schema.org ItemAvailability)
AVAILABLE = {"InStock", "LimitedAvailability", "OnlineOnly", "PreOrder", "PreSale", "InStoreOnly"}

JSONLD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)


def list_handles(store, read, st):
    prefix = store.get("product_prefix", "/products/")
    root = parse_xml(read(store.get("sitemap", "/sitemap.xml")))
    if not root.tag.endswith("sitemapindex"):          # 사이트맵 한 장에 상품이 다 있음
        return product_handles(root, prefix), None
    handles = []                                        # 목차: 상품 사이트맵만 골라서 읽음
    match = store.get("sitemap_match", "product")
    for loc in root.iterfind("sm:sitemap/sm:loc", SITEMAP_NS):
        url = urllib.parse.urlparse(html.unescape(loc.text.strip()))   # &amp; → &
        path = url.path + (f"?{url.query}" if url.query else "")      # 젤리캣: /xmlsitemap.php?type=products&page=1
        if match in path:
            handles += product_handles(read(path), prefix)
    return handles, None


def extract_jsonld(html):
    """HTML 안의 JSON-LD 덩어리들을 dict 목록으로 꺼냅니다. (@graph·리스트는 펼침, 깨진 JSON 은 건너뜀)"""
    found = []
    for raw in JSONLD_RE.findall(html):
        try:
            data = json.loads(raw.strip())
        except json.JSONDecodeError:
            continue
        stack = data if isinstance(data, list) else [data]
        for item in stack:
            if isinstance(item, dict) and "@graph" in item:
                found += [g for g in item["@graph"] if isinstance(g, dict)]
            elif isinstance(item, dict):
                found.append(item)
    return found


def _types(item):
    t = item.get("@type", [])
    return set(t if isinstance(t, list) else [t])


def is_available(value):
    """'https://schema.org/InStock' → True, 'OutOfStock'·'SoldOut' → False"""
    return str(value or "").rstrip("/").rsplit("/", 1)[-1] in AVAILABLE


def _offers(item):
    offers = item.get("offers") or []
    if isinstance(offers, dict):
        offers = offers.get("offers", [offers]) if "AggregateOffer" in _types(offers) else [offers]
    return [o for o in offers if isinstance(o, dict)]


def to_product(item, handle):
    """schema.org Product(또는 옵션이 여럿인 ProductGroup)를 Shopify .js 와 같은 모양의 dict 로 바꿉니다."""
    variants = []
    members = item.get("hasVariant") or [item]          # ProductGroup 이면 옵션(variant)마다 Product 가 하나씩
    for n, member in enumerate(members):
        for m, offer in enumerate(_offers(member)):
            vid = offer.get("sku") or member.get("sku") or f"{handle}-{n}-{m}"
            title = member.get("name") if member is not item else offer.get("name")
            variants.append({"id": str(vid), "title": title, "price": str(offer.get("price", "")),
                             "available": is_available(offer.get("availability"))})
    brand = item.get("brand")
    tags = [brand.get("name", "") if isinstance(brand, dict) else str(brand or ""), str(item.get("category") or "")]
    return {"handle": handle, "title": item.get("name", handle), "tags": [t for t in tags if t],
            "variants": variants, "published_at": item.get("releaseDate")}


def fetch_product(store, handle, read):
    html = read(store.get("product_prefix", "/products/") + handle)
    for item in extract_jsonld(html):
        if _types(item) & {"Product", "ProductGroup"}:
            return to_product(item, handle)
    return None                                         # 상품 정보가 없는 페이지


def cart_url(base, variant):
    return None
