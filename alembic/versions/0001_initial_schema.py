"""Esquema inicial de cms-core-api y tablas DevBlog

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-03 00:00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "templates",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("slug", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("target_type", sa.String(length=40), nullable=False, server_default="DEV_BLOG"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allow_published_edit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("metadata_contract", sa.JSON(), nullable=False),
        sa.Column("layout_structure", sa.JSON(), nullable=False),
        sa.Column("canvas_blocks", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_templates_slug", "templates", ["slug"], unique=True)

    op.create_table(
        "documents",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "template_id",
            sa.String(length=36),
            sa.ForeignKey("templates.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=200), nullable=False),
        sa.Column("content_type", sa.String(length=40), nullable=False, server_default="DEV_BLOG"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="BORRADOR"),
        sa.Column("metadata_values", sa.JSON(), nullable=False),
        sa.Column("canvas_blocks", sa.JSON(), nullable=False),
        sa.Column("frozen_template", sa.JSON(), nullable=False),
        sa.Column("author", sa.String(length=120), nullable=False, server_default="Erick"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("published_at", sa.String(length=40), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_documents_template_id", "documents", ["template_id"], unique=False)
    op.create_index("ix_documents_slug", "documents", ["slug"], unique=True)
    op.create_index("ix_documents_status", "documents", ["status"], unique=False)

    op.create_table(
        "publicaciones",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False, server_default="Proyecto"),
        sa.Column("layout", sa.String(length=20), nullable=False, server_default="side"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("image", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="publicado"),
        sa.Column("date", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.Column("views", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("likes", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "ideas",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="borrador"),
        sa.Column("date", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
    )

    op.create_table(
        "configuracion",
        sa.Column("clave", sa.String(length=64), primary_key=True),
        sa.Column("valor_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
    )

    op.create_table(
        "idempotencia",
        sa.Column("idem_key", sa.String(length=160), primary_key=True),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("response_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("idempotencia")
    op.drop_table("configuracion")
    op.drop_table("ideas")
    op.drop_table("publicaciones")
    op.drop_index("ix_documents_status", table_name="documents")
    op.drop_index("ix_documents_slug", table_name="documents")
    op.drop_index("ix_documents_template_id", table_name="documents")
    op.drop_table("documents")
    op.drop_index("ix_templates_slug", table_name="templates")
    op.drop_table("templates")
