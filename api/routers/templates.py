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
from api.schemas import (
    DocumentStatus,
    TemplateCreate,
    TemplateDeleteOut,
    TemplateOut,
    TemplateUpdate,
)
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
    target_type: Optional[str] = Query(default=None, description="Filtrar por target_type (DEV_BLOG, LANDING_CV)."),
    active_only: bool = Query(default=False, description="Si es true, retorna solo plantillas activas."),
    q: Optional[str] = Query(default=None, description="Búsqueda parcial por nombre, slug o descripción."),
    if_none_match: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    stmt = select(Template).order_by(Template.created_at.desc())
    if active_only:
        stmt = stmt.where(Template.is_active.is_(True))
    if target_type and target_type.strip():
        stmt = stmt.where(Template.target_type == target_type.strip())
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
    clean_name = body.name.strip()
    exists = db.scalar(
        select(Template).where((Template.slug == slug) | (Template.name == clean_name))
    )
    if exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe una plantilla con el nombre '{clean_name}' o slug '{slug}'.",
        )

    has_default = db.scalar(select(func.count()).select_from(Template).where(Template.is_default.is_(True))) or 0
    will_be_default = body.is_default or has_default == 0
    if will_be_default:
        for other in db.scalars(select(Template).where(Template.is_default.is_(True))).all():
            other.is_default = False

    ts = now_iso()
    tpl = Template(
        id=generate_uuid7(),
        name=clean_name,
        slug=slug,
        description=body.description.strip(),
        target_type=body.target_type,
        is_default=will_be_default,
        allow_published_edit=body.allow_published_edit,
        version=1,
        metadata_contract={k: v.model_dump() for k, v in body.metadata_contract.items()},
        layout_structure=body.layout_structure or {},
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
        409: {"description": "Conflicto de slug duplicado o intento de mutar atributo inmutable."},
        422: {"description": "No se puede desactivar is_default en la única plantilla por defecto."},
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

    if body.target_type is not None and body.target_type != tpl.target_type:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El atributo 'target_type' es inmutable tras la creación de la plantilla.",
        )
    if body.allow_published_edit is not None and body.allow_published_edit != tpl.allow_published_edit:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El atributo 'allow_published_edit' es inmutable tras la creación de la plantilla.",
        )
    if body.is_default is False and tpl.is_default:
        other_default = db.scalar(
            select(func.count())
            .select_from(Template)
            .where(Template.is_default.is_(True), Template.id != template_id)
        ) or 0
        if other_default == 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="No se puede establecer is_default=false en la única plantilla por defecto activa.",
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
    if body.layout_structure is not None:
        tpl.layout_structure = body.layout_structure
    if body.canvas_blocks is not None:
        tpl.canvas_blocks = [b.model_dump() for b in body.canvas_blocks]
    if body.is_active is not None:
        tpl.is_active = body.is_active
    if body.is_default is True and not tpl.is_default:
        for other in db.scalars(
            select(Template).where(Template.is_default.is_(True), Template.id != template_id)
        ).all():
            other.is_default = False
        tpl.is_default = True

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
    response_model=TemplateDeleteOut,
    status_code=status.HTTP_200_OK,
    summary="Eliminar plantilla con reasignación híbrida (invariante: nunca la última ni sin is_default)",
    responses={
        200: {"description": "Plantilla eliminada y documentos en borrador/revisión reasignados."},
        404: {"description": "Plantilla no encontrada."},
        409: {"description": "No se puede eliminar la última plantilla existente en el sistema."},
        422: {"description": "El fallback_template_id especificado no existe o es inválido."},
    },
)
def delete_template(
    template_id: str,
    response: Response,
    fallback_template_id: Optional[str] = Query(
        default=None,
        description="UUIDv7 opcional de la plantilla receptora para documentos en BORRADOR/EN_REVISION.",
    ),
    db: Session = Depends(get_db),
):
    tpl = db.get(Template, template_id)
    if not tpl:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La plantilla '{template_id}' no existe.",
        )

    total_templates = db.scalar(select(func.count()).select_from(Template)) or 0
    if total_templates <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Invariante de existencia mínima: no se puede eliminar la última plantilla del sistema.",
        )

    fallback_tpl: Optional[Template] = None
    if fallback_template_id is not None:
        if fallback_template_id == template_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="fallback_template_id no puede ser igual a la plantilla que se está eliminando.",
            )
        fallback_tpl = db.get(Template, fallback_template_id)
        if not fallback_tpl:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"La plantilla fallback '{fallback_template_id}' no existe.",
            )
    else:
        if tpl.is_default:
            fallback_tpl = db.scalar(
                select(Template)
                .where(Template.id != template_id)
                .order_by(Template.created_at.desc())
            )
        else:
            fallback_tpl = db.scalar(
                select(Template)
                .where(Template.id != template_id, Template.is_default.is_(True))
            ) or db.scalar(
                select(Template)
                .where(Template.id != template_id)
                .order_by(Template.created_at.desc())
            )

    assert fallback_tpl is not None

    if tpl.is_default:
        tpl.is_default = False
        fallback_tpl.is_default = True

    linked_docs = list(db.scalars(select(Document).where(Document.template_id == template_id)).all())
    reassigned_drafts_count = 0
    ts = now_iso()
    for doc in linked_docs:
        doc.template_id = fallback_tpl.id
        if doc.status in (DocumentStatus.BORRADOR.value, DocumentStatus.EN_REVISION.value):
            reassigned_drafts_count += 1
            doc.updated_at = ts

    db.flush()
    db.expire(tpl, ["documents"])
    db.delete(tpl)
    db.commit()

    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return TemplateDeleteOut(
        deleted_template_id=template_id,
        reassigned_drafts_count=reassigned_drafts_count,
        active_fallback_template_id=fallback_tpl.id,
    )
