"""Add Receiver role and GRN/PO receiver tracking fields.

Revision ID: 0004_receiver_and_grn_fields
Revises: 0003_add_user_full_name
Create Date: 2026-12-17
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision: str = "0004_receiver_and_grn_fields"
down_revision: Union[str, None] = "0003_add_user_full_name"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "roles",
        "name",
        existing_type=sa.Enum("Uploader", "Reviewer", "Admin", name="role_name_enum"),
        type_=sa.Enum("Uploader", "Receiver", "Reviewer", "Admin", name="role_name_enum"),
        nullable=False,
    )
    op.execute(
        sa.text(
            "INSERT INTO roles (name, description) VALUES (:name, :description) "
            "ON DUPLICATE KEY UPDATE name = name"
        ).bindparams(
            name="Receiver",
            description="Manage incoming deliveries, verify received quantities, and submit Goods Received Notes",
        )
    )

    op.add_column(
        "purchase_orders",
        sa.Column("assigned_receiver_id", mysql.BIGINT(unsigned=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_purchase_orders_assigned_receiver_id_users",
        "purchase_orders",
        "users",
        ["assigned_receiver_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_purchase_orders_assigned_receiver_id",
        "purchase_orders",
        ["assigned_receiver_id"],
    )

    op.add_column(
        "delivery_notes",
        sa.Column("received_by", mysql.BIGINT(unsigned=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_delivery_notes_received_by_users",
        "delivery_notes",
        "users",
        ["received_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_delivery_notes_received_by",
        "delivery_notes",
        ["received_by"],
    )

    op.add_column(
        "dn_lines",
        sa.Column(
            "qty_rejected",
            sa.DECIMAL(precision=14, scale=4),
            nullable=False,
            server_default="0.0000",
        ),
    )
    op.create_check_constraint(
        "ck_dn_lines_qty_received_non_negative",
        "dn_lines",
        "qty_received >= 0.0000",
    )
    op.create_check_constraint(
        "ck_dn_lines_qty_accepted_non_negative",
        "dn_lines",
        "qty_accepted >= 0.0000",
    )
    op.create_check_constraint(
        "ck_dn_lines_qty_rejected_non_negative",
        "dn_lines",
        "qty_rejected >= 0.0000",
    )
    op.create_check_constraint(
        "ck_dn_lines_accepted_lte_received",
        "dn_lines",
        "qty_accepted <= qty_received",
    )


def downgrade() -> None:
    op.drop_constraint("ck_dn_lines_accepted_lte_received", "dn_lines", type_="check")
    op.drop_constraint("ck_dn_lines_qty_rejected_non_negative", "dn_lines", type_="check")
    op.drop_constraint("ck_dn_lines_qty_accepted_non_negative", "dn_lines", type_="check")
    op.drop_constraint("ck_dn_lines_qty_received_non_negative", "dn_lines", type_="check")
    op.drop_column("dn_lines", "qty_rejected")

    op.drop_constraint("fk_delivery_notes_received_by_users", "delivery_notes", type_="foreignkey")
    op.drop_index("ix_delivery_notes_received_by", table_name="delivery_notes")
    op.drop_column("delivery_notes", "received_by")

    op.drop_constraint("fk_purchase_orders_assigned_receiver_id_users", "purchase_orders", type_="foreignkey")
    op.drop_index("ix_purchase_orders_assigned_receiver_id", table_name="purchase_orders")
    op.drop_column("purchase_orders", "assigned_receiver_id")

    op.execute(sa.text("DELETE FROM roles WHERE name = 'Receiver'"))
    op.alter_column(
        "roles",
        "name",
        existing_type=sa.Enum("Uploader", "Receiver", "Reviewer", "Admin", name="role_name_enum"),
        type_=sa.Enum("Uploader", "Reviewer", "Admin", name="role_name_enum"),
        nullable=False,
    )
