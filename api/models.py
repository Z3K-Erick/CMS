"""
Modelos ORM SQLAlchemy para:
1. Contrato cms-core-api: Template (/api/v1/templates) y Document (/api/v1/documents).
2. Recursos DevBlog existentes: Publicacion, Idea, Configuracion e Idempotencia.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.database import Base


class Template(Base):
    __tablename__ = "templates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    target_type: Mapped[str] = mapped_column(String(40), nullable=False, default="DEV_BLOG")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_published_edit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    metadata_contract: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    layout_structure: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    canvas_blocks: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)

    documents: Mapped[list["Document"]] = relationship("Document", back_populates="template")


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    template_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("templates.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    content_type: Mapped[str] = mapped_column(String(40), nullable=False, default="DEV_BLOG")
    status: Mapped[str] = mapped_column(String(24), index=True, nullable=False, default="BORRADOR")
    metadata_values: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    canvas_blocks: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    style_config: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    frozen_template: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    author: Mapped[str] = mapped_column(String(120), nullable=False, default="Erick")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    published_at: Mapped[str | None] = mapped_column(String(40), nullable=True, default=None)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)

    template: Mapped["Template"] = relationship("Template", back_populates="documents")


class Publicacion(Base):
    __tablename__ = "publicaciones"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False, default="Proyecto")
    layout: Mapped[str] = mapped_column(String(20), nullable=False, default="side")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    image: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="publicado")
    date: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)
    views: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    likes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Idea(Base):
    __tablename__ = "ideas"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="borrador")
    date: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


class Configuracion(Base):
    __tablename__ = "configuracion"

    clave: Mapped[str] = mapped_column(String(64), primary_key=True)
    valor_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


class Idempotencia(Base):
    __tablename__ = "idempotencia"

    idem_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    path: Mapped[str] = mapped_column(String(255), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[float] = mapped_column(Float, nullable=False)
