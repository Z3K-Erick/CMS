"""
Capa de conexión a base de datos con SQLAlchemy 2.0 y connection pooling.
Soporta PostgreSQL (psycopg v3) en producción y SQLite únicamente en desarrollo/pruebas locales.
"""

from __future__ import annotations

from typing import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from api.config import Settings, settings


class Base(DeclarativeBase):
    """Base declarativa de todos los modelos ORM del CMS."""


def build_engine(cfg: Settings = settings) -> Engine:
    url = cfg.database_url
    if url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
        if ":memory:" in url:
            return create_engine(
                url,
                connect_args=connect_args,
                poolclass=StaticPool,
                future=True,
            )
        return create_engine(url, connect_args=connect_args, future=True)

    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=cfg.db_pool_size,
        max_overflow=cfg.db_max_overflow,
        pool_recycle=cfg.db_pool_recycle,
        future=True,
    )


engine = build_engine(settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """Dependencia FastAPI que entrega una sesión transaccional por petición."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db_connection(db: Session) -> bool:
    """Verifica conectividad activa con la base de datos para GET /health."""
    try:
        db.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
