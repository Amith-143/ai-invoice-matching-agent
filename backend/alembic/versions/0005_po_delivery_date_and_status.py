"""Add expected_delivery_date and delivery_status to purchase_orders.

Revision ID: 0005_po_delivery_date_and_status
Revises: 0004_receiver_and_grn_fields
Create Date: 2026-12-17
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_po_delivery_date_and_status"
down_revision: Union[str, None] = "0004_receiver_and_grn_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "purchase_orders",
        sa.Column("expected_delivery_date", sa.Date(), nullable=True),
    )
    op.add_column(
        "purchase_orders",
        sa.Column(
            "delivery_status",
            sa.Enum("pending", "partially_received", "completed", name="po_delivery_status_enum"),
            nullable=False,
            server_default="pending",
        ),
    )


def downgrade() -> None:
    op.drop_column("purchase_orders", "delivery_status")
    op.drop_column("purchase_orders", "expected_delivery_date")
