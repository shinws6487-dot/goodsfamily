"""API 주소 — 관리자 (3단계): 신청 목록, 상태 변경, 검수 사진, 환불 처리"""
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import crud, payments
from .auth import admin_user
from .database import get_db
from .models import Order, User
from .order_flow import STATUS_LABELS, TransitionError
from .schemas import OrderOut, StatusChangeIn
from .settings import settings

router = APIRouter(prefix="/api/admin", tags=["관리자"])

PHOTO_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
MAX_PHOTO = 5 * 1024 * 1024        # 5MB


@router.get("/orders", response_model=list[OrderOut], summary="신청 목록 (상태로 거르기)")
def list_orders(status: str | None = None, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    q = select(Order).order_by(Order.id.desc())
    if status:
        q = q.where(Order.status == status)
    return [crud.order_out(o) for o in db.scalars(q).all()]


@router.get("/orders/{order_id}", response_model=OrderOut, summary="신청 하나 (배송용 원문 정보 포함)")
def get_order(order_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    try:
        return crud.order_out(crud.get_order(db, order_id), reveal=True)
    except crud.NotFound as e:
        raise HTTPException(404, str(e))


@router.get("/statuses", summary="상태 이름표")
def statuses(admin: User = Depends(admin_user)):
    return STATUS_LABELS


@router.post("/orders/{order_id}/status", response_model=OrderOut, summary="상태 바꾸기")
def change_status(order_id: int, body: StatusChangeIn, admin: User = Depends(admin_user),
                  db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "주문을 찾을 수 없어요")
    if body.to_status == "refunded":                       # 환불 완료는 PG 환불이 성공해야만
        paid = next((p for p in order.payments if p.status == "paid"), None)
        if paid:
            try:
                payments.refund(paid, body.memo or "구매대행 취소")
            except payments.PaymentError as e:
                raise HTTPException(502, f"PG 환불 실패: {e}")
            paid.status, paid.refunded_at = "refunded", datetime.now(timezone.utc)
    try:
        order = crud.change_status(db, order, body.to_status, f"admin:{admin.nickname}", body.memo,
                                   body.tracking_no, body.warehouse_code)
    except TransitionError as e:
        db.rollback()
        raise HTTPException(409, str(e))
    except crud.Invalid as e:
        db.rollback()
        raise HTTPException(400, str(e))
    return crud.order_out(order, reveal=True)


@router.post("/orders/{order_id}/photos", response_model=OrderOut, summary="검수 사진 올리기 (jpg/png/webp, 5MB)")
async def upload_photo(order_id: int, file: UploadFile = File(...), admin: User = Depends(admin_user),
                       db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "주문을 찾을 수 없어요")
    ext = PHOTO_TYPES.get(file.content_type or "")
    if not ext:
        raise HTTPException(400, "jpg·png·webp 사진만 올릴 수 있어요")
    data = await file.read(MAX_PHOTO + 1)
    if len(data) > MAX_PHOTO:
        raise HTTPException(413, "사진은 5MB 까지예요")
    name = crud.random_filename(ext)                     # 사용자가 준 파일 이름은 쓰지 않음 (경로 조작 방지)
    folder = Path(settings.upload_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    crud.add_photo(db, order, name)
    db.refresh(order)
    return crud.order_out(order, reveal=True)
