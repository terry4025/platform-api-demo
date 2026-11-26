from __future__ import annotations

import math
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import AppError
from ..models import AuditLog, Order, OrderItem, Product, Supplier, User, as_utc, utcnow
from ..schemas import OrderCancelIn, OrderCreateIn, OrderOut, OrderStatusIn, Page, QuoteIn, QuoteOut, SettlementOut, SettlementRow
from ..security import get_current_user, require_staff
from ..services.pricing import build_quote
from ..services.rules import rule_values, value_of

router = APIRouter(tags=["주문·정산"])

SETTLED_STATUSES = ("paid", "shipping", "delivered")


def _order_out(o: Order, window_days: int) -> OrderOut:
    out = OrderOut.model_validate(o)
    out.customer_name = o.customer.name if o.customer else None
    paid = as_utc(o.paid_at)
    out.refundable_until = paid + timedelta(days=window_days) if paid and o.status in SETTLED_STATUSES else None
    return out


@router.post("/orders/quote", response_model=QuoteOut, summary="주문 견적 계산 (룰 즉시 반영 확인용)")
def quote(body: QuoteIn, db: Session = Depends(get_db)):
    """장바구니 상품으로 결제 금액·배송비·할인·공급자별 수수료/정산액을 계산합니다.

    DB에 저장하지 않으며, 응답의 `applied_rules` 에 계산에 사용된 룰 값과 **버전**이 포함됩니다.
    관리자 화면에서 룰을 바꾼 뒤 다시 호출하면 결과가 즉시 달라지는 것을 확인할 수 있습니다.
    """
    return build_quote(db, [i.model_dump() for i in body.items], body.customer_id)


@router.post("/orders", response_model=OrderOut, status_code=201, summary="주문 생성")
def create_order(body: OrderCreateIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """견적과 같은 규칙으로 검증하고, 위반 사항이 있으면 `422 ORDER_NOT_ALLOWED` 와 위반 목록을 반환합니다."""
    result = build_quote(db, [i.model_dump() for i in body.items], user.id)
    if not result["orderable"]:
        raise AppError(422, "ORDER_NOT_ALLOWED", "주문 조건을 충족하지 않습니다", {"violations": result["violations"]})
    order = Order(order_no="TEMP", customer_id=user.id, status="pending")
    for line in result["lines"]:
        p = db.get(Product, line["product_id"])
        assert p is not None
        p.stock -= line["quantity"]
        if p.stock == 0:
            p.status = "soldout"
        order.items.append(
            OrderItem(
                product_id=line["product_id"],
                supplier_id=line["supplier_id"],
                product_name=line["product_name"],
                unit_price=line["unit_price"],
                quantity=line["quantity"],
                line_total=line["line_total"],
                commission_rate=line["commission_rate"],
                commission_amount=line["commission_amount"],
                payout_amount=line["payout_amount"],
            )
        )
    order.subtotal, order.discount, order.shipping_fee = result["subtotal"], result["discount"], result["shipping_fee"]
    order.total, order.commission_total = result["total"], result["commission_total"]
    db.add(order)
    db.flush()
    order.order_no = f"ORD-{utcnow():%Y%m%d}-{order.id:05d}"
    db.add(AuditLog(actor=user.email, action="order.create", target_type="order", target_id=order.order_no, detail={"total": order.total}))
    db.commit()
    db.refresh(order)
    return _order_out(order, int(value_of(rule_values(db), "refund.window_days")))


@router.get("/orders", response_model=Page[OrderOut], summary="주문 목록")
def list_orders(
    status: str | None = Query(default=None, pattern="^(pending|paid|shipping|delivered|cancelled|refunded)$"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """관리자·운영자는 전체, 고객은 본인 주문만 조회합니다."""
    base = select(Order)
    if user.role not in ("admin", "operator"):
        base = base.where(Order.customer_id == user.id)
    if status:
        base = base.where(Order.status == status)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(Order.created_at.desc(), Order.id.desc()).offset((page - 1) * size).limit(size)).all()
    window = int(value_of(rule_values(db), "refund.window_days"))
    return Page(items=[_order_out(o, window) for o in rows], total=total, page=page, size=size, pages=max(1, math.ceil(total / size)))


def _get_order(db: Session, order_id: int, user: User) -> Order:
    o = db.get(Order, order_id)
    if o is None or (user.role not in ("admin", "operator") and o.customer_id != user.id):
        raise AppError(404, "ORDER_NOT_FOUND", "주문을 찾을 수 없습니다")
    return o


@router.get("/orders/{order_id}", response_model=OrderOut, summary="주문 상세")
def get_order(order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _order_out(_get_order(db, order_id, user), int(value_of(rule_values(db), "refund.window_days")))


@router.post("/orders/{order_id}/pay", response_model=OrderOut, summary="결제 완료 처리 (PG 콜백 대체)")
def pay_order(order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    o = _get_order(db, order_id, user)
    if o.status != "pending":
        raise AppError(409, "INVALID_STATUS_TRANSITION", f"결제 대기 주문만 결제할 수 있습니다 (현재: {o.status})")
    o.status, o.paid_at = "paid", utcnow()
    db.add(AuditLog(actor=user.email, action="order.pay", target_type="order", target_id=o.order_no, detail={"total": o.total}))
    db.commit()
    return _order_out(o, int(value_of(rule_values(db), "refund.window_days")))


TRANSITIONS = {"paid": {"shipping"}, "shipping": {"delivered"}}


@router.post("/orders/{order_id}/status", response_model=OrderOut, summary="배송 상태 변경 (운영자)")
def set_order_status(order_id: int, body: OrderStatusIn, db: Session = Depends(get_db), user: User = Depends(require_staff)):
    o = _get_order(db, order_id, user)
    if body.status not in TRANSITIONS.get(o.status, set()):
        raise AppError(409, "INVALID_STATUS_TRANSITION", f"{o.status} → {body.status} 로 변경할 수 없습니다")
    old = o.status
    o.status = body.status
    db.add(AuditLog(actor=user.email, action="order.status", target_type="order", target_id=o.order_no, detail={"from": old, "to": body.status}))
    db.commit()
    return _order_out(o, int(value_of(rule_values(db), "refund.window_days")))


@router.post("/orders/{order_id}/cancel", response_model=OrderOut, summary="주문 취소·환불")
def cancel_order(order_id: int, body: OrderCancelIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """결제 전 주문은 즉시 취소, 결제 후 주문은 `refund.window_days` 룰 기간 안에서만 환불됩니다. 재고는 복원됩니다."""
    o = _get_order(db, order_id, user)
    window = int(value_of(rule_values(db), "refund.window_days"))
    if o.status in ("cancelled", "refunded"):
        raise AppError(409, "ALREADY_CANCELLED", "이미 취소·환불된 주문입니다")
    if o.status != "pending":
        paid = as_utc(o.paid_at) or utcnow()
        deadline = paid + timedelta(days=window)
        if utcnow() > deadline:
            raise AppError(
                409,
                "REFUND_WINDOW_EXPIRED",
                f"환불 가능 기간({window}일)이 지났습니다",
                {"paid_at": paid.isoformat(), "refundable_until": deadline.isoformat(), "rule": "refund.window_days", "window_days": window},
            )
    new_status = "cancelled" if o.status == "pending" else "refunded"
    for it in o.items:
        p = db.get(Product, it.product_id)
        if p is not None:
            p.stock += it.quantity
            if p.status == "soldout" and p.stock > 0:
                p.status = "active"
    o.status, o.cancelled_at, o.cancel_reason = new_status, utcnow(), body.reason
    db.add(AuditLog(actor=user.email, action=f"order.{new_status}", target_type="order", target_id=o.order_no, detail={"reason": body.reason, "window_days": window}))
    db.commit()
    return _order_out(o, window)


@router.get("/settlements", response_model=SettlementOut, summary="공급자별 정산 집계 (운영자)")
def settlements(
    date_from: datetime | None = Query(default=None, description="결제일 시작 (ISO 8601)"),
    date_to: datetime | None = Query(default=None, description="결제일 끝 (ISO 8601)"),
    db: Session = Depends(get_db),
    _: User = Depends(require_staff),
):
    """결제 완료·배송 중·배송 완료 주문만 집계합니다. 주문 시점에 저장된 수수료율 스냅샷을 사용하므로, 이후 룰을 바꿔도 과거 정산은 변하지 않습니다."""
    q = (
        select(
            OrderItem.supplier_id,
            Supplier.name,
            func.count(func.distinct(OrderItem.order_id)),
            func.coalesce(func.sum(OrderItem.line_total), 0),
            func.coalesce(func.sum(OrderItem.commission_amount), 0),
            func.coalesce(func.sum(OrderItem.payout_amount), 0),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .join(Supplier, Supplier.id == OrderItem.supplier_id)
        .where(Order.status.in_(SETTLED_STATUSES))
        .group_by(OrderItem.supplier_id, Supplier.name)
        .order_by(OrderItem.supplier_id)
    )
    if date_from:
        q = q.where(Order.paid_at >= date_from)
    if date_to:
        q = q.where(Order.paid_at <= date_to)
    rows = [SettlementRow(supplier_id=r[0], supplier_name=r[1], order_count=r[2], gross_sales=int(r[3]), commission=int(r[4]), payout=int(r[5])) for r in db.execute(q)]
    totals = SettlementRow(
        supplier_id=0,
        supplier_name="합계",
        order_count=sum(r.order_count for r in rows),
        gross_sales=sum(r.gross_sales for r in rows),
        commission=sum(r.commission for r in rows),
        payout=sum(r.payout for r in rows),
    )
    return SettlementOut(date_from=date_from, date_to=date_to, rows=rows, totals=totals)
