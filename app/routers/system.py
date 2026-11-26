from __future__ import annotations

import time

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import Base, get_db
from ..models import Rule, User
from ..security import require_admin
from ..services.seed import reset_database, seed

router = APIRouter(tags=["시스템"])


@router.get("/health", summary="헬스 체크")
def health(db: Session = Depends(get_db)):
    started = time.perf_counter()
    db.execute(text("select 1"))
    return {"status": "ok", "db_latency_ms": round((time.perf_counter() - started) * 1000, 1)}


@router.get("/meta", summary="서비스 메타 정보 (엔드포인트·테이블·DB 엔진)")
def meta(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    bind = db.get_bind()
    started = time.perf_counter()
    if bind.dialect.name == "postgresql":
        server = db.execute(text("select current_setting('server_version')")).scalar() or ""
        engine_label = f"PostgreSQL {server.split(' ')[0]}"
    else:
        server = db.execute(text("select sqlite_version()")).scalar() or ""
        engine_label = f"SQLite {server}"
    latency = round((time.perf_counter() - started) * 1000, 1)
    host = bind.url.host or ""
    provider = "Supabase · 서울 리전" if "supabase" in host else ("로컬 파일" if bind.dialect.name == "sqlite" else host)
    paths = request.app.openapi().get("paths", {})
    method_count = sum(1 for p, ops in paths.items() if p.startswith("/api/") for m in ops if m in ("get", "post", "put", "patch", "delete"))
    return {
        "app": settings.app_name,
        "version": settings.app_version,
        "database": {"engine": engine_label, "dialect": bind.dialect.name, "provider": provider, "latency_ms": latency},
        "counts": {
            "endpoints": method_count,
            "tables": len(Base.metadata.tables),
            "rules": db.query(Rule).count(),
        },
        "links": {"docs": "/docs", "redoc": "/redoc", "openapi": "/openapi.json", "admin": "/admin", "erd": "/erd", "github": settings.github_url},
    }


def _type_label(t) -> str:
    name = t.__class__.__name__
    if name == "String":
        return f"VARCHAR({t.length})" if getattr(t, "length", None) else "VARCHAR"
    return {
        "Integer": "INTEGER",
        "Text": "TEXT",
        "DateTime": "TIMESTAMPTZ",
        "Float": "NUMERIC",
        "JSON": "JSONB",
        "Variant": "JSONB",
        "Boolean": "BOOLEAN",
    }.get(name, name.upper())


def _mermaid(tables: list[dict]) -> str:
    lines = ["erDiagram"]
    rels: list[str] = []
    for t in tables:
        lines.append(f"    {t['name']} {{")
        for c in t["columns"]:
            ctype = c["type"].split("(")[0].replace(" ", "_")
            key = " PK" if c["primary_key"] else (" FK" if c["foreign_key"] else "")
            lines.append(f"        {ctype} {c['name']}{key}")
        lines.append("    }")
        for c in t["columns"]:
            if c["foreign_key"]:
                target = c["foreign_key"].split(".")[0]
                rels.append(f'    {target} ||--o{{ {t["name"]} : "{c["name"]}"')
    return "\n".join(lines + rels)


@router.get("/meta/schema", summary="DB 스키마 문서 (ORM 모델에서 자동 생성)")
def schema_doc():
    """코드의 ORM 모델에서 직접 생성하므로 문서와 실제 DB 구조가 어긋나지 않습니다. `mermaid` 필드는 ERD 다이어그램 원본입니다."""
    tables = []
    for table in Base.metadata.sorted_tables:
        cols = []
        for c in table.columns:
            fk = next(iter(c.foreign_keys), None)
            cols.append(
                {
                    "name": c.name,
                    "type": _type_label(c.type),
                    "nullable": bool(c.nullable),
                    "primary_key": bool(c.primary_key),
                    "foreign_key": f"{fk.column.table.name}.{fk.column.name}" if fk is not None else None,
                    "index": bool(c.index) or bool(c.unique),
                    "comment": None,
                }
            )
        tables.append({"name": table.name, "doc": (table.info or {}).get("doc"), "columns": cols})
    return {"tables": tables, "mermaid": _mermaid(tables)}


@router.post("/demo/reset", summary="데모 데이터 초기화 (관리자)")
def demo_reset(db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """모든 테이블을 다시 만들고 데모 데이터를 넣습니다. 룰도 기본값으로 돌아갑니다."""
    bind = db.get_bind()
    reset_database(db)
    from ..db import SessionLocal

    with SessionLocal(bind=bind) as fresh:
        seed(fresh)
        fresh.commit()
        rules = fresh.scalars(select(Rule)).all()
    return {"status": "reset", "rules": len(rules), "by": user.email}
