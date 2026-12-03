"""
Router /api/v1/documents — Ciclo de vida editorial del contrato cms-core-api.
- Estados: BORRADOR -> EN_REVISION -> PUBLICADO -> ARCHIVADO
- Identificadores UUIDv7
- Congelación de plantilla en frozen_template al crear el documento
- Validación de metadata_values contra metadata_contract (422)
- Cabecera Idempotency-Key
- Códigos HTTP semánticos: 200, 201, 202, 204, 304, 404, 409, 422
"""

from __future__ import annotations

import copy
import json
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.database import SessionLocal, get_db
from api.models import Configuracion, Document, Publicacion, Template
from api.schemas import (
    ALLOWED_STATUS_TRANSITIONS,
    DocumentAsyncAccepted,
    DocumentCreate,
    DocumentOut,
    DocumentPublishRequest,
    DocumentStatus,
    DocumentTransitionRequest,
    DocumentUpdate,
    MetricSnapshot,
    ReviewReportIn,
    ReviewReportOut,
    SubmitReviewRequest,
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

router = APIRouter(prefix="/api/v1/documents", tags=["CMS Core · Documents"])


def _matches_contract_type(value: Any, expected_type: str) -> bool:
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "object":
        return isinstance(value, dict)
    return True


def _validate_metadata_against_contract(
    metadata_values: Dict[str, Any],
    metadata_contract: Dict[str, Any],
) -> Dict[str, Any]:
    """Valida y completa valores por defecto según el metadata_contract."""
    result = dict(metadata_values or {})
    errors: List[Dict[str, str]] = []

    for field_name, spec in (metadata_contract or {}).items():
        required = bool(spec.get("required", False))
        expected_type = spec.get("type", "string")
        default_val = spec.get("default")

        if field_name not in result or result[field_name] is None:
            if default_val is not None:
                result[field_name] = copy.deepcopy(default_val)
            elif required:
                errors.append(
                    {
                        "campo": f"metadata_values.{field_name}",
                        "mensaje": f"El metadato '{field_name}' es obligatorio según el contrato.",
                    }
                )
            continue

        if not _matches_contract_type(result[field_name], expected_type):
            errors.append(
                {
                    "campo": f"metadata_values.{field_name}",
                    "mensaje": f"El metadato '{field_name}' debe ser de tipo '{expected_type}'.",
                }
            )

    if errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "mensaje": "Los metadatos no cumplen el metadata_contract de la plantilla.",
                "errores": errors,
            },
        )
    return result


def _build_frozen_template(tpl: Template, ts: str) -> Dict[str, Any]:
    return {
        "template_id": tpl.id,
        "name": tpl.name,
        "slug": tpl.slug,
        "version": tpl.version,
        "allow_published_edit": bool(tpl.allow_published_edit),
        "metadata_contract": copy.deepcopy(tpl.metadata_contract or {}),
        "layout_structure": copy.deepcopy(tpl.layout_structure or {}),
        "canvas_blocks": copy.deepcopy(tpl.canvas_blocks or []),
        "frozen_at": ts,
    }


def _review_report_key(document_id: str) -> str:
    return f"review:{document_id}"


def _load_review_report(db: Session, document_id: str) -> Optional[Dict[str, Any]]:
    row = db.get(Configuracion, _review_report_key(document_id))
    if not row:
        return None
    try:
        return json.loads(row.valor_json)
    except Exception:
        return None


def _save_review_report(db: Session, document_id: str, report: Dict[str, Any]) -> None:
    key = _review_report_key(document_id)
    serialized = json.dumps(report, ensure_ascii=False)
    ts = now_iso()
    row = db.get(Configuracion, key)
    if row:
        row.valor_json = serialized
        row.updated_at = ts
    else:
        db.add(Configuracion(clave=key, valor_json=serialized, updated_at=ts))


def _has_review_warnings(report: Optional[Dict[str, Any]]) -> bool:
    if not report:
        return False
    findings = report.get("findings") or []
    for item in findings:
        severity = str((item or {}).get("severity", "warning")).lower() if isinstance(item, dict) else "warning"
        if severity != "info":
            return True
    return False


def _publish_document_background(document_id: str) -> None:
    """Completa la publicación asíncrona en segundo plano (usado por 202 Accepted)."""
    db = SessionLocal()
    try:
        doc = db.get(Document, document_id)
        if not doc:
            return
        if doc.status == DocumentStatus.EN_REVISION.value:
            ts = now_iso()
            doc.status = DocumentStatus.PUBLICADO.value
            doc.published_at = ts
            doc.updated_at = ts
            doc.version += 1
            db.commit()
    finally:
        db.close()


@router.get(
    "",
    response_model=List[DocumentOut],
    summary="Listar documentos editoriales",
    responses={200: {"description": "Listado de documentos filtrados."}},
)
def list_documents(
    response: Response,
    doc_status: Optional[DocumentStatus] = Query(
        default=None,
        alias="status",
        description="Filtrar por estado editorial (BORRADOR, EN_REVISION, PUBLICADO, ARCHIVADO).",
    ),
    template_id: Optional[str] = Query(default=None, description="Filtrar por UUIDv7 de plantilla."),
    q: Optional[str] = Query(default=None, description="Texto a buscar en título, slug o autor."),
    if_none_match: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    stmt = select(Document).order_by(Document.created_at.desc())
    if doc_status is not None:
        stmt = stmt.where(Document.status == doc_status.value)
    if template_id:
        stmt = stmt.where(Document.template_id == template_id)

    rows = list(db.scalars(stmt).all())
    if q and q.strip():
        term = q.strip().lower()
        rows = [
            d
            for d in rows
            if term in d.title.lower() or term in d.slug.lower() or term in d.author.lower()
        ]

    payload = [DocumentOut.model_validate(d).model_dump(mode="json") for d in rows]
    etag = compute_etag(payload)
    if if_none_match and if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})

    response.headers["ETag"] = etag
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return rows


@router.post(
    "",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear documento en estado BORRADOR congelando su plantilla",
    responses={
        201: {"description": "Documento creado con UUIDv7 y frozen_template."},
        404: {"description": "La plantilla indicada no existe."},
        409: {"description": "Slug duplicado, plantilla inactiva o conflicto de idempotencia."},
        422: {"description": "Incumplimiento del metadata_contract o esquema inválido."},
    },
)
def create_document(
    body: DocumentCreate,
    response: Response,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    cached = check_idempotency(db, idempotency_key, "POST", "/api/v1/documents")
    if cached:
        return cached

    tpl = db.get(Template, body.template_id)
    if not tpl:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"La plantilla '{body.template_id}' no existe.",
        )
    if tpl.target_type != body.content_type:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"El content_type '{body.content_type}' no coincide con el target_type "
                f"'{tpl.target_type}' de la plantilla."
            ),
        )
    if not tpl.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"La plantilla '{body.template_id}' está inactiva y no admite nuevos documentos.",
        )

    slug = slugify(body.slug or body.title)
    if db.scalar(select(Document).where(Document.slug == slug)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe un documento con el slug '{slug}'.",
        )

    validated_metadata = _validate_metadata_against_contract(
        body.metadata_values, tpl.metadata_contract or {}
    )
    ts = now_iso()

    frozen_snapshot = _build_frozen_template(tpl, ts)

    canvas_blocks = (
        [b.model_dump() for b in body.canvas_blocks]
        if body.canvas_blocks is not None
        else copy.deepcopy(tpl.canvas_blocks or [])
    )

    doc = Document(
        id=generate_uuid7(),
        template_id=tpl.id,
        title=body.title.strip(),
        slug=slug,
        content_type=body.content_type,
        status=DocumentStatus.BORRADOR.value,
        metadata_values=validated_metadata,
        canvas_blocks=canvas_blocks,
        style_config=copy.deepcopy(body.style_config) if body.style_config is not None else None,
        frozen_template=frozen_snapshot,
        author=body.author.strip(),
        version=1,
        published_at=None,
        created_at=ts,
        updated_at=ts,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    out = DocumentOut.model_validate(doc).model_dump(mode="json")
    save_idempotency(db, idempotency_key, "POST", "/api/v1/documents", status.HTTP_201_CREATED, out)

    response.headers["ETag"] = compute_etag(out)
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return doc


@router.get(
    "/{document_id}",
    response_model=DocumentOut,
    summary="Obtener documento por UUIDv7",
    responses={
        200: {"description": "Documento encontrado."},
        404: {"description": "Documento no encontrado."},
    },
)
def get_document(
    document_id: str,
    response: Response,
    if_none_match: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El documento '{document_id}' no existe.",
        )

    out = DocumentOut.model_validate(doc).model_dump(mode="json")
    etag = compute_etag(out)
    if if_none_match and if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})

    response.headers["ETag"] = etag
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return doc


@router.put(
    "/{document_id}",
    response_model=DocumentOut,
    summary="Actualizar contenido y metadatos de un documento editable",
    responses={
        200: {"description": "Documento actualizado."},
        404: {"description": "Documento no encontrado."},
        409: {"description": "Documento inmutable en estado PUBLICADO/ARCHIVADO o slug duplicado."},
        422: {"description": "Metadatos incompatibles con frozen_template.metadata_contract."},
    },
)
def update_document(
    document_id: str,
    body: DocumentUpdate,
    response: Response,
    db: Session = Depends(get_db),
):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El documento '{document_id}' no existe.",
        )

    if doc.status == DocumentStatus.ARCHIVADO.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El documento está en estado 'ARCHIVADO' y es completamente inmutable.",
        )

    recompilation_triggered = False
    if doc.status == DocumentStatus.PUBLICADO.value:
        allow_published_edit = bool((doc.frozen_template or {}).get("allow_published_edit", False))
        if not allow_published_edit:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "El documento está en estado 'PUBLICADO' y su plantilla congelada tiene "
                    "allow_published_edit=false."
                ),
            )
        recompilation_triggered = True

    if body.slug is not None:
        new_slug = slugify(body.slug)
        conflict = db.scalar(
            select(Document).where(Document.slug == new_slug, Document.id != document_id)
        )
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El slug '{new_slug}' ya pertenece a otro documento.",
            )
        doc.slug = new_slug

    if body.title is not None:
        doc.title = body.title.strip()
    if body.author is not None:
        doc.author = body.author.strip()
    if body.metadata_values is not None:
        contract = (doc.frozen_template or {}).get("metadata_contract", {})
        doc.metadata_values = _validate_metadata_against_contract(body.metadata_values, contract)
    elif doc.status == DocumentStatus.PUBLICADO.value:
        contract = (doc.frozen_template or {}).get("metadata_contract", {})
        doc.metadata_values = _validate_metadata_against_contract(doc.metadata_values or {}, contract)

    if body.canvas_blocks is not None:
        doc.canvas_blocks = [b.model_dump() for b in body.canvas_blocks]
    if body.style_config is not None:
        doc.style_config = copy.deepcopy(body.style_config)

    if doc.status == DocumentStatus.EN_REVISION.value:
        doc.status = DocumentStatus.BORRADOR.value

    doc.version += 1
    doc.updated_at = now_iso()
    db.commit()
    db.refresh(doc)

    out_model = DocumentOut.model_validate(doc)
    out_model.recompilation_triggered = recompilation_triggered
    out = out_model.model_dump(mode="json")
    response.headers["ETag"] = compute_etag(out)
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return out_model


@router.post(
    "/{document_id}/transition",
    response_model=DocumentOut,
    summary="Transicionar estado editorial (BORRADOR -> EN_REVISION -> PUBLICADO -> ARCHIVADO)",
    responses={
        200: {"description": "Transición aplicada correctamente."},
        404: {"description": "Documento no encontrado."},
        409: {"description": "Transición de estado no permitida."},
    },
)
def transition_document_status(
    document_id: str,
    body: DocumentTransitionRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El documento '{document_id}' no existe.",
        )

    current = DocumentStatus(doc.status)
    target = body.target_status
    allowed = ALLOWED_STATUS_TRANSITIONS.get(current, set())

    if target not in allowed:
        allowed_names = sorted(s.value for s in allowed)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Transición inválida de '{current.value}' a '{target.value}'. "
                f"Estados permitidos desde '{current.value}': {allowed_names}."
            ),
        )

    ts = now_iso()
    doc.status = target.value
    if target == DocumentStatus.PUBLICADO:
        doc.published_at = ts
    doc.version += 1
    doc.updated_at = ts
    db.commit()
    db.refresh(doc)

    out = DocumentOut.model_validate(doc).model_dump(mode="json")
    response.headers["ETag"] = compute_etag(out)
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return doc


@router.post(
    "/{document_id}/publish-async",
    response_model=DocumentAsyncAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Encolar publicación asíncrona del documento (HTTP 202 Accepted)",
    responses={
        202: {"description": "Publicación aceptada para procesamiento asíncrono."},
        404: {"description": "Documento no encontrado."},
        409: {"description": "El documento debe estar en estado EN_REVISION para publicarse."},
    },
)
def publish_document_async(
    document_id: str,
    background_tasks: BackgroundTasks,
    response: Response,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    path = f"/api/v1/documents/{document_id}/publish-async"
    cached = check_idempotency(db, idempotency_key, "POST", path)
    if cached:
        return cached

    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El documento '{document_id}' no existe.",
        )
    if doc.status != DocumentStatus.EN_REVISION.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Solo se pueden publicar documentos en estado 'EN_REVISION' "
                f"(estado actual: '{doc.status}')."
            ),
        )

    accepted = DocumentAsyncAccepted(
        job_id=generate_uuid7(),
        document_id=doc.id,
        status="ACCEPTED",
        target_status=DocumentStatus.PUBLICADO,
        message="Solicitud de publicación aceptada y encolada para procesamiento asíncrono.",
        accepted_at=now_iso(),
    )
    background_tasks.add_task(_publish_document_background, doc.id)

    payload = accepted.model_dump(mode="json")
    save_idempotency(db, idempotency_key, "POST", path, status.HTTP_202_ACCEPTED, payload)

    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    response.headers["Location"] = f"/api/v1/documents/{doc.id}"
    return accepted


@router.post(
    "/{document_id}/submit-review",
    response_model=DocumentOut,
    summary="Enviar documento en BORRADOR a revisión editorial (EN_REVISION)",
    responses={
        200: {"description": "Documento enviado a revisión editorial."},
        404: {"description": "Documento no encontrado."},
        409: {"description": "El documento no se encuentra en estado BORRADOR."},
        422: {"description": "El documento no tiene bloques en canvas_blocks."},
    },
)
def submit_document_review(
    document_id: str,
    response: Response,
    _body: Optional[SubmitReviewRequest] = None,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    path = f"/api/v1/documents/{document_id}/submit-review"
    cached = check_idempotency(db, idempotency_key, "POST", path)
    if cached:
        return cached

    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El documento '{document_id}' no existe.",
        )

    if doc.status != DocumentStatus.BORRADOR.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Solo se pueden enviar a revisión documentos en estado 'BORRADOR' "
                f"(estado actual: '{doc.status}')."
            ),
        )

    if not doc.canvas_blocks:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "mensaje": "No se puede enviar a revisión un documento con 'canvas_blocks' vacío.",
                "errores": [
                    {
                        "campo": "canvas_blocks",
                        "mensaje": "El documento debe contener al menos un bloque editorial.",
                    }
                ],
            },
        )

    ts = now_iso()
    doc.status = DocumentStatus.EN_REVISION.value
    doc.version += 1
    doc.updated_at = ts
    db.commit()
    db.refresh(doc)

    out = DocumentOut.model_validate(doc).model_dump(mode="json")
    save_idempotency(db, idempotency_key, "POST", path, status.HTTP_200_OK, out)
    response.headers["ETag"] = compute_etag(out)
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return doc


@router.post(
    "/{document_id}/review-report",
    response_model=ReviewReportOut,
    summary="Registrar callback de auditoría editorial (report_id, findings[], audited_at)",
    responses={
        200: {"description": "Reporte de auditoría registrado correctamente."},
        404: {"description": "Documento no encontrado."},
        409: {"description": "El documento no se encuentra en estado EN_REVISION."},
    },
)
def submit_review_report(
    document_id: str,
    body: ReviewReportIn,
    response: Response,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    path = f"/api/v1/documents/{document_id}/review-report"
    cached = check_idempotency(db, idempotency_key, "POST", path)
    if cached:
        return cached

    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El documento '{document_id}' no existe.",
        )

    if doc.status != DocumentStatus.EN_REVISION.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Solo se puede registrar un reporte de auditoría cuando el documento está en 'EN_REVISION' "
                f"(estado actual: '{doc.status}')."
            ),
        )

    audited_at = body.audited_at or now_iso()
    report_payload = {
        "document_id": doc.id,
        "report_id": body.report_id,
        "findings": body.findings,
        "audited_at": audited_at,
    }
    _save_review_report(db, doc.id, report_payload)
    doc.updated_at = now_iso()
    db.commit()

    out = ReviewReportOut(
        document_id=doc.id,
        report_id=body.report_id,
        findings=body.findings,
        audited_at=audited_at,
        status=DocumentStatus(doc.status),
        has_warnings=_has_review_warnings(report_payload),
    )
    save_idempotency(db, idempotency_key, "POST", path, status.HTTP_200_OK, out.model_dump(mode="json"))
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return out


@router.post(
    "/{document_id}/publish",
    response_model=DocumentOut,
    summary="Publicar documento validando metadata_contract y congelando frozen_template",
    responses={
        200: {"description": "Documento publicado correctamente."},
        404: {"description": "Documento no encontrado."},
        409: {"description": "Estado inválido o advertencias de auditoría sin override."},
        422: {"description": "Incumplimiento del metadata_contract de la plantilla."},
    },
)
def publish_document(
    document_id: str,
    response: Response,
    body: Optional[DocumentPublishRequest] = None,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    path = f"/api/v1/documents/{document_id}/publish"
    cached = check_idempotency(db, idempotency_key, "POST", path)
    if cached:
        return cached

    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El documento '{document_id}' no existe.",
        )

    if doc.status != DocumentStatus.EN_REVISION.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Solo se pueden publicar documentos en estado 'EN_REVISION' "
                f"(estado actual: '{doc.status}')."
            ),
        )

    override_warnings = bool(body.override_review_warnings) if body is not None else False
    report = _load_review_report(db, doc.id)
    if _has_review_warnings(report) and not override_warnings:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "El documento tiene advertencias en el reporte de revisión. "
                "Envía 'override_review_warnings: true' para autorizar la publicación."
            ),
        )

    tpl = db.get(Template, doc.template_id)
    contract = (
        (tpl.metadata_contract if tpl else None)
        or (doc.frozen_template or {}).get("metadata_contract")
        or {}
    )
    validated_metadata = _validate_metadata_against_contract(doc.metadata_values or {}, contract)

    ts = now_iso()
    if tpl:
        doc.frozen_template = _build_frozen_template(tpl, ts)
    else:
        frozen = copy.deepcopy(doc.frozen_template or {})
        frozen["frozen_at"] = ts
        doc.frozen_template = frozen

    doc.metadata_values = validated_metadata
    doc.status = DocumentStatus.PUBLICADO.value
    doc.published_at = ts
    doc.updated_at = ts
    doc.version += 1
    db.commit()
    db.refresh(doc)

    out = DocumentOut.model_validate(doc).model_dump(mode="json")
    save_idempotency(db, idempotency_key, "POST", path, status.HTTP_200_OK, out)
    response.headers["ETag"] = compute_etag(out)
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return doc


@router.post(
    "/{document_id}/archive",
    response_model=DocumentOut,
    summary="Archivar documento PUBLICADO en estado inmutable ARCHIVADO",
    responses={
        200: {"description": "Documento archivado correctamente."},
        404: {"description": "Documento no encontrado."},
        409: {"description": "Solo se pueden archivar documentos en estado PUBLICADO."},
    },
)
def archive_document(
    document_id: str,
    response: Response,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    path = f"/api/v1/documents/{document_id}/archive"
    cached = check_idempotency(db, idempotency_key, "POST", path)
    if cached:
        return cached

    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El documento '{document_id}' no existe.",
        )

    if doc.status != DocumentStatus.PUBLICADO.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Solo se pueden archivar documentos en estado 'PUBLICADO' "
                f"(estado actual: '{doc.status}')."
            ),
        )

    ts = now_iso()
    doc.status = DocumentStatus.ARCHIVADO.value
    doc.version += 1
    doc.updated_at = ts
    db.commit()
    db.refresh(doc)

    out = DocumentOut.model_validate(doc).model_dump(mode="json")
    save_idempotency(db, idempotency_key, "POST", path, status.HTTP_200_OK, out)
    response.headers["ETag"] = compute_etag(out)
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return doc


@router.get(
    "/{document_id}/metrics",
    response_model=MetricSnapshot,
    summary="Obtener snapshot de métricas editoriales de un documento PUBLICADO o ARCHIVADO",
    responses={
        200: {"description": "Snapshot de métricas del documento."},
        404: {"description": "Documento no encontrado."},
        409: {"description": "No existen métricas para documentos en BORRADOR o EN_REVISION."},
    },
)
def get_document_metrics(
    document_id: str,
    response: Response,
    date_from: Optional[str] = Query(default=None, description="Fecha inicial opcional (ISO-8601)."),
    date_to: Optional[str] = Query(default=None, description="Fecha final opcional (ISO-8601)."),
    db: Session = Depends(get_db),
):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El documento '{document_id}' no existe.",
        )

    if doc.status in (DocumentStatus.BORRADOR.value, DocumentStatus.EN_REVISION.value):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Las métricas no están disponibles para documentos en estado '{doc.status}'. "
                "Publica el documento primero."
            ),
        )

    linked_post = db.get(Publicacion, doc.slug) or db.get(Publicacion, doc.id)
    views_total = int(linked_post.views) if linked_post else 0
    unique_visitors = int(round(views_total * 0.78)) if views_total > 0 else 0
    block_count = len(doc.canvas_blocks or [])
    avg_dwell_time_sec = float(round(45.0 + block_count * 22.5, 2)) if views_total > 0 else 0.0
    bounce_rate_bp = 3200 if views_total > 0 else 0
    conversion_rate_bp = 450 if views_total > 0 else 0
    ad_impressions = int(round(views_total * 1.4)) if views_total > 0 else 0

    if doc.status == DocumentStatus.ARCHIVADO.value:
        stage = "ARCHIVED"
    elif views_total >= 500:
        stage = "EVERGREEN"
    elif views_total >= 50:
        stage = "GROWTH"
    else:
        stage = "LAUNCH"

    snapshot = MetricSnapshot(
        document_id=doc.id,
        metric_reference_id=generate_uuid7(),
        views_total=views_total,
        unique_visitors=unique_visitors,
        avg_dwell_time_sec=avg_dwell_time_sec,
        bounce_rate_bp=bounce_rate_bp,
        conversion_rate_bp=conversion_rate_bp,
        ad_impressions=ad_impressions,
        post_lifecycle_stage=stage,
        captured_at=now_iso(),
    )

    response.headers["ETag"] = compute_etag(snapshot.model_dump(mode="json"))
    response.headers["X-CMS-Service"] = SERVICE_HEADER_VALUE
    return snapshot


@router.websocket("/{document_id}/live-preview")
async def document_live_preview(websocket: WebSocket, document_id: str):
    db = SessionLocal()
    try:
        doc = db.get(Document, document_id)
        if not doc:
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION,
                reason="Documento no encontrado.",
            )
            return
        if doc.status == DocumentStatus.ARCHIVADO.value:
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION,
                reason="Documento ARCHIVADO: no permite edición ni vista previa en vivo.",
            )
            return
        if doc.status == DocumentStatus.PUBLICADO.value and not bool(
            (doc.frozen_template or {}).get("allow_published_edit", False)
        ):
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION,
                reason="Documento PUBLICADO con allow_published_edit=false: no permite edición en vivo.",
            )
            return

        initial_payload = {
            "event": "sync",
            "document_id": doc.id,
            "status": doc.status,
            "version": doc.version,
            "title": doc.title,
            "slug": doc.slug,
            "metadata_values": copy.deepcopy(doc.metadata_values or {}),
            "canvas_blocks": copy.deepcopy(doc.canvas_blocks or []),
            "synced_at": now_iso(),
        }
    finally:
        db.close()

    await websocket.accept()
    await websocket.send_json(initial_payload)

    try:
        while True:
            incoming = await websocket.receive_json()
            db_loop = SessionLocal()
            try:
                current_doc = db_loop.get(Document, document_id)
                if not current_doc or current_doc.status == DocumentStatus.ARCHIVADO.value:
                    await websocket.close(
                        code=status.WS_1008_POLICY_VIOLATION,
                        reason="Documento archivado o no disponible.",
                    )
                    return

                sync_payload = {
                    "event": "sync",
                    "document_id": current_doc.id,
                    "status": current_doc.status,
                    "version": current_doc.version,
                    "title": incoming.get("title", current_doc.title) if isinstance(incoming, dict) else current_doc.title,
                    "slug": current_doc.slug,
                    "metadata_values": (
                        incoming.get("metadata_values", current_doc.metadata_values)
                        if isinstance(incoming, dict)
                        else current_doc.metadata_values
                    ),
                    "canvas_blocks": (
                        incoming.get("canvas_blocks", current_doc.canvas_blocks)
                        if isinstance(incoming, dict)
                        else current_doc.canvas_blocks
                    ),
                    "synced_at": now_iso(),
                }
            finally:
                db_loop.close()

            await websocket.send_json(sync_payload)
    except WebSocketDisconnect:
        return


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar documento (no permite borrar documentos PUBLICADO)",
    responses={
        204: {"description": "Documento eliminado."},
        404: {"description": "Documento no encontrado."},
        409: {"description": "Un documento PUBLICADO debe archivarse antes de eliminarse."},
    },
)
def delete_document(
    document_id: str,
    db: Session = Depends(get_db),
):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El documento '{document_id}' no existe.",
        )

    if doc.status in (DocumentStatus.PUBLICADO.value, DocumentStatus.ARCHIVADO.value):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"No se puede eliminar físicamente un documento en estado '{doc.status}'. "
                "Los documentos PUBLICADO o ARCHIVADO son inmutables."
            ),
        )

    report_row = db.get(Configuracion, _review_report_key(doc.id))
    if report_row:
        db.delete(report_row)

    db.delete(doc)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
