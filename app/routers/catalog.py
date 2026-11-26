from __future__ import annotations

import math

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import AppError
from ..models import AuditLog, Category, Product, Supplier, User, utcnow
from ..schemas import CategoryOut, Page, ProductIn, ProductOut, ProductPatch, SupplierIn, SupplierOut, SupplierPatch, SupplierStatusIn
from ..security import get_current_user, require_staff
from ..services.rules import rule_values, value_of

router = APIRouter(tags=["공급자·상품"])


# ── 공급자 ──────────────────────────────────────────────────────────
def _supplier_out(db: Session, s: Supplier, default_rate: float) -> SupplierOut:
    count = db.scalar(select(func.count(Product.id)).where(Product.supplier_id == s.id)) or 0
    return SupplierOut(
        id=s.id,
        name=s.name,
        business_no=s.business_no,
        status=s.status,  # type: ignore[arg-type]
        commission_rate_override=s.commission_rate_override,
        effective_commission_rate=s.commission_rate_override if s.commission_rate_override is not None else default_rate,
        product_count=count,
        created_at=s.created_at,
        approved_at=s.approved_at,
    )


@router.get("/suppliers", response_model=Page[SupplierOut], summary="공급자 목록")
def list_suppliers(
    status: str | None = Query(default=None, pattern="^(pending|approved|suspended)$"),
    q: str | None = Query(default=None, max_length=50, description="이름 검색"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    base = select(Supplier)
    if status:
        base = base.where(Supplier.status == status)
    if q:
        base = base.where(Supplier.name.contains(q))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(Supplier.id).offset((page - 1) * size).limit(size)).all()
    rate = float(value_of(rule_values(db), "commission.default_rate"))
    return Page(items=[_supplier_out(db, s, rate) for s in rows], total=total, page=page, size=size, pages=max(1, math.ceil(total / size)))


@router.post("/suppliers", response_model=SupplierOut, status_code=201, summary="공급자 등록")
def create_supplier(body: SupplierIn, db: Session = Depends(get_db), user: User = Depends(require_staff)):
    """`supplier.auto_approve` 룰이 켜져 있으면 등록과 동시에 승인됩니다."""
    if db.scalar(select(Supplier).where(Supplier.business_no == body.business_no)):
        raise AppError(409, "DUPLICATE_BUSINESS_NO", "이미 등록된 사업자등록번호입니다", {"business_no": body.business_no})
    rules = rule_values(db)
    auto = bool(value_of(rules, "supplier.auto_approve"))
    s = Supplier(name=body.name, business_no=body.business_no, commission_rate_override=body.commission_rate_override, status="approved" if auto else "pending")
    if auto:
        s.approved_at = utcnow()
    db.add(s)
    db.flush()
    db.add(AuditLog(actor=user.email, action="supplier.create", target_type="supplier", target_id=str(s.id), detail={"auto_approved": auto}))
    db.commit()
    return _supplier_out(db, s, float(value_of(rules, "commission.default_rate")))


@router.get("/suppliers/{supplier_id}", response_model=SupplierOut, summary="공급자 상세")
def get_supplier(supplier_id: int, db: Session = Depends(get_db)):
    s = db.get(Supplier, supplier_id)
    if s is None:
        raise AppError(404, "SUPPLIER_NOT_FOUND", "공급자를 찾을 수 없습니다")
    return _supplier_out(db, s, float(value_of(rule_values(db), "commission.default_rate")))


@router.patch("/suppliers/{supplier_id}", response_model=SupplierOut, summary="공급자 수정")
def patch_supplier(supplier_id: int, body: SupplierPatch, db: Session = Depends(get_db), user: User = Depends(require_staff)):
    s = db.get(Supplier, supplier_id)
    if s is None:
        raise AppError(404, "SUPPLIER_NOT_FOUND", "공급자를 찾을 수 없습니다")
    if body.name is not None:
        s.name = body.name
    if body.clear_commission_override:
        s.commission_rate_override = None
    elif body.commission_rate_override is not None:
        s.commission_rate_override = body.commission_rate_override
    db.add(AuditLog(actor=user.email, action="supplier.update", target_type="supplier", target_id=str(s.id), detail=body.model_dump(exclude_none=True)))
    db.commit()
    return _supplier_out(db, s, float(value_of(rule_values(db), "commission.default_rate")))


@router.post("/suppliers/{supplier_id}/status", response_model=SupplierOut, summary="공급자 승인·정지")
def set_supplier_status(supplier_id: int, body: SupplierStatusIn, db: Session = Depends(get_db), user: User = Depends(require_staff)):
    s = db.get(Supplier, supplier_id)
    if s is None:
        raise AppError(404, "SUPPLIER_NOT_FOUND", "공급자를 찾을 수 없습니다")
    if s.status == body.status:
        raise AppError(409, "STATUS_UNCHANGED", "이미 같은 상태입니다", {"status": s.status})
    old = s.status
    s.status = body.status
    if body.status == "approved":
        s.approved_at = utcnow()
    db.add(AuditLog(actor=user.email, action="supplier.status", target_type="supplier", target_id=str(s.id), detail={"from": old, "to": body.status, "reason": body.reason}))
    db.commit()
    return _supplier_out(db, s, float(value_of(rule_values(db), "commission.default_rate")))


# ── 카테고리·상품 ────────────────────────────────────────────────────
@router.get("/categories", response_model=list[CategoryOut], summary="카테고리 목록")
def list_categories(db: Session = Depends(get_db)):
    return db.scalars(select(Category).order_by(Category.id)).all()


def _product_out(p: Product, low: int) -> ProductOut:
    return ProductOut(
        id=p.id,
        supplier_id=p.supplier_id,
        supplier_name=p.supplier.name if p.supplier else None,
        category_id=p.category_id,
        category_name=p.category.name if p.category else None,
        name=p.name,
        description=p.description,
        price=p.price,
        stock=p.stock,
        status=p.status,  # type: ignore[arg-type]
        attributes=p.attributes or {},
        is_low_stock=p.stock <= low,
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


SORTS = {
    "newest": Product.id.desc(),
    "price_asc": Product.price.asc(),
    "price_desc": Product.price.desc(),
    "stock_asc": Product.stock.asc(),
}


@router.get("/products", response_model=Page[ProductOut], summary="상품 목록 (검색·필터·정렬·페이지)")
def list_products(
    q: str | None = Query(default=None, max_length=50, description="상품명 검색"),
    category_id: int | None = None,
    supplier_id: int | None = None,
    status: str | None = Query(default=None, pattern="^(draft|active|soldout|hidden)$"),
    min_price: int | None = Query(default=None, ge=0),
    max_price: int | None = Query(default=None, ge=0),
    low_stock: bool | None = Query(default=None, description="true 면 재고 부족 상품만"),
    sort: str = Query(default="newest", pattern="^(newest|price_asc|price_desc|stock_asc)$"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    low = int(value_of(rule_values(db), "product.low_stock_threshold"))
    base = select(Product)
    if q:
        base = base.where(or_(Product.name.contains(q), Product.description.contains(q)))
    if category_id:
        base = base.where(Product.category_id == category_id)
    if supplier_id:
        base = base.where(Product.supplier_id == supplier_id)
    if status:
        base = base.where(Product.status == status)
    if min_price is not None:
        base = base.where(Product.price >= min_price)
    if max_price is not None:
        base = base.where(Product.price <= max_price)
    if low_stock:
        base = base.where(Product.stock <= low)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(SORTS[sort], Product.id.desc()).offset((page - 1) * size).limit(size)).all()
    return Page(items=[_product_out(p, low) for p in rows], total=total, page=page, size=size, pages=max(1, math.ceil(total / size)))


def _can_edit_product(user: User, supplier_id: int) -> None:
    if user.role in ("admin", "operator"):
        return
    if user.role == "supplier" and user.supplier_id == supplier_id:
        return
    raise AppError(403, "FORBIDDEN", "본인 공급자의 상품만 등록·수정할 수 있습니다")


@router.post("/products", response_model=ProductOut, status_code=201, summary="상품 등록")
def create_product(body: ProductIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _can_edit_product(user, body.supplier_id)
    s = db.get(Supplier, body.supplier_id)
    if s is None:
        raise AppError(404, "SUPPLIER_NOT_FOUND", "공급자를 찾을 수 없습니다")
    if body.category_id and db.get(Category, body.category_id) is None:
        raise AppError(404, "CATEGORY_NOT_FOUND", "카테고리를 찾을 수 없습니다")
    p = Product(**body.model_dump())
    db.add(p)
    db.flush()
    db.add(AuditLog(actor=user.email, action="product.create", target_type="product", target_id=str(p.id), detail={"name": p.name}))
    db.commit()
    db.refresh(p)
    return _product_out(p, int(value_of(rule_values(db), "product.low_stock_threshold")))


@router.get("/products/{product_id}", response_model=ProductOut, summary="상품 상세")
def get_product(product_id: int, db: Session = Depends(get_db)):
    p = db.get(Product, product_id)
    if p is None:
        raise AppError(404, "PRODUCT_NOT_FOUND", "상품을 찾을 수 없습니다")
    return _product_out(p, int(value_of(rule_values(db), "product.low_stock_threshold")))


@router.patch("/products/{product_id}", response_model=ProductOut, summary="상품 수정")
def patch_product(product_id: int, body: ProductPatch, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    p = db.get(Product, product_id)
    if p is None:
        raise AppError(404, "PRODUCT_NOT_FOUND", "상품을 찾을 수 없습니다")
    _can_edit_product(user, p.supplier_id)
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(p, k, v)
    if "stock" in changes and p.stock == 0 and p.status == "active":
        p.status = "soldout"
    db.add(AuditLog(actor=user.email, action="product.update", target_type="product", target_id=str(p.id), detail=changes))
    db.commit()
    db.refresh(p)
    return _product_out(p, int(value_of(rule_values(db), "product.low_stock_threshold")))


@router.delete("/products/{product_id}", status_code=204, summary="상품 숨김 (소프트 삭제)")
def delete_product(product_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """주문 이력 보존을 위해 실제 삭제 대신 status=hidden 으로 전환합니다."""
    p = db.get(Product, product_id)
    if p is None:
        raise AppError(404, "PRODUCT_NOT_FOUND", "상품을 찾을 수 없습니다")
    _can_edit_product(user, p.supplier_id)
    p.status = "hidden"
    db.add(AuditLog(actor=user.email, action="product.hide", target_type="product", target_id=str(p.id), detail={}))
    db.commit()
