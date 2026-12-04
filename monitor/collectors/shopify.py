"""Shopify 공식몰 수집기 (치이카와 마켓, 산리오 미국, 라인프렌즈 …)

- 신상품: /sitemap.xml 목차 → 마지막 상품 사이트맵(sitemap_products_N.xml)만 읽음
- 상품 하나: /products/{handle}.js  (variant 별 available·price(100배 정수)·published_at)
- 장바구니 바로 담기: /cart/{variant_id}:1
(/products.json 전체 목록은 공식몰이 429 로 막고 있어 쓰지 않음 — 2026-12-03 확인)
"""
import json
import re
import urllib.parse

from .common import SITEMAP_NS, parse_xml, product_handles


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


def list_handles(store, read, st):
    """마지막 상품 사이트맵의 handle 목록과 그 파일 번호를 돌려줍니다.
    상품 ID 순서로 나뉘어 있으므로 새 상품은 마지막 파일에 들어갑니다.
    마지막 파일 번호가 바뀌었다면(1,000개가 차서 새 파일이 생김) 바로 앞 파일도 한 번 더 읽습니다."""
    sitemaps = product_sitemaps(read("/sitemap.xml"))
    if not sitemaps:
        return None, None
    last_n = sitemaps[-1][0]
    changed = st.get("sitemap_n") not in (None, last_n)
    handles = []
    for _, path in (sitemaps[-2:] if changed else sitemaps[-1:]):
        handles += product_handles(read(path))
    return handles, last_n


def fetch_product(store, handle, read):
    return json.loads(read(f"/products/{handle}.js"))


def cart_url(base, variant):
    return f"{base}/cart/{variant['id']}:1"
