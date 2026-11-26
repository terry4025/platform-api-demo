"""주문 금액 계산 (견적·주문 생성 공통).

모든 기준값은 실행 시점에 rules 테이블에서 읽으므로,
관리자가 값을 바꾸면 다음 API 호출부터 즉시 반영됩니다.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Order, Product, Supplier
from .rules import rule_values, value_of

ACTIVE_ORDER_STATUSES = ("pending", "paid", "shipping", "delivered")


def is_first_order(db: Session, customer_id: int | None) -> bool:
    if customer_id is None:
        return True
    count = db.scalar(select(func.count(Order.id)).where(Order.customer_id == customer_id, Order.status.in_(ACTIVE_ORDER_STATUSES)))
    return not count


def build_quote(db: Session, items: list[dict[str, int]], customer_id: int | None) -> dict[str, Any]:
    rules = rule_values(db)
    default_rate = float(value_of(rules, "commission.default_rate"))
    min_amount = int(value_of(rules, "order.min_amount"))
    max_qty = int(value_of(rules, "order.max_qty_per_item"))
    base_fee = int(value_of(rules, "shipping.base_fee"))
    free_threshold = int(value_of(rules, "shipping.free_threshold"))
    first_rate = float(value_of(rules, "promo.first_order_discount_rate"))

    violations: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []
    merged: dict[int, int] = {}
    for it in items:
        merged[it["product_id"]] = merged.get(it["product_id"], 0) + int(it["quantity"])

    products = {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(list(merged) or [0])))}
    suppliers = {s.id: s for s in db.scalars(select(Supplier).where(Supplier.id.in_({p.supplier_id for p in products.values()} or {0})))}

    for product_id, qty in merged.items():
        p = products.get(product_id)
        if p is None:
            violations.append({"code": "PRODUCT_NOT_FOUND", "message": f"상품 #{product_id} 을(를) 찾을 수 없습니다", "product_id": product_id})
            continue
        s = suppliers.get(p.supplier_id)
        if p.status != "active":
            violations.append({"code": "PRODUCT_NOT_ON_SALE", "message": f"'{p.name}' 은(는) 판매 중이 아닙니다 ({p.status})", "product_id": p.id})
        if s is None or s.status != "approved":
            violations.append({"code": "SUPPLIER_NOT_APPROVED", "message": f"'{p.name}' 공급자가 판매 승인 상태가 아닙니다", "product_id": p.id})
        if qty > max_qty:
            violations.append({"code": "QUANTITY_LIMIT_EXCEEDED", "message": f"'{p.name}' 은(는) 최대 {max_qty}개까지 주문할 수 있습니다 (요청 {qty}개)", "product_id": p.id, "rule": "order.max_qty_per_item"})
        if qty > p.stock:
            violations.append({"code": "OUT_OF_STOCK", "message": f"'{p.name}' 재고가 부족합니다 (재고 {p.stock}개, 요청 {qty}개)", "product_id": p.id})
        rate = float(s.commission_rate_override) if s is not None and s.commission_rate_override is not None else default_rate
        line_total = p.price * qty
        commission = round(line_total * rate / 100)
        lines.append(
            {
                "product_id": p.id,
                "product_name": p.name,
                "supplier_id": p.supplier_id,
                "supplier_name": s.name if s else None,
                "unit_price": p.price,
                "quantity": qty,
                "line_total": line_total,
                "commission_rate": rate,
                "commission_rate_source": "supplier_override" if s is not None and s.commission_rate_override is not None else "commission.default_rate",
                "commission_amount": commission,
                "payout_amount": line_total - commission,
            }
        )

    subtotal = sum(line["line_total"] for line in lines)
    first = is_first_order(db, customer_id)
    discount = round(subtotal * first_rate / 100) if first and first_rate > 0 else 0
    shipping_fee = 0 if subtotal >= free_threshold else base_fee
    if lines and subtotal < min_amount:
        violations.append({"code": "ORDER_BELOW_MINIMUM", "message": f"최소 주문 금액은 {min_amount:,}원입니다 (현재 {subtotal:,}원)", "rule": "order.min_amount"})
    if not merged:
        violations.append({"code": "EMPTY_ORDER", "message": "주문할 상품이 없습니다"})

    applied = [
        _applied(rules, "commission.default_rate"),
        _applied(rules, "order.min_amount"),
        _applied(rules, "order.max_qty_per_item"),
        _applied(rules, "shipping.base_fee"),
        _applied(rules, "shipping.free_threshold"),
        _applied(rules, "promo.first_order_discount_rate"),
    ]
    return {
        "lines": lines,
        "subtotal": subtotal,
        "discount": discount,
        "discount_reason": f"첫 주문 할인 {first_rate:g}%" if discount else None,
        "shipping_fee": shipping_fee,
        "shipping_reason": f"{free_threshold:,}원 이상 무료배송" if shipping_fee == 0 else f"{free_threshold:,}원 미만 기본 배송비",
        "total": subtotal - discount + shipping_fee,
        "commission_total": sum(line["commission_amount"] for line in lines),
        "payout_total": sum(line["payout_amount"] for line in lines),
        "is_first_order": first,
        "orderable": not violations,
        "violations": violations,
        "applied_rules": [a for a in applied if a is not None],
    }


def _applied(rules: dict, key: str) -> dict[str, Any] | None:
    r = rules.get(key)
    if r is None:
        return None
    return {"key": r.key, "label": r.label, "value": r.value, "unit": r.unit, "version": r.version}
