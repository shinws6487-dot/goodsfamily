"""구매대행·배송대행 예상 비용 계산 (서버 쪽). 표는 data/pricing.json, 환율은 실시간 API 또는 표의 값.

계산 순서 (원 단위)
  1) 상품 대금 = 가격 × 수량 × 환율
  2) 현지 배송비 = 일정 금액 이상이면 무료
  3) 구매대행 수수료 = 상품 대금의 8% (최소 3,000원)   ← 배송대행은 수수료 대신 기본료
  4) 국제 배송비 = 출발 나라·무게 표
  5) 관부가세 = 상품가(+현지 배송비)가 면세 한도(미국발 $200, 그 밖 $150)를 넘을 때만
       관세 = (상품 + 현지 배송 + 국제 배송) × 8%,  부가세 = (위 금액 + 관세) × 10%
"""
import json
import time
import urllib.request
from pathlib import Path

from .settings import settings

TABLE = json.loads((Path(__file__).parent / "data" / "pricing.json").read_text(encoding="utf-8"))
FX_URL = "https://open.er-api.com/v6/latest/KRW"
_fx_cache = {"at": 0.0, "rates": None}


def fx_rates():
    """1 단위 외화 = 몇 원인지. 실시간(LIVE_EXCHANGE=1)이면 1시간마다 새로 받고, 실패하면 표의 값."""
    if settings.live_exchange:
        if _fx_cache["rates"] and time.time() - _fx_cache["at"] < 3600:
            return _fx_cache["rates"]
        try:
            with urllib.request.urlopen(FX_URL, timeout=5) as r:
                per_krw = json.loads(r.read().decode())["rates"]          # 1원 = 0.107엔 처럼 옴 → 뒤집기
            rates = {cur: round(1 / per_krw[cur], 4) for cur in TABLE["fx_krw"]}
            _fx_cache.update(at=time.time(), rates=rates)
            return rates
        except Exception:
            pass
    return dict(TABLE["fx_krw"])


def intl_shipping(country, weight_kg):
    """무게 구간표에서 국제 배송비를 찾고, 표의 최대 무게를 넘으면 1kg 마다 추가 요금"""
    steps = TABLE["intl_shipping_krw"][country]
    for limit, price in steps:
        if weight_kg <= limit:
            return price
    max_kg, max_price = steps[-1]
    extra_kg = -(-(weight_kg - max_kg) // 1)                                 # 올림
    return int(max_price + extra_kg * TABLE["extra_per_kg_krw"][country])


def duty_rate(category=None):
    """품목별 관세율 (가정값, data/pricing.json). 의류 13%, 그 밖 8%"""
    table = TABLE["duty_rate_by_category"]
    return table.get(category or "default", table["default"])


def quote(items, currency, weight_kg=1.0, mode="buy", rates=None, category=None):
    """items: [{"price": 19.8(현지 통화), "quantity": 2}, ...]  →  비용 내역 dict (원 단위 정수)
    category: AI·규칙이 판별한 품목 (관세율이 달라짐)"""
    if currency not in TABLE["fx_krw"]:
        raise ValueError(f"지원하지 않는 통화: {currency}")
    if mode not in ("buy", "ship"):
        raise ValueError("mode 는 buy(구매대행) 또는 ship(배송대행)")
    rates = rates or fx_rates()
    rate = rates[currency]
    country = TABLE["currency_country"][currency]
    local = TABLE["local_shipping"][currency]

    goods_local = sum(float(i["price"]) * int(i.get("quantity", 1)) for i in items)
    local_ship_local = 0 if goods_local >= local["free_over"] else local["fee"]
    goods = goods_local * rate
    local_ship = local_ship_local * rate
    fee = max(TABLE["fee_min_krw"], goods * TABLE["fee_rate"]) if mode == "buy" else TABLE["forward_base_krw"]
    intl = intl_shipping(country, weight_kg)

    limit_usd = TABLE["duty_free_usd"].get(country, TABLE["duty_free_usd"]["default"])
    goods_usd = (goods + local_ship) / rates["USD"]
    over = goods_usd > limit_usd
    taxable = goods + local_ship + intl
    rate_duty = duty_rate(category)
    duty = taxable * rate_duty if over else 0
    vat = (taxable + duty) * TABLE["vat_rate"] if over else 0

    lines = {"goods_krw": goods, "local_shipping_krw": local_ship, "fee_krw": fee, "intl_shipping_krw": intl,
             "duty_krw": duty, "vat_krw": vat}
    lines = {k: int(round(v)) for k, v in lines.items()}
    # 배송대행은 상품·현지 배송비를 고객이 공식몰에 직접 결제 → 우리에게 내는 돈에서 뺌
    pay_keys = ["fee_krw", "intl_shipping_krw", "duty_krw", "vat_krw"]
    if mode == "buy":
        pay_keys = ["goods_krw", "local_shipping_krw"] + pay_keys
    return {**lines, "total_krw": sum(lines[k] for k in pay_keys), "fx_rate": rate, "currency": currency,
            "country": country, "mode": mode, "goods_usd": round(goods_usd, 2), "duty_free_limit_usd": limit_usd,
            "over_duty_free": over, "duty_rate": rate_duty, "category": category}
