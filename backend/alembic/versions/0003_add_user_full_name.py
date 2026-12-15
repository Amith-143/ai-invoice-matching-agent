"""Add nullable full_name column to users table for initial setup and admin provisioning.

Revision ID: 0003_add_user_full_name
Revises: 0002_seed_core_defaults
Create Date: 2026-12-15
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_add_user_full_name"
down_revision: Union[str, None] = "0002_seed_core_defaults"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("full_name", sa.String(length=120), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "full_name")
