"""API 주소 — 구매대행 (3단계): 견적, 영문 주소, 신청, 결제, 취소·환불"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import address, crud, payments, pricing
from .auth import current_user
from .database import get_db
from .models import Order, Payment, User, Warehouse
from .order_flow import TransitionError
from .schemas import AddressIn, OrderIn, OrderOut, PaymentConfirmIn, QuoteIn
from .settings import settings

router = APIRouter(prefix="/api", tags=["구매대행"])


@router.post("/quote", summary="예상 비용 계산 (로그인 없이)")
def quote(body: QuoteIn):
    try:
        return pricing.quote([i.model_dump() for i in body.items], body.currency, body.weight_kg, body.mode,
                             category=body.category)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/fx", summary="지금 쓰는 환율 (1 외화 = 원)")
def fx():
    return pricing.fx_rates()


@router.post("/address/english", summary="한국 주소·이름 → 영문 (행안부 API 또는 간이 변환)")
def english_address(body: AddressIn):
    return address.to_english(body.name, body.address, body.detail, body.postal_code)


@router.get("/warehouses", summary="해외 창고 파트너 (배송대행 때 공식몰 배송지로 씀)")
def warehouses(db: Session = Depends(get_db)):
    rows = db.scalars(select(Warehouse).where(Warehouse.active.is_(True))).all()
    return [{"code": w.code, "name": w.name, "country": w.country, "address": w.address, "note": w.note} for w in rows]


@router.post("/orders", response_model=OrderOut, status_code=201, summary="구매대행·배송대행 신청")
def create_order(body: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return crud.order_out(crud.create_order(db, user, body))


@router.get("/me/orders", response_model=list[OrderOut], summary="내 신청 목록")
def my_orders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc())).all()
    return [crud.order_out(o) for o in rows]


def _my_order(db, order_id, user):
    try:
        return crud.get_order(db, order_id, user)
    except crud.NotFound as e:
        raise HTTPException(404, str(e))


@router.get("/orders/{order_id}", response_model=OrderOut, summary="신청 하나 (진행 단계)")
def get_order(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return crud.order_out(_my_order(db, order_id, user))


@router.post("/orders/{order_id}/cancel", response_model=OrderOut, summary="결제 전 취소")
def cancel(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = _my_order(db, order_id, user)
    try:
        return crud.order_out(crud.change_status(db, order, "cancelled", "customer", "고객 취소"))
    except TransitionError as e:
        raise HTTPException(409, str(e) + " — 결제 후에는 환불 요청을 해 주세요")


@router.post("/orders/{order_id}/refund-request", response_model=OrderOut, summary="결제 후 환불 요청")
def refund_request(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = _my_order(db, order_id, user)
    try:
        return crud.order_out(crud.change_status(db, order, "refund_pending", "customer", "고객 환불 요청"))
    except TransitionError as e:
        raise HTTPException(409, str(e))


# ──────────────── 결제
@router.post("/orders/{order_id}/payments", summary="결제 준비 (결제창에 줄 정보)")
def prepare_payment(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = _my_order(db, order_id, user)
    if order.status != "requested":
        raise HTTPException(409, "결제할 수 있는 상태가 아니에요")
    return payments.prepare(order)


@router.post("/orders/{order_id}/payments/confirm", response_model=OrderOut, summary="결제 승인")
def confirm_payment(order_id: int, body: PaymentConfirmIn, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    order = _my_order(db, order_id, user)
    if order.status != "requested":
        raise HTTPException(409, "이미 결제했거나 취소된 주문이에요")
    try:
        result = payments.confirm(order, body.payment_key, body.amount)
    except payments.PaymentError as e:
        db.add(Payment(order_id=order.id, provider=settings.pg_provider, payment_key=None, amount_krw=body.amount,
                       status="failed"))
        db.commit()
        raise HTTPException(400, str(e))
    db.add(Payment(order_id=order.id, provider=settings.pg_provider, payment_key=result["paymentKey"],
                   amount_krw=body.amount, status="paid", approved_at=datetime.now(timezone.utc)))
    return crud.order_out(crud.change_status(db, order, "paid", "system", "결제 완료"))

