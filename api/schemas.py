"""
Esquemas Pydantic v2 con descripciones y ejemplos OpenAPI para:
- Salud del servicio (/health)
- Contrato cms-core-api (/api/v1/templates y /api/v1/documents)
- Endpoints DevBlog existentes (/proyectos, /ideas, /configuracion, telemetría)
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ---------------------------------------------------------------------------
# Health Check
# ---------------------------------------------------------------------------
class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"] = Field(..., description="Estado general del servicio.")
    service: str = Field(..., description="Identificador del servicio CMS.")
    version: str = Field(..., description="Versión desplegada de la API.")
    environment: str = Field(..., description="Entorno de ejecución (development/production).")
    database: Literal["connected", "disconnected"] = Field(
        ..., description="Estado de conectividad con la base de datos."
    )
    timestamp: str = Field(..., description="Marca de tiempo UTC ISO-8601.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "ok",
                "service": "cms-core-api",
                "version": "2.0.0",
                "environment": "production",
                "database": "connected",
                "timestamp": "2026-12-03T08:00:00Z",
            }
        }
    )


# ---------------------------------------------------------------------------
# Contrato cms-core-api: Templates & Documents
# ---------------------------------------------------------------------------
class DocumentStatus(str, Enum):
    BORRADOR = "BORRADOR"
    EN_REVISION = "EN_REVISION"
    PUBLICADO = "PUBLICADO"
    ARCHIVADO = "ARCHIVADO"


ALLOWED_STATUS_TRANSITIONS: Dict[DocumentStatus, set[DocumentStatus]] = {
    DocumentStatus.BORRADOR: {DocumentStatus.EN_REVISION},
    DocumentStatus.EN_REVISION: {DocumentStatus.BORRADOR, DocumentStatus.PUBLICADO},
    DocumentStatus.PUBLICADO: {DocumentStatus.ARCHIVADO},
    DocumentStatus.ARCHIVADO: set(),
}


class MetadataFieldSpec(BaseModel):
    type: Literal["string", "number", "boolean", "array", "object"] = Field(
        default="string",
        description="Tipo de dato esperado para el campo de metadato.",
    )
    required: bool = Field(
        default=False,
        description="Indica si el campo es obligatorio al crear o actualizar un documento.",
    )
    description: str = Field(default="", description="Descripción semántica del campo.")
    default: Optional[Any] = Field(default=None, description="Valor por defecto opcional.")


class CanvasBlock(BaseModel):
    id: str = Field(..., min_length=1, max_length=64, description="Identificador único del bloque.")
    type: Literal["heading", "paragraph", "code", "image", "quote", "list", "callout"] = Field(
        ..., description="Tipo de bloque editorial dentro del lienzo."
    )
    data: Dict[str, Any] = Field(
        default_factory=dict,
        description="Carga estructurada del bloque (texto, código, url, nivel, etc.).",
    )
    style_config: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Configuración visual opcional del bloque (ej. font_family, font_size_px).",
    )


class TemplateCreate(BaseModel):
    name: str = Field(..., min_length=3, max_length=160, description="Nombre legible de la plantilla.")
    slug: Optional[str] = Field(
        default=None,
        min_length=3,
        max_length=160,
        description="Slug URL único. Si se omite, se genera automáticamente desde el nombre.",
    )
    description: str = Field(default="", max_length=500, description="Propósito editorial de la plantilla.")
    target_type: Literal["DEV_BLOG", "LANDING_CV"] = Field(
        default="DEV_BLOG",
        description="Tipo de documento objetivo de la plantilla (inmutable tras creación).",
    )
    is_default: bool = Field(
        default=False,
        description="Indica si esta plantilla es la plantilla por defecto activa del sistema.",
    )
    allow_published_edit: bool = Field(
        default=False,
        description="Política de mutabilidad post-publicación (inmutable tras creación).",
    )
    metadata_contract: Dict[str, MetadataFieldSpec] = Field(
        default_factory=dict,
        description="Contrato de metadatos tipados que deberán cumplir los documentos.",
    )
    layout_structure: Dict[str, Any] = Field(
        default_factory=lambda: {"regions": ["header", "main_canvas", "footer"]},
        description="Estructura de regiones/diseño de la plantilla.",
    )
    canvas_blocks: List[CanvasBlock] = Field(
        default_factory=list,
        description="Estructura base de bloques del lienzo editorial.",
    )
    is_active: bool = Field(default=True, description="Indica si la plantilla está habilitada para nuevos documentos.")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("El nombre de la plantilla no puede estar vacío.")
        return clean

    @field_validator("metadata_contract")
    @classmethod
    def validate_metadata_contract_non_empty(
        cls, v: Dict[str, MetadataFieldSpec]
    ) -> Dict[str, MetadataFieldSpec]:
        if not v:
            raise ValueError("metadata_contract debe contener al menos una regla de campo.")
        return v

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Artículo Técnico DevBlog",
                "slug": "articulo-tecnico-devblog",
                "description": "Plantilla estándar para artículos de ingeniería con resumen SEO y bloques.",
                "metadata_contract": {
                    "seo_title": {"type": "string", "required": True, "description": "Título SEO"},
                    "reading_minutes": {"type": "number", "required": False, "default": 5},
                },
                "canvas_blocks": [
                    {"id": "blk-intro", "type": "heading", "data": {"level": 2, "text": "Introducción"}},
                    {"id": "blk-body", "type": "paragraph", "data": {"text": "Escribe aquí..."}},
                ],
                "is_active": True,
            }
        }
    )


class TemplateUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=3, max_length=160)
    slug: Optional[str] = Field(default=None, min_length=3, max_length=160)
    description: Optional[str] = Field(default=None, max_length=500)
    target_type: Optional[str] = Field(default=None, description="Inmutable: enviar un valor distinto produce 409.")
    is_default: Optional[bool] = None
    allow_published_edit: Optional[bool] = Field(
        default=None, description="Inmutable: enviar un valor distinto produce 409."
    )
    metadata_contract: Optional[Dict[str, MetadataFieldSpec]] = None
    layout_structure: Optional[Dict[str, Any]] = None
    canvas_blocks: Optional[List[CanvasBlock]] = None
    is_active: Optional[bool] = None


class TemplateOut(BaseModel):
    id: str = Field(..., description="Identificador UUIDv7 de la plantilla.")
    name: str
    slug: str
    description: str
    target_type: str = "DEV_BLOG"
    is_default: bool = False
    allow_published_edit: bool = False
    version: int
    metadata_contract: Dict[str, MetadataFieldSpec]
    layout_structure: Dict[str, Any] = Field(default_factory=dict)
    canvas_blocks: List[CanvasBlock]
    is_active: bool
    created_at: str
    updated_at: str

    model_config = ConfigDict(from_attributes=True)


class TemplateDeleteOut(BaseModel):
    deleted_template_id: str = Field(..., description="UUIDv7 de la plantilla eliminada.")
    reassigned_drafts_count: int = Field(..., ge=0, description="Documentos en BORRADOR/EN_REVISION reasignados.")
    active_fallback_template_id: str = Field(..., description="UUIDv7 de la plantilla receptora activa.")


class FrozenTemplateSnapshot(BaseModel):
    template_id: str = Field(..., description="UUIDv7 de la plantilla original.")
    name: str
    slug: str
    version: int
    allow_published_edit: bool = False
    metadata_contract: Dict[str, MetadataFieldSpec]
    layout_structure: Dict[str, Any] = Field(default_factory=dict)
    canvas_blocks: List[CanvasBlock]
    frozen_at: str = Field(..., description="Momento UTC en que se congeló la plantilla.")


class DocumentCreate(BaseModel):
    template_id: str = Field(..., min_length=1, description="UUIDv7 de la plantilla base.")
    title: str = Field(..., min_length=3, max_length=200, description="Título del documento.")
    slug: Optional[str] = Field(
        default=None,
        min_length=3,
        max_length=200,
        description="Slug único del documento (generado automáticamente si se omite).",
    )
    content_type: Literal["DEV_BLOG", "LANDING_CV"] = Field(
        default="DEV_BLOG",
        description="Tipo de contenido del documento; debe coincidir con target_type de la plantilla.",
    )
    author: str = Field(default="Erick", min_length=2, max_length=120, description="Autor editorial.")
    metadata_values: Dict[str, Any] = Field(
        default_factory=dict,
        description="Valores que cumplen el metadata_contract de la plantilla.",
    )
    canvas_blocks: Optional[List[CanvasBlock]] = Field(
        default=None,
        description="Bloques del lienzo. Si se omiten, se clonan desde la plantilla.",
    )
    style_config: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Configuración visual opcional del documento (ej. font_family, font_size_px).",
    )

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("El título del documento no puede estar vacío.")
        return clean

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "template_id": "0195f8a2-7b4c-7d10-9a11-000000000001",
                "title": "Arquitectura REST Nivel 2 con FastAPI y PostgreSQL",
                "slug": "arquitectura-rest-nivel-2-fastapi",
                "author": "Erick",
                "metadata_values": {
                    "seo_title": "Guía FastAPI + PostgreSQL",
                    "reading_minutes": 7,
                },
                "canvas_blocks": [
                    {"id": "blk-1", "type": "heading", "data": {"level": 2, "text": "Resumen"}},
                    {"id": "blk-2", "type": "paragraph", "data": {"text": "Diseño modular para producción."}},
                ],
            }
        }
    )


class DocumentUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=3, max_length=200)
    slug: Optional[str] = Field(default=None, min_length=3, max_length=200)
    author: Optional[str] = Field(default=None, min_length=2, max_length=120)
    metadata_values: Optional[Dict[str, Any]] = None
    canvas_blocks: Optional[List[CanvasBlock]] = None
    style_config: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Configuración visual opcional del documento (ej. font_family, font_size_px).",
    )


class DocumentTransitionRequest(BaseModel):
    target_status: DocumentStatus = Field(
        ...,
        description="Estado destino permitido: BORRADOR -> EN_REVISION -> PUBLICADO -> ARCHIVADO.",
    )
    reason: Optional[str] = Field(
        default=None,
        max_length=280,
        description="Motivo o nota de auditoría de la transición editorial.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "target_status": "EN_REVISION",
                "reason": "Listo para revisión técnica final.",
            }
        }
    )


class DocumentOut(BaseModel):
    id: str = Field(..., description="Identificador UUIDv7 del documento.")
    template_id: str
    title: str
    slug: str
    content_type: str = "DEV_BLOG"
    status: DocumentStatus
    metadata_values: Dict[str, Any]
    canvas_blocks: List[CanvasBlock]
    style_config: Optional[Dict[str, Any]] = None
    frozen_template: FrozenTemplateSnapshot
    author: str
    version: int
    published_at: Optional[str] = None
    created_at: str
    updated_at: str
    recompilation_triggered: bool = False

    model_config = ConfigDict(from_attributes=True)


class DocumentAsyncAccepted(BaseModel):
    job_id: str = Field(..., description="UUIDv7 de la tarea asíncrona de publicación.")
    document_id: str = Field(..., description="UUIDv7 del documento encolado.")
    status: Literal["ACCEPTED"] = "ACCEPTED"
    target_status: DocumentStatus = DocumentStatus.PUBLICADO
    message: str = Field(..., description="Confirmación de recepción 202 Accepted.")
    accepted_at: str


class SubmitReviewRequest(BaseModel):
    notes: Optional[str] = Field(
        default=None,
        max_length=500,
        description="Notas opcionales del autor al enviar el documento a revisión.",
    )


class ReviewReportIn(BaseModel):
    report_id: str = Field(..., min_length=1, max_length=120, description="Identificador único del reporte de auditoría.")
    findings: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Lista de hallazgos (warnings/errores/observaciones) generados por el auditor.",
    )
    audited_at: Optional[str] = Field(
        default=None,
        description="Marca de tiempo UTC ISO-8601 de ejecución de la auditoría.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "report_id": "rep-audit-001",
                "findings": [
                    {
                        "code": "SEO_ALT_MISSING",
                        "severity": "warning",
                        "message": "Una imagen del lienzo no tiene texto alternativo.",
                    }
                ],
                "audited_at": "2026-12-03T10:00:00Z",
            }
        }
    )


class ReviewReportOut(BaseModel):
    document_id: str = Field(..., description="UUIDv7 del documento auditado.")
    report_id: str = Field(..., description="Identificador único del reporte de auditoría.")
    findings: List[Dict[str, Any]] = Field(default_factory=list)
    audited_at: str = Field(..., description="Marca de tiempo UTC ISO-8601 de la auditoría.")
    status: DocumentStatus = Field(..., description="Estado actual del documento.")
    has_warnings: bool = Field(default=False, description="Indica si existen advertencias en el reporte.")


class DocumentPublishRequest(BaseModel):
    override_review_warnings: bool = Field(
        default=False,
        description="Si es true, permite publicar aun cuando existan advertencias en el review-report.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "override_review_warnings": False,
            }
        }
    )


class MetricSnapshot(BaseModel):
    document_id: str = Field(..., description="UUIDv7 del documento.")
    metric_reference_id: str = Field(..., description="Identificador único de referencia de la métrica.")
    views_total: int = Field(..., ge=0, description="Total de vistas acumuladas.")
    unique_visitors: int = Field(..., ge=0, description="Total de visitantes únicos.")
    avg_dwell_time_sec: float = Field(..., ge=0.0, description="Tiempo promedio de permanencia en segundos.")
    bounce_rate_bp: int = Field(..., ge=0, le=10000, description="Tasa de rebote en basis points (0-10000).")
    conversion_rate_bp: int = Field(..., ge=0, le=10000, description="Tasa de conversión en basis points (0-10000).")
    ad_impressions: int = Field(..., ge=0, description="Impresiones publicitarias acumuladas.")
    post_lifecycle_stage: Literal["LAUNCH", "GROWTH", "EVERGREEN", "ARCHIVED"] = Field(
        ..., description="Etapa del ciclo de vida editorial del documento."
    )
    captured_at: str = Field(..., description="Marca de tiempo UTC ISO-8601 del snapshot.")


# ---------------------------------------------------------------------------
# Esquemas DevBlog existentes (compatibilidad con panel/dashboard.html)
# ---------------------------------------------------------------------------
class PublicacionIn(BaseModel):
    title: str = Field(..., min_length=3, max_length=180, description="Título de la publicación o proyecto")
    content: str = Field(..., min_length=5, description="Contenido en formato Markdown")
    kind: Literal["Proyecto", "Nota", "Guía"] = Field(default="Proyecto", description="Categoría o tipo de post")
    layout: Literal["side", "top"] = Field(default="side", description="Disposición visual de la portada")
    tags: List[str] = Field(default_factory=lambda: ["Proyecto"], description="Lista de tecnologías o etiquetas")
    image: str = Field(default="", description="Ruta o DataURL de la imagen de portada")
    status: Literal["publicado", "borrador"] = Field(default="publicado", description="Estado editorial")

    @field_validator("title", "content")
    @classmethod
    def validar_no_vacio(cls, v: str) -> str:
        limpio = v.strip()
        if not limpio:
            raise ValueError("El campo no puede estar vacío ni contener solo espacios.")
        return limpio


class PublicacionPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=3, max_length=180)
    content: Optional[str] = Field(default=None, min_length=5)
    kind: Optional[Literal["Proyecto", "Nota", "Guía"]] = None
    layout: Optional[Literal["side", "top"]] = None
    tags: Optional[List[str]] = None
    image: Optional[str] = None
    status: Optional[Literal["publicado", "borrador"]] = None


class PublicacionInterna(BaseModel):
    id: str
    title: str
    kind: str
    layout: str
    content: str
    tags: List[str]
    category: str
    image: str
    status: str
    date: str
    updatedAt: str
    views: int = 0
    likes: int = 0
    excerpt: str
    readTime: str
    autor_interno: str


class PublicacionOut(BaseModel):
    id: str
    title: str
    kind: str
    layout: str
    content: str
    tags: List[str]
    category: str
    image: str
    status: str
    date: str
    updatedAt: str
    views: int = 0
    likes: int = 0
    excerpt: str
    readTime: str


class LikeRequest(BaseModel):
    action: Optional[Literal["like", "unlike", "toggle"]] = Field(default=None, description="Acción de like")
    liked: Optional[bool] = Field(default=None, description="Estado explícito de like (True suma, False resta)")
    toggle: Optional[bool] = Field(default=None, description="Flag booleano para alternar")


class IdeaIn(BaseModel):
    title: str = Field(..., min_length=3, max_length=180, description="Título de la idea")
    content: str = Field(..., min_length=3, description="Descripción o notas de la idea")
    tags: List[str] = Field(default_factory=list, description="Etiquetas asociadas")
    status: Literal["borrador", "publicado"] = Field(default="borrador")

    @field_validator("title", "content")
    @classmethod
    def validar_texto(cls, v: str) -> str:
        limpio = v.strip()
        if not limpio:
            raise ValueError("El texto no puede estar vacío.")
        return limpio


class IdeaOut(BaseModel):
    id: str
    title: str
    content: str
    tags: List[str]
    status: str
    date: str
    updatedAt: str


class PerfilModel(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    role: str = Field(default="Estudiante de Ingeniería · Dev")
    bio: str = Field(default="")
    location: str = Field(default="México")
    githubUrl: str = Field(default="https://github.com/Z3K-Erick")
    githubLabel: str = Field(default="GitHub")


class ProyectoConstruccionModel(BaseModel):
    icon: str = Field(default="</>")
    name: str = Field(..., min_length=1)
    desc: str = Field(default="")


class ConfiguracionSitioIn(BaseModel):
    profile: Optional[PerfilModel] = None
    technologies: Optional[List[str]] = None
    projects: Optional[List[ProyectoConstruccionModel]] = None
    avatar: Optional[str] = None


class ConfiguracionSitioOut(BaseModel):
    profile: PerfilModel
    technologies: List[str]
    projects: List[ProyectoConstruccionModel]
    avatar: str
