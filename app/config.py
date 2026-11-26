"""애플리케이션 설정. 모든 값은 환경변수(.env)로 덮어쓸 수 있습니다."""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Platform API Demo"
    app_version: str = "1.0.0"
    database_url: str = ""
    jwt_secret: str = "dev-only-change-me-in-production"
    jwt_expire_minutes: int = 720
    auto_seed: bool = True
    github_url: str = "https://github.com/terry4025/platform-api-demo"

    @property
    def resolved_database_url(self) -> str:
        url = self.database_url.strip()
        if url:
            if url.startswith("postgres://"):
                return "postgresql+psycopg://" + url[len("postgres://"):]
            if url.startswith("postgresql://"):
                return "postgresql+psycopg://" + url[len("postgresql://"):]
            return url
        if os.environ.get("VERCEL"):
            return "sqlite:////tmp/platform_demo.db"
        return "sqlite:///./platform_demo.db"


@lru_cache
def get_settings() -> Settings:
    return Settings()
