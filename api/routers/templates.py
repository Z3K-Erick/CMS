"""
Router /api/v1/templates — Gestión de plantillas editoriales del contrato cms-core-api.
Soporta UUIDv7, metadata_contract, canvas_blocks, ETag, Idempotency-Key y códigos
HTTP semánticos (200, 201, 204, 304, 404, 409, 422).
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.database import get_db
from api.models import Document, Template
from api.schemas import TemplateCreate, TemplateOut, TemplateUpdate
from api.utils import (
    SERVICE_HEADER_VALUE,
    check_idempotency,
    compute_etag,
    generate_uuid7,
    now_iso,
    save_idempotency,
    slugify,
)

router = APIRouter(prefix="/api/v1/templates", tags=["CMS Core · Templates"])


@router.get(
    "",
    response_model=List[TemplateOut],
    summary="Listar plantillas editoriales",
    responses={200: {"description": "Listado de plantillas registradas."}},
)
def list_templates(
    response: Response,
    active_only: bool = Query(default=False, description="Si es true, retorna solo plantillas activas."),
    q: Optional[str] = Query(default=None, description="Búsqueda parcial por nombre, slug o descripción."),
    if_none_match: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    stmt = select(Template).order_by(Template.created_at.desc())
    if active_only:
        stmt = stmt.where(Template.is_active.is_(True))
    rows = list(db.scalars(stmt).all())

    if q and q.strip():
        term = q.strip().lower()
        rows = [
            t
            for t in rows
            if term in t.name.lower() or term in t.slug.lower() or term in (t.description or "").lower()
        ]

    payload = [TemplateOut.model_validate(t).model_dump() for t in rows]
    etag = compute_etag(payload)
    if if_none_match and if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})

    response.headers["ETag"] = etag
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return rows


@router.post(
    "",
    response_model=TemplateOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear una plantilla editorial",
    responses={
        201: {"description": "Plantilla creada con identificador UUIDv7."},
        409: {"description": "Ya existe una plantilla con el mismo slug o conflicto de idempotencia."},
        422: {"description": "Error de validación en el contrato o los bloques."},
    },
)
def create_template(
    body: TemplateCreate,
    response: Response,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    cached = check_idempotency(db, idempotency_key, "POST", "/api/v1/templates")
    if cached:
        return cached

    slug = slugify(body.slug or body.name)
    exists = db.scalar(select(Template).where(Template.slug == slug))
    if exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe una plantilla con el slug '{slug}'.",
        )

    ts = now_iso()
    tpl = Template(
        id=generate_uuid7(),
        name=body.name.strip(),
        slug=slug,
        description=body.description.strip(),
        version=1,
        metadata_contract={k: v.model_dump() for k, v in body.metadata_contract.items()},
        canvas_blocks=[b.model_dump() for b in body.canvas_blocks],
        is_active=body.is_active,
        created_at=ts,
        updated_at=ts,
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)

    out = TemplateOut.model_validate(tpl).model_dump()
    save_idempotency(db, idempotency_key, "POST", "/api/v1/templates", status.HTTP_201_CREATED, out)

    response.headers["ETag"] = compute_etag(out)
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return tpl


@router.get(
    "/{template_id}",
    response_model=TemplateOut,
    summary="Obtener plantilla por UUIDv7",
    responses={
        200: {"description": "Detalle de la plantilla."},
        404: {"description": "Plantilla no encontrada."},
    },
)
def get_template(
    template_id: str,
    response: Response,
    if_none_match: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    tpl = db.get(Template, template_id)
    if not tpl:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La plantilla '{template_id}' no existe.",
        )

    out = TemplateOut.model_validate(tpl).model_dump()
    etag = compute_etag(out)
    if if_none_match and if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})

    response.headers["ETag"] = etag
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return tpl


@router.put(
    "/{template_id}",
    response_model=TemplateOut,
    summary="Actualizar una plantilla editorial (incrementa versión)",
    responses={
        200: {"description": "Plantilla actualizada."},
        404: {"description": "Plantilla no encontrada."},
        409: {"description": "Conflicto de slug duplicado."},
    },
)
def update_template(
    template_id: str,
    body: TemplateUpdate,
    response: Response,
    db: Session = Depends(get_db),
):
    tpl = db.get(Template, template_id)
    if not tpl:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La plantilla '{template_id}' no existe.",
        )

    if body.slug is not None:
        new_slug = slugify(body.slug)
        conflict = db.scalar(
            select(Template).where(Template.slug == new_slug, Template.id != template_id)
        )
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El slug '{new_slug}' ya pertenece a otra plantilla.",
            )
        tpl.slug = new_slug

    if body.name is not None:
        tpl.name = body.name.strip()
    if body.description is not None:
        tpl.description = body.description.strip()
    if body.metadata_contract is not None:
        tpl.metadata_contract = {k: v.model_dump() for k, v in body.metadata_contract.items()}
    if body.canvas_blocks is not None:
        tpl.canvas_blocks = [b.model_dump() for b in body.canvas_blocks]
    if body.is_active is not None:
        tpl.is_active = body.is_active

    tpl.version += 1
    tpl.updated_at = now_iso()
    db.commit()
    db.refresh(tpl)

    out = TemplateOut.model_validate(tpl).model_dump()
    response.headers["ETag"] = compute_etag(out)
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return tpl


@router.delete(
    "/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar una plantilla sin documentos asociados",
    responses={
        204: {"description": "Plantilla eliminada correctamente."},
        404: {"description": "Plantilla no encontrada."},
        409: {"description": "No se puede eliminar porque existen documentos vinculados."},
    },
)
def delete_template(
    template_id: str,
    db: Session = Depends(get_db),
):
    tpl = db.get(Template, template_id)
    if not tpl:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La plantilla '{template_id}' no existe.",
        )

    linked_docs = db.scalar(
        select(func.count()).select_from(Document).where(Document.template_id == template_id)
    ) or 0
    if linked_docs > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"No es posible eliminar la plantilla '{template_id}' porque tiene "
                f"{linked_docs} documento(s) asociado(s)."
            ),
        )

    db.delete(tpl)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
