"""Endpoint de salud (/health) para zero-downtime deploy y monitoreo en PaaS."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from api.config import settings
from api.database import check_db_connection, get_db
from api.schemas import HealthResponse
from api.utils import SERVICE_HEADER_VALUE, now_iso

router = APIRouter(tags=["Salud y Operación"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Verificar salud del servicio y conexión a BD",
    responses={
        200: {"description": "Servicio saludable y base de datos conectada."},
        503: {"description": "Servicio degradado: sin conexión a base de datos."},
    },
)
def health_check(response: Response, db: Session = Depends(get_db)):
    """
    Endpoint de sondeo (liveness/readiness) utilizado por plataformas PaaS
    (Render, Railway, Docker HEALTHCHECK) para despliegues sin tiempo de inactividad.
    """
    db_ok = check_db_connection(db)
    payload = HealthResponse(
        status="ok" if db_ok else "degraded",
        service=settings.service_name,
        version=settings.service_version,
        environment=settings.app_env,
        database="connected" if db_ok else "disconnected",
        timestamp=now_iso(),
    )
    if not db_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(),
            headers={"X-CMS-Service": SERVICE_HEADER_VALUE},
        )
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return payload
