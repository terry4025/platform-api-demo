"""핵심 API 동작 검증: 룰 즉시 반영·범위 검증·되돌리기·주문·환불 기간·정산·권한·오류 형식."""

from datetime import timedelta

from app.db import SessionLocal
from app.models import Order, utcnow

from .conftest import auth

CART = [{"product_id": 3, "quantity": 1}, {"product_id": 11, "quantity": 1}]  # 녹차 12,000(기본 10%) + 머그 22,000(담다 12%)


def quote(client, items=CART, customer_id=None):
    r = client.post("/api/v1/orders/quote", json={"items": items, "customer_id": customer_id})
    assert r.status_code == 200, r.text
    return r.json()


def test_health_meta_and_schema(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    meta = client.get("/api/v1/meta").json()
    assert meta["counts"]["tables"] == 9
    assert meta["counts"]["rules"] == 9
    assert meta["counts"]["endpoints"] >= 25
    schema = client.get("/api/v1/meta/schema").json()
    assert schema["mermaid"].startswith("erDiagram")
    assert {t["name"] for t in schema["tables"]} >= {"rules", "rule_history", "orders", "order_items"}


def test_login_me_and_invalid_credentials(client):
    me = client.get("/api/v1/auth/me", headers=auth(client))
    assert me.json()["role"] == "admin"
    bad = client.post("/api/v1/auth/login", json={"email": "admin@demo.kr", "password": "wrong"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_commission_rule_change_is_reflected_immediately(client):
    before = quote(client)
    assert before["commission_total"] == 1200 + 2640
    r = client.patch("/api/v1/rules/commission.default_rate", json={"value": 12, "reason": "테스트"}, headers=auth(client))
    assert r.status_code == 200
    assert r.json()["version"] == 2
    after = quote(client)
    assert after["commission_total"] == 1440 + 2640  # 개별 수수료 공급자(12%)는 영향 없음
    applied = {a["key"]: a for a in after["applied_rules"]}
    assert applied["commission.default_rate"]["value"] == 12
    assert applied["commission.default_rate"]["version"] == 2


def test_rule_range_validation_blocks_illegal_refund_window(client):
    r = client.patch("/api/v1/rules/refund.window_days", json={"value": 5}, headers=auth(client))
    assert r.status_code == 422
    body = r.json()["error"]
    assert body["code"] == "RULE_VALUE_OUT_OF_RANGE"
    assert body["details"]["min"] == 7
    assert client.patch("/api/v1/rules/order.min_amount", json={"value": "abc"}, headers=auth(client)).json()["error"]["code"] == "RULE_VALUE_INVALID"


def test_rule_update_requires_staff_role(client):
    assert client.patch("/api/v1/rules/order.min_amount", json={"value": 5000}).status_code == 401
    r = client.patch("/api/v1/rules/order.min_amount", json={"value": 5000}, headers=auth(client, "customer@demo.kr"))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"


def test_rollback_restores_previous_value_and_keeps_history(client):
    h = auth(client, "ops@demo.kr")
    client.patch("/api/v1/rules/shipping.base_fee", json={"value": 4000, "reason": "택배비 인상"}, headers=h)
    hist = client.get("/api/v1/rules/history?key=shipping.base_fee").json()
    assert hist[0]["old_value"] == 3000 and hist[0]["new_value"] == 4000 and hist[0]["changed_by"] == "ops@demo.kr"
    r = client.post(f"/api/v1/rules/shipping.base_fee/rollback/{hist[0]['id']}", headers=h)
    assert r.json()["value"] == 3000 and r.json()["version"] == 3
    assert len(client.get("/api/v1/rules/history?key=shipping.base_fee").json()) == 2


def test_free_shipping_threshold_rule(client):
    assert quote(client)["shipping_fee"] == 3000  # 34,000 < 50,000
    client.patch("/api/v1/rules/shipping.free_threshold", json={"value": 30000}, headers=auth(client))
    assert quote(client)["shipping_fee"] == 0


def test_min_order_rule_blocks_order_creation(client):
    client.patch("/api/v1/rules/order.min_amount", json={"value": 50000}, headers=auth(client))
    q = quote(client)
    assert not q["orderable"]
    assert any(v["code"] == "ORDER_BELOW_MINIMUM" for v in q["violations"])
    r = client.post("/api/v1/orders", json={"items": CART}, headers=auth(client, "newbie@demo.kr"))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "ORDER_NOT_ALLOWED"


def test_max_quantity_rule(client):
    q = quote(client, [{"product_id": 1, "quantity": 11}])
    assert any(v["code"] == "QUANTITY_LIMIT_EXCEEDED" for v in q["violations"])


def test_first_order_discount_only_for_new_customers(client):
    assert quote(client)["discount"] == round(34000 * 0.05)
    assert quote(client, customer_id=4)["discount"] == 0  # customer@demo.kr 는 주문 이력 있음


def test_create_order_decrements_stock_and_snapshots_commission(client):
    h = auth(client, "newbie@demo.kr")
    stock_before = client.get("/api/v1/products/3").json()["stock"]
    r = client.post("/api/v1/orders", json={"items": CART}, headers=h)
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["status"] == "pending" and order["order_no"].startswith("ORD-")
    assert client.get("/api/v1/products/3").json()["stock"] == stock_before - 1
    client.patch("/api/v1/rules/commission.default_rate", json={"value": 20}, headers=auth(client))
    again = client.get(f"/api/v1/orders/{order['id']}", headers=h).json()
    assert again["commission_total"] == order["commission_total"]  # 과거 주문은 스냅샷 유지


def test_refund_window_rule_controls_cancellation(client):
    h = auth(client)
    with SessionLocal() as db:
        target = db.query(Order).filter(Order.status == "delivered").order_by(Order.paid_at.desc()).first()
        target.paid_at = utcnow() - timedelta(days=10)
        db.commit()
        oid = target.id
    r = client.post(f"/api/v1/orders/{oid}/cancel", json={"reason": "반품"}, headers=h)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "REFUND_WINDOW_EXPIRED"
    client.patch("/api/v1/rules/refund.window_days", json={"value": 14}, headers=h)
    ok = client.post(f"/api/v1/orders/{oid}/cancel", json={"reason": "반품"}, headers=h)
    assert ok.status_code == 200 and ok.json()["status"] == "refunded"


def test_supplier_auto_approve_rule(client):
    h = auth(client)
    a = client.post("/api/v1/suppliers", json={"name": "테스트상점", "business_no": "111-22-33333"}, headers=h).json()
    assert a["status"] == "pending"
    client.patch("/api/v1/rules/supplier.auto_approve", json={"value": True}, headers=h)
    b = client.post("/api/v1/suppliers", json={"name": "테스트상점2", "business_no": "111-22-44444"}, headers=h).json()
    assert b["status"] == "approved"


def test_low_stock_flag_follows_rule(client):
    assert client.get("/api/v1/products/2").json()["is_low_stock"] is True  # 재고 4 ≤ 5
    client.patch("/api/v1/rules/product.low_stock_threshold", json={"value": 3}, headers=auth(client))
    assert client.get("/api/v1/products/2").json()["is_low_stock"] is False


def test_settlements_exclude_cancelled_and_pending(client):
    s = client.get("/api/v1/settlements", headers=auth(client)).json()
    assert s["totals"]["order_count"] == 4
    assert s["totals"]["gross_sales"] == s["totals"]["commission"] + s["totals"]["payout"]
    assert client.get("/api/v1/settlements", headers=auth(client, "customer@demo.kr")).status_code == 403


def test_validation_error_format(client):
    r = client.post("/api/v1/suppliers", json={"name": "x", "business_no": "12345"}, headers=auth(client))
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"][0]["field"] == "business_no"


def test_product_pagination_and_filters(client):
    page = client.get("/api/v1/products?size=5&page=1").json()
    assert len(page["items"]) == 5 and page["total"] == 14 and page["pages"] == 3
    low = client.get("/api/v1/products?low_stock=true").json()
    assert all(p["is_low_stock"] for p in low["items"])


def test_supplier_can_edit_only_own_products(client):
    h = auth(client, "supplier@demo.kr")  # 성수 리빙랩
    assert client.patch("/api/v1/products/1", json={"price": 1000}, headers=h).status_code == 403
    r = client.patch("/api/v1/products/4", json={"price": 99000}, headers=h)
    assert r.status_code == 200 and r.json()["price"] == 99000


def test_customer_sees_only_own_orders(client):
    assert client.get("/api/v1/orders", headers=auth(client, "newbie@demo.kr")).json()["total"] == 0
    assert client.get("/api/v1/orders", headers=auth(client, "customer@demo.kr")).json()["total"] == 6
