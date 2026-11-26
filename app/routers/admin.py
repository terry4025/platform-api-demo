from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AuditLog, Order, Product, RuleHistory, Supplier, User, utcnow
from ..schemas import AuditLogOut, RuleHistoryOut, RuleOut, RuleUpdateIn, StatsOut
from ..security import require_staff
from ..services import rules as rule_svc

router = APIRouter(tags=["룰(기준값)·운영"])


@router.get("/rules", response_model=list[RuleOut], summary="룰(운영 기준값) 목록")
def list_rules(db: Session = Depends(get_db)):
    """비개발자가 관리자 화면에서 수정하는 운영 기준값 목록입니다. 값 범위(min/max)와 단위, 현재 버전을 포함합니다."""
    return rule_svc.list_rules(db)


@router.get("/rules/history", response_model=list[RuleHistoryOut], summary="룰 변경 이력")
def rule_history(key: str | None = None, limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)):
    return rule_svc.history(db, key, limit)


@router.get("/rules/{key}", response_model=RuleOut, summary="룰 단건 조회")
def get_rule(key: str, db: Session = Depends(get_db)):
    return rule_svc.get_rule(db, key)


@router.patch("/rules/{key}", response_model=RuleOut, summary="룰 값 변경 (운영자)")
def update_rule(key: str, body: RuleUpdateIn, db: Session = Depends(get_db), user: User = Depends(require_staff)):
    """타입·범위를 검증한 뒤 값을 바꾸고 버전을 올립니다. 변경 이력과 감사 로그가 자동 기록되며, **다음 API 호출부터 즉시 반영**됩니다.

    예: `refund.window_days` 를 5로 바꾸면 전자상거래법 최소 기준(7일) 위반으로 `422 RULE_VALUE_OUT_OF_RANGE` 가 반환됩니다.
    """
    rule = rule_svc.update_rule(db, key, body.value, body.reason, user.email)
    db.commit()
    return rule


@router.post("/rules/{key}/rollback/{history_id}", response_model=RuleOut, summary="룰 변경 되돌리기 (운영자)")
def rollback_rule(key: str, history_id: int, db: Session = Depends(get_db), user: User = Depends(require_staff)):
    """지정한 변경 이력의 **이전 값**으로 되돌립니다. 되돌리기 자체도 새 버전으로 이력에 남습니다."""
    rule = rule_svc.rollback_rule(db, key, history_id, user.email)
    db.commit()
    return rule


@router.get("/stats", response_model=StatsOut, summary="운영 대시보드 지표")
def stats(db: Session = Depends(get_db)):
    rules = rule_svc.rule_values(db)
    low = int(rule_svc.value_of(rules, "product.low_stock_threshold"))
    sup = dict(db.execute(select(Supplier.status, func.count()).group_by(Supplier.status)).all())
    orders = dict(db.execute(select(Order.status, func.count()).group_by(Order.status)).all())
    settled = ("paid", "shipping", "delivered")
    gmv = db.scalar(select(func.coalesce(func.sum(Order.total), 0)).where(Order.status.in_(settled))) or 0
    commission = db.scalar(select(func.coalesce(func.sum(Order.commission_total), 0)).where(Order.status.in_(settled))) or 0
    since = utcnow() - timedelta(hours=24)
    return StatsOut(
        suppliers={k: int(v) for k, v in sup.items()},
        products_active=db.scalar(select(func.count(Product.id)).where(Product.status == "active")) or 0,
        products_low_stock=db.scalar(select(func.count(Product.id)).where(Product.status.in_(("active", "soldout")), Product.stock <= low)) or 0,
        orders={k: int(v) for k, v in orders.items()},
        gmv=int(gmv),
        commission=int(commission),
        rule_changes_24h=db.scalar(select(func.count(RuleHistory.id)).where(RuleHistory.changed_at >= since)) or 0,
    )


@router.get("/audit-logs", response_model=list[AuditLogOut], summary="감사 로그 (운영자)")
def audit_logs(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db), _: User = Depends(require_staff)):
    """룰 변경·공급자 승인·주문 취소 등 관리자 조치를 시간 역순으로 조회합니다."""
    return db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit)).all()
