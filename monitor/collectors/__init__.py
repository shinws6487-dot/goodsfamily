"""상점별 수집기(collector) 모음.

공식몰마다 상품 정보를 꺼내는 방법이 다릅니다. 그래서 '어떻게 꺼내는지'는 수집기에 맡기고,
monitor.py 는 '무엇을 할지'(신상품 찾기, 재입고 비교, 알림)만 합니다. — 비유: 나라마다 다른 콘센트에 끼우는 '어댑터'

수집기 모듈은 모두 같은 이름의 함수를 가집니다.
  list_handles(store, read, st)   → (상품 handle 목록, 표시값)   사이트맵에서 지금 있는 상품들
  fetch_product(store, handle, read) → 상품 dict 또는 None        상품 하나 (Shopify .js 와 같은 모양으로 맞춤)
  cart_url(base, variant)         → '장바구니 바로 담기' 주소 또는 None
read(path) 는 monitor.py 가 넘겨주는 '읽기 함수'입니다. (요청 간격·User-Agent·테스트용 로컬 폴더를 monitor.py 가 처리)

config 의 상점에 "type" 으로 고릅니다. 없으면 "shopify".
"""
from . import jsonld, shopify

COLLECTORS = {
    "shopify": shopify,   # Shopify 공식몰: 사이트맵 + /products/{handle}.js
    "jsonld": jsonld,     # 그 밖의 공식몰: 사이트맵 + 상품 페이지 속 JSON-LD(검색엔진용 상품 정보)
}


def get_collector(store):
    kind = store.get("type", "shopify")
    if kind not in COLLECTORS:
        raise ValueError(f"{store.get('name')}: 모르는 수집기 종류 '{kind}' (가능: {', '.join(COLLECTORS)})")
    return COLLECTORS[kind]
