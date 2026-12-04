"""결제(PG) 연동.

- mock: 가상 결제. 실제 돈이 오가지 않음. 개발·시연용 (기본값)
- toss: 토스페이먼츠. 화면에서 결제창을 띄우고(클라이언트 키), 돌아온 paymentKey 를 서버가 '승인' 요청(시크릿 키)
        → 서버가 금액을 다시 확인하므로, 사용자가 화면에서 금액을 바꿔도 소용없음
"""
import base64
import json
import secrets
import urllib.error
import urllib.request

from .settings import settings

TOSS_API = "https://api.tosspayments.com/v1/payments"


class PaymentError(Exception):
    pass


def prepare(order):
    """결제창을 열 때 화면에 줄 정보. orderId 는 우리 주문 번호, amount 는 서버가 계산한 금액"""
    info = {"provider": settings.pg_provider, "order_code": order.code, "amount": order.total_krw,
            "order_name": order.items[0].title + (f" 외 {len(order.items) - 1}건" if len(order.items) > 1 else "")}
    if settings.pg_provider == "mock":
        info["mock_payment_key"] = "mock_" + secrets.token_hex(8)     # 가상 결제창이 돌려줄 값
    else:
        info["client_key"] = settings.toss_client_key
    return info


def _toss(path, body):
    auth = base64.b64encode(f"{settings.toss_secret_key}:".encode()).decode()
    req = urllib.request.Request(f"{TOSS_API}{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise PaymentError(json.loads(e.read().decode() or "{}").get("message", f"PG 오류 {e.code}"))


def confirm(order, payment_key, amount):
    """결제 승인. 금액이 주문 금액과 다르면 거절 (화면 조작 방지)"""
    if amount != order.total_krw:
        raise PaymentError("결제 금액이 주문 금액과 달라요")
    if settings.pg_provider == "mock":
        if not payment_key.startswith("mock_"):
            raise PaymentError("가상 결제 번호가 아니에요")
        return {"paymentKey": payment_key, "status": "DONE"}
    return _toss("/confirm", {"paymentKey": payment_key, "orderId": order.code, "amount": amount})


def refund(payment, reason):
    if payment.provider == "mock":
        return {"status": "CANCELED"}
    return _toss(f"/{payment.payment_key}/cancel", {"cancelReason": reason})
