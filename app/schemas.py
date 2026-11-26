"""API 요청·응답 스키마 (Swagger 명세서에 그대로 노출됩니다)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int = Field(description="전체 건수")
    page: int = Field(description="현재 페이지 (1부터)")
    size: int = Field(description="페이지 크기")
    pages: int = Field(description="전체 페이지 수")


class ErrorDetail(BaseModel):
    code: str = Field(examples=["RULE_VALUE_OUT_OF_RANGE"])
    message: str = Field(examples=["'청약철회(환불) 가능 기간' 값은 7일 이상이어야 합니다"])
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


# ── 인증 ────────────────────────────────────────────────────────────
class LoginIn(BaseModel):
    email: str = Field(examples=["admin@demo.kr"])
    password: str = Field(examples=["demo1234"])


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


class UserOut(ORM):
    id: int
    email: str
    name: str
    role: str
    supplier_id: int | None = None


# ── 공급자 ──────────────────────────────────────────────────────────
SupplierStatus = Literal["pending", "approved", "suspended"]


class SupplierIn(BaseModel):
    name: str = Field(min_length=1, max_length=120, examples=["서촌 베이커리"])
    business_no: str = Field(pattern=r"^\d{3}-\d{2}-\d{5}$", examples=["123-45-67890"], description="사업자등록번호 (000-00-00000)")
    commission_rate_override: float | None = Field(default=None, ge=0, le=50, description="개별 수수료율(%). 비우면 기본 수수료율 룰 적용")


class SupplierPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    commission_rate_override: float | None = Field(default=None, ge=0, le=50)
    clear_commission_override: bool = Field(default=False, description="true 면 개별 수수료율을 지우고 기본 룰을 적용")


class SupplierOut(ORM):
    id: int
    name: str
    business_no: str
    status: SupplierStatus
    commission_rate_override: float | None
    effective_commission_rate: float = Field(description="실제 적용 수수료율(개별 설정 또는 기본 룰)")
    product_count: int = 0
    created_at: datetime
    approved_at: datetime | None


class SupplierStatusIn(BaseModel):
    status: SupplierStatus
    reason: str = Field(default="", max_length=300)


# ── 카테고리·상품 ────────────────────────────────────────────────────
class CategoryOut(ORM):
    id: int
    name: str
    slug: str


ProductStatus = Literal["draft", "active", "soldout", "hidden"]


class ProductIn(BaseModel):
    supplier_id: int
    category_id: int | None = None
    name: str = Field(min_length=1, max_length=200, examples=["유기농 감귤 3kg"])
    description: str = Field(default="", max_length=2000)
    price: int = Field(gt=0, le=100_000_000, examples=[25000], description="판매가 (원)")
    stock: int = Field(ge=0, le=1_000_000, examples=[30])
    status: ProductStatus = "active"
    attributes: dict[str, Any] = Field(default_factory=dict, description="자유 속성 (원산지, 용량 등)")


class ProductPatch(BaseModel):
    category_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    price: int | None = Field(default=None, gt=0, le=100_000_000)
    stock: int | None = Field(default=None, ge=0, le=1_000_000)
    status: ProductStatus | None = None
    attributes: dict[str, Any] | None = None


class ProductOut(ORM):
    id: int
    supplier_id: int
    supplier_name: str | None = None
    category_id: int | None
    category_name: str | None = None
    name: str
    description: str
    price: int
    stock: int
    status: ProductStatus
    attributes: dict[str, Any]
    is_low_stock: bool = Field(description="재고 ≤ product.low_stock_threshold 룰")
    created_at: datetime
    updated_at: datetime


# ── 주문 ────────────────────────────────────────────────────────────
class QuoteItemIn(BaseModel):
    product_id: int = Field(examples=[1])
    quantity: int = Field(ge=1, le=10_000, examples=[2])


class QuoteIn(BaseModel):
    items: list[QuoteItemIn] = Field(min_length=1, max_length=50)
    customer_id: int | None = Field(default=None, description="비우면 신규 고객(첫 주문) 기준으로 계산")


class OrderCreateIn(BaseModel):
    items: list[QuoteItemIn] = Field(min_length=1, max_length=50)


class Violation(BaseModel):
    code: str
    message: str
    product_id: int | None = None
    rule: str | None = None


class AppliedRule(BaseModel):
    key: str
    label: str
    value: Any
    unit: str | None
    version: int


class QuoteLine(BaseModel):
    product_id: int
    product_name: str
    supplier_id: int
    supplier_name: str | None
    unit_price: int
    quantity: int
    line_total: int
    commission_rate: float
    commission_rate_source: str
    commission_amount: int
    payout_amount: int


class QuoteOut(BaseModel):
    lines: list[QuoteLine]
    subtotal: int
    discount: int
    discount_reason: str | None
    shipping_fee: int
    shipping_reason: str
    total: int
    commission_total: int
    payout_total: int
    is_first_order: bool
    orderable: bool
    violations: list[Violation]
    applied_rules: list[AppliedRule] = Field(description="이 계산에 사용된 룰과 버전 (변경 즉시 반영 확인용)")


OrderStatus = Literal["pending", "paid", "shipping", "delivered", "cancelled", "refunded"]


class OrderItemOut(ORM):
    id: int
    product_id: int
    supplier_id: int
    product_name: str
    unit_price: int
    quantity: int
    line_total: int
    commission_rate: float
    commission_amount: int
    payout_amount: int


class OrderOut(ORM):
    id: int
    order_no: str
    customer_id: int
    customer_name: str | None = None
    status: OrderStatus
    subtotal: int
    discount: int
    shipping_fee: int
    total: int
    commission_total: int
    created_at: datetime
    paid_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    refundable_until: datetime | None = Field(default=None, description="결제일 + refund.window_days 룰")
    items: list[OrderItemOut] = []


class OrderStatusIn(BaseModel):
    status: Literal["shipping", "delivered"]


class OrderCancelIn(BaseModel):
    reason: str = Field(default="고객 요청", max_length=300)


# ── 정산·통계 ────────────────────────────────────────────────────────
class SettlementRow(BaseModel):
    supplier_id: int
    supplier_name: str
    order_count: int
    gross_sales: int
    commission: int
    payout: int


class SettlementOut(BaseModel):
    date_from: datetime | None
    date_to: datetime | None
    rows: list[SettlementRow]
    totals: SettlementRow


class StatsOut(BaseModel):
    suppliers: dict[str, int]
    products_active: int
    products_low_stock: int
    orders: dict[str, int]
    gmv: int = Field(description="결제 완료 이후 상태 주문의 결제금액 합계")
    commission: int
    rule_changes_24h: int


# ── 룰 ──────────────────────────────────────────────────────────────
class RuleOut(ORM):
    key: str
    category: str
    label: str
    description: str
    value_type: Literal["int", "percent", "bool"]
    value: Any
    default_value: Any
    unit: str | None
    min_value: float | None
    max_value: float | None
    version: int
    updated_at: datetime
    updated_by: str


class RuleUpdateIn(BaseModel):
    value: Any = Field(examples=[12])
    reason: str = Field(default="", max_length=300, examples=["연말 프로모션 기간 수수료 조정"])


class RuleHistoryOut(ORM):
    id: int
    rule_key: str
    version: int
    old_value: Any
    new_value: Any
    reason: str
    changed_by: str
    changed_at: datetime


class AuditLogOut(ORM):
    id: int
    actor: str
    action: str
    target_type: str
    target_id: str
    detail: dict[str, Any]
    created_at: datetime


TokenOut.model_rebuild()
