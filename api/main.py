"""
Punto de entrada principal de la aplicación FastAPI (api.main:app).
Incluye:
- Contrato cms-core-api (/api/v1/templates, /api/v1/documents)
- Sonda de salud (/health)
- Compatibilidad completa con el panel DevBlog (/proyectos, /ideas, /configuracion, telemetría)
- CORS estricto basado en ALLOWED_ORIGINS
- Manejo seguro de errores sin fuga de stack traces ni rutas internas en producción
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.config import settings
from api.database import Base, SessionLocal, engine
from api.routers import blog, documents, health, templates
from api.seed import seed_initial_data
from api.utils import SERVICE_HEADER_VALUE

logger = logging.getLogger("cms_core_api")

OPENAPI_TAGS = [
    {
        "name": "Salud y Operación",
        "description": "Verificación de disponibilidad del servicio y conectividad de base de datos.",
    },
    {
        "name": "CMS Core · Templates",
        "description": (
            "Contrato `cms-core-api` para definir plantillas editoriales con `UUIDv7`, "
            "`metadata_contract`, `canvas_blocks` e idempotencia."
        ),
    },
    {
        "name": "CMS Core · Documents",
        "description": (
            "Contrato `cms-core-api` para gestionar documentos con flujo "
            "`BORRADOR -> EN_REVISION -> PUBLICADO -> ARCHIVADO`, `frozen_template` "
            "y publicación asíncrona (`202 Accepted`)."
        ),
    },
    {
        "name": "Proyectos y Publicaciones",
        "description": "Recursos de publicaciones y proyectos consumidos por el panel DevBlog.",
    },
    {
        "name": "Telemetría y Métricas",
        "description": "Registro de vistas, likes y resumen analítico.",
    },
    {
        "name": "Ideas",
        "description": "Borradores rápidos e ideas editoriales.",
    },
    {
        "name": "Perfil y Configuración",
        "description": "Perfil del autor, tecnologías y proyectos destacados.",
    },
    {
        "name": "Exportación Pública",
        "description": "Snapshot JSON de contenido publicado para sitios estáticos.",
    },
]


def init_db() -> None:
    """Crea tablas si no existen (en desarrollo/test) y ejecuta seed idempotente."""
    if not settings.is_production:
        Base.metadata.create_all(bind=engine)
    if settings.auto_seed:
        db = SessionLocal()
        try:
            seed_initial_data(db)
        except Exception:
            logger.exception("No se pudo ejecutar el seed inicial de base de datos.")
        finally:
            db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="{EG} DevBlog — cms-core-api (FastAPI REST Nivel 2)",
        description=(
            "API REST de producción alineada al contrato **cms-core-api** (Nivel 2 RMM) "
            "con persistencia en PostgreSQL + SQLAlchemy + Alembic, identificadores `UUIDv7`, "
            "`metadata_contract`, `canvas_blocks`, `frozen_template`, cabecera `Idempotency-Key` "
            "y compatibilidad completa con el panel estático de {EG} DevBlog."
        ),
        version=settings.service_version,
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["ETag", "Location", "X-CMS-Service", "X-Idempotent-Replay"],
    )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError):
        errores = []
        for err in exc.errors():
            campo = " -> ".join(str(loc) for loc in err.get("loc", []) if loc != "body")
            msg = err.get("msg", "Valor inválido")
            tipo = err.get("type", "")
            if "string_too_short" in tipo:
                msg = f"El campo '{campo}' es demasiado corto."
            elif "missing" in tipo:
                msg = f"El campo '{campo}' es obligatorio."
            elif "literal_error" in tipo or "enum" in tipo:
                msg = f"El campo '{campo}' tiene un valor no permitido."
            errores.append({"campo": campo, "mensaje": msg})
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": "Error de validación en los datos enviados.",
                "errores": errores,
            },
            headers={"X-CMS-Service": SERVICE_HEADER_VALUE},
        )

    @application.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers={"X-CMS-Service": SERVICE_HEADER_VALUE, **(exc.headers or {})},
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        # Nunca filtrar stack traces ni rutas internas al cliente en producción.
        logger.exception("Error no controlado procesando petición: %s", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "detail": "Error interno del servidor. Intenta nuevamente más tarde.",
            },
            headers={"X-CMS-Service": SERVICE_HEADER_VALUE},
        )

    application.include_router(health.router)
    application.include_router(templates.router)
    application.include_router(documents.router)
    application.include_router(blog.router)

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("api.main:app", host="0.0.0.0", port=settings.port, reload=not settings.is_production)
