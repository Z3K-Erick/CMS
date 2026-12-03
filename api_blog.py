"""
Módulo de compatibilidad hacia atrás.
La implementación modular reside en el paquete `api/` (`api.main:app`).
"""

from __future__ import annotations

from api.config import settings
from api.main import app, create_app, init_db

__all__ = ["app", "create_app", "init_db", "settings"]

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("api.main:app", host="0.0.0.0", port=settings.port, reload=not settings.is_production)
