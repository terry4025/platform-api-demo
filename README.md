# 플랫폼 DB · REST API 서버 (실행 데모)

[![CI](https://github.com/terry4025/platform-api-demo/actions/workflows/ci.yml/badge.svg)](https://github.com/terry4025/platform-api-demo/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-4169E1?logo=postgresql&logoColor=white)

공급자 → 상품 → 주문 → 정산 흐름을 가진 플랫폼의 **DB 스키마 + REST API 서버**와,
비개발자가 운영 기준값(룰)을 직접 수정하는 **관리자 화면**을 함께 구현한 데모입니다.

| 바로가기 | 주소 |
|---|---|
| 데모 소개 | https://platform-db-api-demo.vercel.app |
| API 명세서 (Swagger) | https://platform-db-api-demo.vercel.app/docs |
| 룰 관리 관리자 화면 | https://platform-db-api-demo.vercel.app/admin |
| DB 스키마 (ERD) | https://platform-db-api-demo.vercel.app/erd |

> 데모 계정 (비밀번호 공통 `demo1234`) — `admin@demo.kr` 관리자 · `ops@demo.kr` 운영자 · `supplier@demo.kr` 공급자 · `customer@demo.kr` 고객

---

## 1. 실행 (30분 안에 로컬 실행)

### Docker (권장 · API + PostgreSQL 한 번에)
```bash
docker compose up --build
# http://localhost:8000        데모 소개
# http://localhost:8000/docs   API 명세서
# http://localhost:8000/admin  관리자 화면
```
컨테이너가 뜨면서 `alembic upgrade head` 로 스키마를 만들고, 빈 DB면 데모 데이터를 자동으로 넣습니다.

### Python 직접 실행 (SQLite)
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env            # DATABASE_URL 비워두면 SQLite 파일 사용
alembic upgrade head
uvicorn app.main:app --reload
```

### 테스트
```bash
pytest -q        # 19개 시나리오: 룰 즉시 반영·범위 검증·되돌리기·주문·환불 기간·정산·권한·오류 형식
```
GitHub Actions 에서 커밋마다 **pytest + PostgreSQL 마이그레이션 검증(upgrade → check → downgrade)** 이 자동 실행됩니다.

---

## 2. 핵심 설계

### 운영 기준값(룰)을 코드에서 분리
자주 바뀌는 정책 값은 `rules` 테이블에 두고, 모든 계산은 **실행 시점에 DB 값을 읽습니다.**
관리자가 값을 바꾸면 **배포 없이 다음 API 호출부터 즉시 반영**됩니다.

| 룰 키 | 의미 | 기본값 | 허용 범위 |
|---|---|---|---|
| `commission.default_rate` | 기본 판매 수수료율 | 10% | 0 ~ 50 |
| `order.min_amount` | 최소 주문 금액 | 10,000원 | 0 ~ 1,000,000 |
| `order.max_qty_per_item` | 상품당 최대 주문 수량 | 10개 | 1 ~ 999 |
| `shipping.base_fee` | 기본 배송비 | 3,000원 | 0 ~ 50,000 |
| `shipping.free_threshold` | 무료배송 기준 금액 | 50,000원 | 0 ~ 10,000,000 |
| `refund.window_days` | 청약철회(환불) 가능 기간 | 7일 | **7** ~ 90 (전자상거래법 최소 7일) |
| `promo.first_order_discount_rate` | 첫 주문 할인율 | 5% | 0 ~ 50 |
| `supplier.auto_approve` | 신규 공급자 자동 승인 | 꺼짐 | true / false |
| `product.low_stock_threshold` | 재고 부족 표시 기준 | 5개 | 0 ~ 1,000 |

- **타입·범위 검증**: 잘못된 값은 서버에서 `422 RULE_VALUE_OUT_OF_RANGE` 로 거부
- **버전 + 변경 이력**: `rule_history` 에 누가·언제·이전값→새값·사유 기록
- **되돌리기**: `POST /rules/{key}/rollback/{history_id}` (되돌리기도 새 버전으로 기록)
- **감사 로그**: 룰 변경·공급자 승인·주문 취소 등 관리자 조치를 `audit_logs` 에 기록

### 정책이 바뀌어도 과거 데이터는 그대로
주문 라인(`order_items`)에 **주문 시점의 가격·수수료율을 스냅샷**으로 저장합니다.
수수료율 룰을 나중에 바꿔도 이미 발생한 주문의 정산 금액은 변하지 않습니다.

### 프론트 연동을 위한 API 규격 통일
- 오류: `{"error": {"code": "ORDER_NOT_ALLOWED", "message": "...", "details": {...}}}` → 프론트는 `code` 로 분기
- 목록: `?page=1&size=20` → `{"items", "total", "page", "size", "pages"}`
- 인증: `Authorization: Bearer <JWT>` · 역할: admin / operator / supplier / customer
- 금액은 원 단위 정수, 시간은 ISO 8601 (UTC)

---

## 3. DB 스키마

```mermaid
erDiagram
    suppliers ||--o{ products : "supplier_id"
    categories ||--o{ products : "category_id"
    suppliers ||--o{ users : "supplier_id"
    users ||--o{ orders : "customer_id"
    orders ||--o{ order_items : "order_id"
    products ||--o{ order_items : "product_id"
    suppliers ||--o{ order_items : "supplier_id"
    rules ||--o{ rule_history : "rule_key"
```

| 테이블 | 설명 |
|---|---|
| `users` | 사용자 (역할: 관리자·운영자·공급자·고객) |
| `suppliers` | 입점 공급자 · 심사 상태 · 개별 수수료율 |
| `categories` | 상품 카테고리 |
| `products` | 상품 · 재고 · 상태 · 자유 속성(JSONB) |
| `orders` | 주문 헤더 · 금액 · 결제/취소 시각 |
| `order_items` | 주문 라인 · 가격/수수료율 스냅샷 |
| `rules` | 운영 기준값(룰) |
| `rule_history` | 룰 변경 이력 |
| `audit_logs` | 관리자 조치 감사 로그 |

스키마 변경은 `alembic/versions/` 의 마이그레이션 파일로 관리합니다. 컬럼 단위 문서는 `/erd` 화면이나 `GET /api/v1/meta/schema` 에서 ORM 모델 기준으로 자동 생성됩니다.

---

## 4. API 요약 (`/api/v1`)

| 영역 | 엔드포인트 |
|---|---|
| 인증 | `POST /auth/login` · `POST /auth/token` · `GET /auth/me` |
| 공급자 | `GET/POST /suppliers` · `GET/PATCH /suppliers/{id}` · `POST /suppliers/{id}/status` |
| 상품 | `GET /categories` · `GET/POST /products` · `GET/PATCH/DELETE /products/{id}` (검색·필터·정렬·페이지) |
| 주문 | `POST /orders/quote` · `POST /orders` · `GET /orders` · `GET /orders/{id}` · `POST /orders/{id}/pay` · `POST /orders/{id}/status` · `POST /orders/{id}/cancel` |
| 정산 | `GET /settlements` |
| 룰·운영 | `GET /rules` · `GET/PATCH /rules/{key}` · `GET /rules/history` · `POST /rules/{key}/rollback/{id}` · `GET /stats` · `GET /audit-logs` |
| 시스템 | `GET /health` · `GET /meta` · `GET /meta/schema` · `POST /demo/reset` |

전체 요청·응답 스키마와 오류 코드는 `/docs` (Swagger) 와 `/openapi.json` 에서 확인할 수 있습니다.

---

## 5. 폴더 구조

```
app/
  main.py            FastAPI 앱 · 라우터 등록 · 정적 페이지
  config.py          환경변수 설정
  db.py              엔진·세션 (SQLite / PostgreSQL 공용)
  models.py          ORM 모델 = DB 스키마
  schemas.py         요청·응답 스키마 (Swagger 노출)
  security.py        JWT 인증 · 역할 권한
  errors.py          공통 오류 형식
  routers/           auth · catalog · orders · admin(룰·운영) · system
  services/          rules(룰 엔진) · pricing(견적 계산) · seed(데모 데이터)
  web/               관리자 화면 · ERD · 데모 소개 (Vanilla JS)
alembic/             마이그레이션
tests/               pytest
```

## 6. 배포 구성 (이 데모)
- API: Vercel Serverless (Python · 서울 리전 `icn1`)
- DB: Supabase PostgreSQL 17 (서울 리전) · 전용 스키마 `platform` · 최소 권한 전용 DB 계정
- 연결: Supavisor 커넥션 풀러 (서버리스 환경의 연결 수 폭증 방지)

> 이 저장소는 프로젝트 제안을 위해 제작한 데모입니다. 데이터는 가상의 예시이며 공개 데모는 수시로 초기화될 수 있습니다.
