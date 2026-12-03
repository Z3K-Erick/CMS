"""Agrega columna opcional style_config a la tabla documents

Revision ID: 0002_add_document_style_config
Revises: 0001_initial_schema
Create Date: 2026-12-03 16:00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_add_document_style_config"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("style_config", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "style_config")
