"""
Configuración centralizada por variables de entorno para cms-core-api.
Sin secretos hardcodeados; compatible con Render, Railway y ejecución local.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List


def _parse_origins(raw: str) -> List[str]:
    origins = [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
    return [o for o in origins if o != "*"]


def normalize_database_url(url: str) -> str:
    """Normaliza URLs postgres:// o postgresql:// al driver psycopg v3."""
    clean = url.strip()
    if clean.startswith("postgres://"):
        return "postgresql+psycopg://" + clean[len("postgres://") :]
    if clean.startswith("postgresql://"):
        return "postgresql+psycopg://" + clean[len("postgresql://") :]
    return clean


@dataclass(frozen=True)
class Settings:
    app_env: str
    debug: bool
    port: int
    service_name: str
    service_version: str
    database_url: str
    db_pool_size: int
    db_max_overflow: int
    db_pool_recycle: int
    allowed_origins: List[str]
    auto_seed: bool

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


def load_settings() -> Settings:
    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    debug = os.environ.get("DEBUG", "false").strip().lower() in ("1", "true", "yes")
    port = int(os.environ.get("PORT", "8001"))

    raw_db_url = os.environ.get("DATABASE_URL", "").strip()
    if not raw_db_url:
        if app_env == "production":
            raise RuntimeError(
                "DATABASE_URL es obligatorio en producción y debe apuntar a PostgreSQL."
            )
        legacy_sqlite = os.environ.get("DEVBLOG_DB_PATH", "").strip()
        if legacy_sqlite:
            raw_db_url = f"sqlite:///{legacy_sqlite}"
        else:
            raw_db_url = "sqlite:///./blog.db"

    database_url = normalize_database_url(raw_db_url)
    if app_env == "production" and database_url.startswith("sqlite"):
        raise RuntimeError(
            "SQLite no está permitido en producción (APP_ENV=production). Configura PostgreSQL en DATABASE_URL."
        )

    raw_origins = os.environ.get(
        "ALLOWED_ORIGINS",
        "http://127.0.0.1:8080,http://localhost:8080,http://127.0.0.1:5500,http://localhost:5500",
    )
    allowed_origins = _parse_origins(raw_origins)

    return Settings(
        app_env=app_env,
        debug=debug and app_env != "production",
        port=port,
        service_name=os.environ.get("CMS_SERVICE_NAME", "cms-core-api"),
        service_version=os.environ.get("CMS_SERVICE_VERSION", "2.0.0"),
        database_url=database_url,
        db_pool_size=int(os.environ.get("DB_POOL_SIZE", "5")),
        db_max_overflow=int(os.environ.get("DB_MAX_OVERFLOW", "10")),
        db_pool_recycle=int(os.environ.get("DB_POOL_RECYCLE", "1800")),
        allowed_origins=allowed_origins,
        auto_seed=os.environ.get("AUTO_SEED", "true").strip().lower() in ("1", "true", "yes"),
    )


settings = load_settings()
