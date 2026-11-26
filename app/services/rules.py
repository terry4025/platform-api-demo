"""룰(운영 기준값) 엔진.

- 기준값은 rules 테이블에 저장되고, 모든 계산 로직은 실행 시점에 DB 값을 읽습니다.
- 값 변경 시 타입·범위를 검증하고, 버전을 올리며, 이력(rule_history)과 감사 로그를 남깁니다.
- 이력의 이전 값으로 되돌리기(rollback)를 지원합니다.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import AppError
from ..models import AuditLog, Rule, RuleHistory, utcnow

RULE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "key": "commission.default_rate",
        "category": "수수료",
        "label": "기본 판매 수수료율",
        "description": "공급자별 개별 수수료가 없을 때 주문 금액에 적용되는 플랫폼 수수료입니다. 정산 금액(공급자 지급액)에 바로 반영됩니다.",
        "value_type": "percent",
        "value": 10,
        "unit": "%",
        "min_value": 0,
        "max_value": 50,
    },
    {
        "key": "order.min_amount",
        "category": "주문",
        "label": "최소 주문 금액",
        "description": "상품 합계가 이 금액보다 작으면 주문을 받을 수 없습니다.",
        "value_type": "int",
        "value": 10000,
        "unit": "원",
        "min_value": 0,
        "max_value": 1000000,
    },
    {
        "key": "order.max_qty_per_item",
        "category": "주문",
        "label": "상품당 최대 주문 수량",
        "description": "한 주문에서 동일 상품을 이 수량보다 많이 담을 수 없습니다. (재판매·사재기 방지)",
        "value_type": "int",
        "value": 10,
        "unit": "개",
        "min_value": 1,
        "max_value": 999,
    },
    {
        "key": "shipping.base_fee",
        "category": "배송",
        "label": "기본 배송비",
        "description": "무료배송 기준 금액 미만 주문에 부과되는 배송비입니다.",
        "value_type": "int",
        "value": 3000,
        "unit": "원",
        "min_value": 0,
        "max_value": 50000,
    },
    {
        "key": "shipping.free_threshold",
        "category": "배송",
        "label": "무료배송 기준 금액",
        "description": "상품 합계가 이 금액 이상이면 배송비가 0원이 됩니다.",
        "value_type": "int",
        "value": 50000,
        "unit": "원",
        "min_value": 0,
        "max_value": 10000000,
    },
    {
        "key": "refund.window_days",
        "category": "취소·환불",
        "label": "청약철회(환불) 가능 기간",
        "description": "결제일로부터 이 기간 안에만 결제 완료 주문을 취소·환불할 수 있습니다. 전자상거래법상 최소 7일 이상이어야 하므로 7 미만으로는 저장되지 않습니다.",
        "value_type": "int",
        "value": 7,
        "unit": "일",
        "min_value": 7,
        "max_value": 90,
    },
    {
        "key": "promo.first_order_discount_rate",
        "category": "프로모션",
        "label": "첫 주문 할인율",
        "description": "이전 주문 이력이 없는 고객의 상품 합계에 적용되는 할인율입니다. 0으로 두면 할인하지 않습니다.",
        "value_type": "percent",
        "value": 5,
        "unit": "%",
        "min_value": 0,
        "max_value": 50,
    },
    {
        "key": "supplier.auto_approve",
        "category": "공급자",
        "label": "신규 공급자 자동 승인",
        "description": "켜면 신규 공급자가 등록과 동시에 승인되어 바로 판매할 수 있습니다. 끄면 운영자가 심사 후 승인합니다.",
        "value_type": "bool",
        "value": False,
        "unit": None,
        "min_value": None,
        "max_value": None,
    },
    {
        "key": "product.low_stock_threshold",
        "category": "재고",
        "label": "재고 부족 표시 기준",
        "description": "재고가 이 수량 이하인 상품은 상품 API 응답에 is_low_stock=true 로 표시됩니다.",
        "value_type": "int",
        "value": 5,
        "unit": "개",
        "min_value": 0,
        "max_value": 1000,
    },
]


def ensure_rules(db: Session) -> None:
    """정의된 룰이 DB에 없으면 기본값으로 생성합니다 (기존 값은 유지)."""
    existing = {r.key for r in db.scalars(select(Rule))}
    for order, d in enumerate(RULE_DEFINITIONS):
        if d["key"] in existing:
            continue
        db.add(Rule(**{**d, "default_value": d["value"], "sort_order": order, "version": 1, "updated_by": "system"}))
    db.flush()


def list_rules(db: Session) -> list[Rule]:
    return list(db.scalars(select(Rule).order_by(Rule.sort_order, Rule.key)))


def get_rule(db: Session, key: str) -> Rule:
    rule = db.get(Rule, key)
    if rule is None:
        raise AppError(404, "RULE_NOT_FOUND", f"룰을 찾을 수 없습니다: {key}")
    return rule


def rule_values(db: Session) -> dict[str, Rule]:
    return {r.key: r for r in db.scalars(select(Rule))}


def value_of(rules: dict[str, Rule], key: str) -> Any:
    rule = rules.get(key)
    if rule is not None:
        return rule.value
    for d in RULE_DEFINITIONS:
        if d["key"] == key:
            return d["value"]
    raise KeyError(key)


def coerce_value(rule: Rule, raw: Any) -> Any:
    if rule.value_type == "bool":
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str) and raw.lower() in ("true", "false"):
            return raw.lower() == "true"
        raise AppError(422, "RULE_VALUE_INVALID", f"'{rule.label}' 값은 true/false 여야 합니다", {"key": rule.key})
    if isinstance(raw, bool):
        raise AppError(422, "RULE_VALUE_INVALID", f"'{rule.label}' 값은 숫자여야 합니다", {"key": rule.key})
    try:
        num = float(raw)
    except (TypeError, ValueError) as exc:
        raise AppError(422, "RULE_VALUE_INVALID", f"'{rule.label}' 값은 숫자여야 합니다", {"key": rule.key}) from exc
    if rule.value_type == "int":
        if not num.is_integer():
            raise AppError(422, "RULE_VALUE_INVALID", f"'{rule.label}' 값은 정수여야 합니다", {"key": rule.key})
        value: Any = int(num)
    else:
        value = int(num) if num.is_integer() else round(num, 2)
    if rule.min_value is not None and value < rule.min_value:
        raise AppError(
            422,
            "RULE_VALUE_OUT_OF_RANGE",
            f"'{rule.label}' 값은 {rule.min_value:g}{rule.unit or ''} 이상이어야 합니다",
            {"key": rule.key, "min": rule.min_value, "max": rule.max_value, "requested": value},
        )
    if rule.max_value is not None and value > rule.max_value:
        raise AppError(
            422,
            "RULE_VALUE_OUT_OF_RANGE",
            f"'{rule.label}' 값은 {rule.max_value:g}{rule.unit or ''} 이하여야 합니다",
            {"key": rule.key, "min": rule.min_value, "max": rule.max_value, "requested": value},
        )
    return value


def update_rule(db: Session, key: str, raw_value: Any, reason: str, actor: str) -> Rule:
    rule = get_rule(db, key)
    value = coerce_value(rule, raw_value)
    if value == rule.value:
        raise AppError(409, "RULE_UNCHANGED", "현재 값과 같아 변경할 내용이 없습니다", {"key": key, "value": value})
    old = rule.value
    rule.value = value
    rule.version += 1
    rule.updated_at = utcnow()
    rule.updated_by = actor
    db.add(RuleHistory(rule_key=key, version=rule.version, old_value=old, new_value=value, reason=reason or "", changed_by=actor))
    db.add(AuditLog(actor=actor, action="rule.update", target_type="rule", target_id=key, detail={"from": old, "to": value, "version": rule.version, "reason": reason}))
    db.flush()
    return rule


def rollback_rule(db: Session, key: str, history_id: int, actor: str) -> Rule:
    hist = db.get(RuleHistory, history_id)
    if hist is None or hist.rule_key != key:
        raise AppError(404, "RULE_HISTORY_NOT_FOUND", "되돌릴 변경 이력을 찾을 수 없습니다", {"key": key, "history_id": history_id})
    return update_rule(db, key, hist.old_value, f"이력 #{history_id} (v{hist.version}) 변경 되돌리기", actor)


def history(db: Session, key: str | None = None, limit: int = 100) -> list[RuleHistory]:
    q = select(RuleHistory).order_by(RuleHistory.changed_at.desc(), RuleHistory.id.desc()).limit(limit)
    if key:
        q = q.where(RuleHistory.rule_key == key)
    return list(db.scalars(q))
