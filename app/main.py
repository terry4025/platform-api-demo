"""FastAPI 애플리케이션 진입점."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .config import get_settings
from .db import SessionLocal
from .errors import register_error_handlers
from .routers import admin, auth, catalog, orders, system
from .schemas import ErrorResponse
from .services.seed import init_database

log = logging.getLogger("platform_api")
WEB = Path(__file__).parent / "web"

DESCRIPTION = """
플랫폼용 **DB + REST API 서버** 데모입니다. (공급자 → 상품 → 주문 → 정산 흐름 + 운영 기준값(룰) 관리)

### 바로 써보기
1. 오른쪽 위 **Authorize** → username `admin@demo.kr` / password `demo1234`
2. `PATCH /api/v1/rules/commission.default_rate` 로 수수료율을 바꾸고
3. `POST /api/v1/orders/quote` 를 다시 호출하면 수수료·정산액이 **즉시** 달라집니다.

### 공통 규칙
- **인증**: `Authorization: Bearer <JWT>` (조회 API는 공개, 변경 API는 권한 필요)
- **오류 형식**: `{"error": {"code", "message", "details"}}` — 프론트는 `code` 로 분기합니다
- **페이지네이션**: `?page=1&size=20` → `{"items", "total", "page", "size", "pages"}`
- **금액**: 원 단위 정수 · **시간**: ISO 8601 (UTC)

### 데모 계정 (비밀번호 공통 `demo1234`)
| 계정 | 권한 |
|---|---|
| admin@demo.kr | 관리자 (데모 초기화 포함 전체) |
| ops@demo.kr | 운영자 (룰·공급자·배송·정산) |
| supplier@demo.kr | 공급자 (본인 상품만 수정) |
| customer@demo.kr | 고객 (주문·본인 주문 조회) |

관리자 화면: [/admin](/admin) · DB 스키마(ERD): [/erd](/erd)
"""

TAGS = [
    {"name": "인증", "description": "JWT 로그인·내 정보"},
    {"name": "공급자·상품", "description": "공급자 입점·승인, 카테고리, 상품 CRUD·검색"},
    {"name": "주문·정산", "description": "견적 계산, 주문 생성·결제·배송·취소/환불, 공급자별 정산"},
    {"name": "룰(기준값)·운영", "description": "비개발자가 수정하는 운영 기준값, 변경 이력·되돌리기, 대시보드 지표, 감사 로그"},
    {"name": "시스템", "description": "헬스 체크, 메타 정보, 스키마 문서, 데모 초기화"},
]


@asynccontextmanager
async def lifespan(_: FastAPI):
    if get_settings().auto_seed:
        try:
            with SessionLocal() as db:
                if init_database(db):
                    log.info("demo data seeded")
        except Exception:  # pragma: no cover - 운영 DB 장애 시에도 앱은 기동
            log.exception("database init failed")
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="플랫폼 DB · REST API 서버 (데모)",
        version=settings.app_version,
        description=DESCRIPTION,
        openapi_tags=TAGS,
        lifespan=lifespan,
        responses={
            401: {"model": ErrorResponse, "description": "인증 필요"},
            403: {"model": ErrorResponse, "description": "권한 없음"},
            404: {"model": ErrorResponse, "description": "대상 없음"},
            409: {"model": ErrorResponse, "description": "상태 충돌"},
            422: {"model": ErrorResponse, "description": "검증 실패"},
        },
        swagger_ui_parameters={"persistAuthorization": True, "docExpansion": "list", "defaultModelsExpandDepth": 0, "tryItOutEnabled": True, "displayRequestDuration": True},
    )
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    register_error_handlers(app)

    for r in (auth.router, catalog.router, orders.router, admin.router, system.router):
        app.include_router(r, prefix="/api/v1")

    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def landing():
        return FileResponse(WEB / "index.html")

    @app.get("/admin", include_in_schema=False)
    def admin_page():
        return FileResponse(WEB / "admin.html")

    @app.get("/erd", include_in_schema=False)
    def erd_page():
        return FileResponse(WEB / "erd.html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return RedirectResponse("/assets/favicon.svg")

    return app


app = create_app()
