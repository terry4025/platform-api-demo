"""데모 데이터 (가상의 로컬 브랜드 마켓플레이스)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import Base
from ..models import Category, Order, OrderItem, Product, Rule, Supplier, User, utcnow
from ..security import hash_password
from .rules import RULE_DEFINITIONS, ensure_rules

DEMO_PASSWORD = "demo1234"


def is_seeded(db: Session) -> bool:
    return bool(db.scalar(select(func.count()).select_from(Rule)))


def reset_database(db: Session) -> None:
    bind = db.get_bind()
    db.close()
    Base.metadata.drop_all(bind=bind)
    Base.metadata.create_all(bind=bind)


def seed(db: Session) -> None:
    now = utcnow()
    ensure_rules(db)
    defaults = {d["key"]: d["value"] for d in RULE_DEFINITIONS}

    cats = {
        slug: Category(name=name, slug=slug)
        for slug, name in [("food", "식품"), ("living", "리빙"), ("beauty", "뷰티"), ("craft", "공예·잡화")]
    }
    db.add_all(cats.values())

    sup_specs = [
        ("제주한라농원", "120-81-11111", "approved", None),
        ("성수 리빙랩", "211-86-22222", "approved", 8.0),
        ("오롯이 뷰티", "314-87-33333", "approved", None),
        ("담다 공방", "105-88-44444", "approved", 12.0),
        ("그린팜 협동조합", "409-82-55555", "pending", None),
        ("바른먹거리", "617-85-66666", "suspended", None),
    ]
    sups = []
    for i, (name, bno, status, override) in enumerate(sup_specs):
        s = Supplier(name=name, business_no=bno, status=status, commission_rate_override=override, created_at=now - timedelta(days=60 - i * 5))
        if status == "approved":
            s.approved_at = s.created_at + timedelta(days=1)
        sups.append(s)
    db.add_all(sups)
    db.flush()

    prod_specs = [
        (0, "food", "제주 노지 감귤 5kg", 29000, 42, {"원산지": "제주", "중량": "5kg"}),
        (0, "food", "한라봉 선물세트 3kg", 45000, 4, {"원산지": "제주", "포장": "선물용"}),
        (0, "food", "제주 녹차 티백 50입", 12000, 80, {"원산지": "제주"}),
        (1, "living", "린넨 침구 커버 Q", 89000, 15, {"소재": "린넨 100%"}),
        (1, "living", "세라믹 디퓨저 200ml", 32000, 3, {"향": "우디"}),
        (1, "living", "원목 트레이 M", 24000, 27, {"소재": "월넛"}),
        (2, "beauty", "약산성 클렌징폼 150ml", 16000, 120, {"피부타입": "민감성"}),
        (2, "beauty", "시카 진정 앰플 30ml", 28000, 5, {"용량": "30ml"}),
        (2, "beauty", "핸드크림 3종 세트", 19000, 60, {}),
        (3, "craft", "수제 가죽 카드지갑", 38000, 9, {"소재": "베지터블 레더"}),
        (3, "craft", "도자기 머그컵", 22000, 18, {"용량": "350ml"}),
        (3, "craft", "라탄 바스켓 L", 41000, 0, {}),
        (4, "food", "무농약 쌈채소 박스", 15000, 50, {}),
        (5, "food", "수제 그래놀라 500g", 13500, 40, {}),
    ]
    prods = []
    for sidx, cslug, name, price, stock, attrs in prod_specs:
        status = "soldout" if stock == 0 else "active"
        prods.append(
            Product(
                supplier_id=sups[sidx].id,
                category_id=cats[cslug].id,
                name=name,
                description=f"{sups[sidx].name}의 {name}",
                price=price,
                stock=stock,
                status=status,
                attributes=attrs,
            )
        )
    db.add_all(prods)
    db.flush()

    users = [
        User(email="admin@demo.kr", name="데모 관리자", role="admin", password_hash=hash_password(DEMO_PASSWORD)),
        User(email="ops@demo.kr", name="운영 담당자", role="operator", password_hash=hash_password(DEMO_PASSWORD)),
        User(email="supplier@demo.kr", name="성수 리빙랩 담당자", role="supplier", supplier_id=sups[1].id, password_hash=hash_password(DEMO_PASSWORD)),
        User(email="customer@demo.kr", name="김단골", role="customer", password_hash=hash_password(DEMO_PASSWORD)),
        User(email="newbie@demo.kr", name="이신규", role="customer", password_hash=hash_password(DEMO_PASSWORD)),
    ]
    db.add_all(users)
    db.flush()
    customer = users[3]

    default_rate = float(defaults["commission.default_rate"])
    order_specs = [
        # (status, days_ago_created, [(product_idx, qty)])
        ("delivered", 25, [(0, 1), (2, 2)]),
        ("delivered", 10, [(3, 1)]),
        ("shipping", 3, [(6, 2), (8, 1)]),
        ("paid", 1, [(9, 1), (10, 2)]),
        ("pending", 0, [(5, 1)]),
        ("cancelled", 5, [(7, 1)]),
    ]
    for idx, (status, days_ago, lines) in enumerate(order_specs, start=1):
        created = now - timedelta(days=days_ago, hours=2)
        order = Order(order_no=f"ORD-{created:%Y%m%d}-{idx:05d}", customer_id=customer.id, status=status, created_at=created)
        subtotal = commission_total = 0
        for pidx, qty in lines:
            p = prods[pidx]
            sup = sups[[s.id for s in sups].index(p.supplier_id)]
            rate = float(sup.commission_rate_override) if sup.commission_rate_override is not None else default_rate
            lt = p.price * qty
            com = round(lt * rate / 100)
            subtotal += lt
            commission_total += com
            order.items.append(
                OrderItem(product_id=p.id, supplier_id=p.supplier_id, product_name=p.name, unit_price=p.price, quantity=qty, line_total=lt, commission_rate=rate, commission_amount=com, payout_amount=lt - com)
            )
        discount = round(subtotal * float(defaults["promo.first_order_discount_rate"]) / 100) if idx == 1 else 0
        shipping = 0 if subtotal >= int(defaults["shipping.free_threshold"]) else int(defaults["shipping.base_fee"])
        order.subtotal, order.discount, order.shipping_fee = subtotal, discount, shipping
        order.total = subtotal - discount + shipping
        order.commission_total = commission_total
        if status in ("paid", "shipping", "delivered", "cancelled"):
            order.paid_at = created + timedelta(minutes=10)
        if status == "cancelled":
            order.cancelled_at = created + timedelta(hours=5)
            order.cancel_reason = "고객 단순 변심"
        db.add(order)
    db.flush()


def init_database(db: Session) -> bool:
    """테이블을 만들고 비어 있으면 데모 데이터를 넣습니다. 새로 시드했으면 True."""
    Base.metadata.create_all(bind=db.get_bind())
    if is_seeded(db):
        ensure_rules(db)
        db.commit()
        return False
    seed(db)
    db.commit()
    return True
