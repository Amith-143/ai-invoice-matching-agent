"""Initial 22-table MySQL 8 schema matching docs/database-erd.md.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-10
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MYSQL_TABLE_ARGS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_unicode_ci",
}


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("username", sa.String(length=80), nullable=False),
        sa.Column("email", sa.String(length=160), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("username", name="uq_users_username"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        **MYSQL_TABLE_ARGS,
    )

    op.create_table(
        "roles",
        sa.Column("id", mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("name", sa.Enum("Uploader", "Reviewer", "Admin", name="role_name_enum"), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_roles"),
        sa.UniqueConstraint("name", name="uq_roles_name"),
        **MYSQL_TABLE_ARGS,
    )

    op.create_table(
        "user_roles",
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("role_id", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("assigned_by", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("assigned_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_user_roles_user_id_users", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], name="fk_user_roles_role_id_roles", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assigned_by"], ["users.id"], name="fk_user_roles_assigned_by_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("user_id", "role_id", name="pk_user_roles"),
        **MYSQL_TABLE_ARGS,
    )

    op.create_table(
        "user_sessions",
        sa.Column("id", sa.CHAR(length=64), nullable=False),
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("csrf_token_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("revoked_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("last_seen_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_user_sessions_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_user_sessions"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_user_sessions_user_expires", "user_sessions", ["user_id", "expires_at"])

    op.create_table(
        "system_config",
        sa.Column("config_key", sa.String(length=100), nullable=False),
        sa.Column("config_value", sa.String(length=255), nullable=False),
        sa.Column("value_type", sa.Enum("decimal", "int", "bool", "string", name="config_value_type_enum"), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("updated_by", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], name="fk_system_config_updated_by_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("config_key", name="pk_system_config"),
        **MYSQL_TABLE_ARGS,
    )

    op.create_table(
        "vendors",
        sa.Column("id", mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("gstin", sa.CHAR(length=15), nullable=False),
        sa.Column("state_name", sa.String(length=60), nullable=False),
        sa.Column("state_code", sa.CHAR(length=2), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_vendors"),
        sa.UniqueConstraint("gstin", name="uq_vendors_gstin"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_vendors_name", "vendors", ["name"])

    op.create_table(
        "hsn_rates",
        sa.Column("id", mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("hsn_code", sa.String(length=8), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("gst_rate", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="ck_hsn_rates_effective_window"),
        sa.CheckConstraint("gst_rate >= 0.00 AND gst_rate <= 100.00", name="ck_hsn_rates_gst_rate_range"),
        sa.PrimaryKeyConstraint("id", name="pk_hsn_rates"),
        sa.UniqueConstraint("hsn_code", "effective_from", name="uq_hsn_rates_code_from"),
        **MYSQL_TABLE_ARGS,
    )

    op.create_table(
        "purchase_orders",
        sa.Column("id", mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("po_number", sa.String(length=40), nullable=False),
        sa.Column("vendor_id", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("po_date", sa.Date(), nullable=False),
        sa.Column("total_before_gst", sa.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("bill_to_state_code", sa.CHAR(length=2), nullable=False),
        sa.Column("ship_to_state_code", sa.CHAR(length=2), nullable=False),
        sa.Column("status", sa.Enum("open", "partially_billed", "closed", "cancelled", name="po_status_enum"), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["vendor_id"], ["vendors.id"], name="fk_purchase_orders_vendor_id_vendors"),
        sa.PrimaryKeyConstraint("id", name="pk_purchase_orders"),
        sa.UniqueConstraint("po_number", name="uq_purchase_orders_po_number"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_purchase_orders_vendor_id", "purchase_orders", ["vendor_id"])

    op.create_table(
        "po_lines",
        sa.Column("id", mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("po_id", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("line_no", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("item_code", sa.String(length=60), nullable=True),
        sa.Column("item_name", sa.String(length=255), nullable=False),
        sa.Column("hsn_code", sa.String(length=8), nullable=False),
        sa.Column("qty_ordered", sa.DECIMAL(precision=14, scale=4), nullable=False),
        sa.Column("unit_price", sa.DECIMAL(precision=14, scale=4), nullable=False),
        sa.Column("gst_rate", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.ForeignKeyConstraint(["po_id"], ["purchase_orders.id"], name="fk_po_lines_po_id_purchase_orders", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_po_lines"),
        sa.UniqueConstraint("po_id", "line_no", name="uq_po_lines_po_line_no"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_po_lines_item_code", "po_lines", ["item_code"])

    op.create_table(
        "delivery_notes",
        sa.Column("id", mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("po_id", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("dn_number", sa.String(length=40), nullable=False),
        sa.Column("received_date", sa.Date(), nullable=False),
        sa.Column("remarks", sa.String(length=255), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["po_id"], ["purchase_orders.id"], name="fk_delivery_notes_po_id_purchase_orders"),
        sa.PrimaryKeyConstraint("id", name="pk_delivery_notes"),
        sa.UniqueConstraint("dn_number", name="uq_delivery_notes_dn_number"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_delivery_notes_po_id", "delivery_notes", ["po_id"])

    op.create_table(
        "dn_lines",
        sa.Column("id", mysql.INTEGER(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("dn_id", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("po_line_id", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("item_code", sa.String(length=60), nullable=True),
        sa.Column("item_name", sa.String(length=255), nullable=False),
        sa.Column("qty_received", sa.DECIMAL(precision=14, scale=4), nullable=False),
        sa.Column("qty_accepted", sa.DECIMAL(precision=14, scale=4), nullable=False),
        sa.Column("remarks", sa.String(length=255), nullable=True),
        sa.ForeignKeyConstraint(["dn_id"], ["delivery_notes.id"], name="fk_dn_lines_dn_id_delivery_notes", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["po_line_id"], ["po_lines.id"], name="fk_dn_lines_po_line_id_po_lines", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_dn_lines"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_dn_lines_dn_id", "dn_lines", ["dn_id"])
    op.create_index("ix_dn_lines_po_line_id", "dn_lines", ["po_line_id"])

    op.create_table(
        "uploaded_documents",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("file_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("file_size_bytes", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("page_count", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("uploaded_by", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("uploaded_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], name="fk_uploaded_documents_uploaded_by_users"),
        sa.PrimaryKeyConstraint("id", name="pk_uploaded_documents"),
        sa.UniqueConstraint("file_sha256", name="uq_uploaded_documents_file_sha256"),
        sa.UniqueConstraint("storage_path", name="uq_uploaded_documents_storage_path"),
        **MYSQL_TABLE_ARGS,
    )

    op.create_table(
        "invoices",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("document_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("uploaded_by", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("vendor_id", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("po_id", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("invoice_number_raw", sa.String(length=80), nullable=True),
        sa.Column("normalized_invoice_number", sa.String(length=80), nullable=True),
        sa.Column(
            "canonical_registry_key",
            sa.String(length=120),
            sa.Computed(
                "CASE WHEN vendor_id IS NULL OR normalized_invoice_number IS NULL "
                "OR status IN ('Extraction Failed', 'Duplicate') THEN NULL "
                "ELSE CONCAT(vendor_id, ':', normalized_invoice_number) END",
                persisted=True,
            ),
            nullable=True,
        ),
        sa.Column("invoice_date", sa.Date(), nullable=True),
        sa.Column("po_ref_raw", sa.String(length=80), nullable=True),
        sa.Column("supplier_gstin_raw", sa.CHAR(length=15), nullable=True),
        sa.Column("buyer_gstin_raw", sa.CHAR(length=15), nullable=True),
        sa.Column("place_of_supply", sa.String(length=100), nullable=True),
        sa.Column("tax_type", sa.Enum("CGST+SGST", "IGST", "MIXED", "UNKNOWN", name="tax_type_enum"), nullable=True),
        sa.Column("taxable_value", sa.DECIMAL(precision=14, scale=2), nullable=True),
        sa.Column("cgst_amount", sa.DECIMAL(precision=14, scale=2), nullable=True),
        sa.Column("sgst_amount", sa.DECIMAL(precision=14, scale=2), nullable=True),
        sa.Column("igst_amount", sa.DECIMAL(precision=14, scale=2), nullable=True),
        sa.Column("round_off_amount", sa.DECIMAL(precision=14, scale=2), nullable=True),
        sa.Column("grand_total", sa.DECIMAL(precision=14, scale=2), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "Uploaded",
                "Extracting",
                "Extraction Failed",
                "Duplicate",
                "Needs Review",
                "Flagged",
                "Matched",
                "Approved",
                "Rejected",
                name="invoice_status_enum",
            ),
            nullable=False,
        ),
        sa.Column("is_preliminary", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("current_extraction_attempt_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("current_matching_run_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("approved_by", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("approved_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("rejected_by", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("rejected_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["uploaded_documents.id"], name="fk_invoices_document_id_uploaded_documents"),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], name="fk_invoices_uploaded_by_users"),
        sa.ForeignKeyConstraint(["vendor_id"], ["vendors.id"], name="fk_invoices_vendor_id_vendors"),
        sa.ForeignKeyConstraint(["po_id"], ["purchase_orders.id"], name="fk_invoices_po_id_purchase_orders"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], name="fk_invoices_approved_by_users"),
        sa.ForeignKeyConstraint(["rejected_by"], ["users.id"], name="fk_invoices_rejected_by_users"),
        sa.PrimaryKeyConstraint("id", name="pk_invoices"),
        sa.UniqueConstraint("canonical_registry_key", name="uq_invoices_canonical_registry_key"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_invoices_possible_duplicate", "invoices", ["vendor_id", "grand_total", "invoice_date"])
    op.create_index("ix_invoices_status", "invoices", ["status"])

    op.create_table(
        "extraction_attempts",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("invoice_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("attempt_no", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("model_name", sa.String(length=80), nullable=False),
        sa.Column("prompt_version", sa.String(length=40), nullable=False),
        sa.Column("status", sa.Enum("Succeeded", "Failed", name="extraction_status_enum"), nullable=False),
        sa.Column("retry_count", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("prompt_tokens", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("completion_tokens", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("latency_ms", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("raw_response_json", mysql.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_extraction_attempts_invoice_id_invoices", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_extraction_attempts"),
        sa.UniqueConstraint("invoice_id", "attempt_no", name="uq_extraction_attempts_inv_attempt"),
        **MYSQL_TABLE_ARGS,
    )

    op.create_table(
        "invoice_lines",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("invoice_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("extraction_attempt_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("version_no", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("line_no", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("line_type", sa.Enum("ITEM", "ROUND_OFF", "ADDITIONAL_CHARGE", name="line_type_enum"), nullable=False),
        sa.Column("item_code", sa.String(length=60), nullable=True),
        sa.Column("item_name", sa.String(length=255), nullable=False),
        sa.Column("hsn_code", sa.String(length=8), nullable=True),
        sa.Column("qty", sa.DECIMAL(precision=14, scale=4), nullable=False),
        sa.Column("unit_price", sa.DECIMAL(precision=14, scale=4), nullable=False),
        sa.Column("gst_rate", sa.DECIMAL(precision=5, scale=2), nullable=False),
        sa.Column("taxable_amount", sa.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("tax_amount", sa.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("line_total", sa.DECIMAL(precision=14, scale=2), nullable=False),
        sa.Column("matched_po_line_id", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("match_confidence", sa.DECIMAL(precision=5, scale=2), nullable=True),
        sa.Column("is_human_corrected", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_invoice_lines_invoice_id_invoices", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["extraction_attempt_id"], ["extraction_attempts.id"], name="fk_invoice_lines_attempt_id_extraction_attempts"),
        sa.ForeignKeyConstraint(["matched_po_line_id"], ["po_lines.id"], name="fk_invoice_lines_matched_po_line_id_po_lines", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_invoice_lines"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_invoice_lines_invoice_active", "invoice_lines", ["invoice_id", "is_active"])
    op.create_index("ix_invoice_lines_matched_po_line", "invoice_lines", ["matched_po_line_id"])

    op.create_table(
        "extraction_field_evidence",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("extraction_attempt_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("invoice_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("field_path", sa.String(length=120), nullable=False),
        sa.Column("extracted_value", sa.Text(), nullable=True),
        sa.Column("page_number", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("supporting_quote", sa.Text(), nullable=True),
        sa.Column("grounding_status", sa.Enum("Verified", "Failed", "Missing", "HumanConfirmed", name="grounding_status_enum"), nullable=False),
        sa.Column("label_proximity_passed", sa.Boolean(), nullable=True),
        sa.Column("confidence_score", sa.DECIMAL(precision=5, scale=4), nullable=True),
        sa.Column("is_human_corrected", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("corrected_from_value", sa.Text(), nullable=True),
        sa.Column("verified_by", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("verified_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.ForeignKeyConstraint(["extraction_attempt_id"], ["extraction_attempts.id"], name="fk_efe_attempt_id_extraction_attempts", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_efe_invoice_id_invoices", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["verified_by"], ["users.id"], name="fk_efe_verified_by_users"),
        sa.PrimaryKeyConstraint("id", name="pk_extraction_field_evidence"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_extraction_field_evidence_inv_attempt", "extraction_field_evidence", ["invoice_id", "extraction_attempt_id"])

    op.create_table(
        "matching_runs",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("invoice_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("version_no", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("extraction_attempt_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("triggered_by", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("trigger_type", sa.Enum("Initial", "HumanCorrection", "MasterDataUpdate", "Reprocess", name="trigger_type_enum"), nullable=False),
        sa.Column("is_preliminary", sa.Boolean(), nullable=False),
        sa.Column("resulting_status", sa.Enum("Duplicate", "Needs Review", "Flagged", "Matched", name="matching_result_status_enum"), nullable=False),
        sa.Column("rules_version", sa.String(length=40), nullable=False),
        sa.Column("config_snapshot_json", mysql.JSON(), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_matching_runs_invoice_id_invoices", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["extraction_attempt_id"], ["extraction_attempts.id"], name="fk_matching_runs_attempt_id_extraction_attempts"),
        sa.ForeignKeyConstraint(["triggered_by"], ["users.id"], name="fk_matching_runs_triggered_by_users"),
        sa.PrimaryKeyConstraint("id", name="pk_matching_runs"),
        sa.UniqueConstraint("invoice_id", "version_no", name="uq_matching_runs_inv_version"),
        **MYSQL_TABLE_ARGS,
    )

    # Deferred pointer FKs on invoices
    op.create_foreign_key(
        "fk_invoices_current_extraction_attempt",
        "invoices",
        "extraction_attempts",
        ["current_extraction_attempt_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_invoices_current_matching_run",
        "invoices",
        "matching_runs",
        ["current_matching_run_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "matching_findings",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("matching_run_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("invoice_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("invoice_line_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("finding_code", sa.String(length=50), nullable=False),
        sa.Column("severity", sa.Enum("Blocker", "Warning", "Info", name="finding_severity_enum"), nullable=False),
        sa.Column("is_overridable", sa.Boolean(), nullable=False),
        sa.Column("expected_value", sa.String(length=255), nullable=True),
        sa.Column("actual_value", sa.String(length=255), nullable=True),
        sa.Column("amount_impact", sa.DECIMAL(precision=14, scale=2), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("related_invoice_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["matching_run_id"], ["matching_runs.id"], name="fk_matching_findings_run_id_matching_runs", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_matching_findings_invoice_id_invoices", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invoice_line_id"], ["invoice_lines.id"], name="fk_matching_findings_line_id_invoice_lines", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["related_invoice_id"], ["invoices.id"], name="fk_matching_findings_related_inv_invoices", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_matching_findings"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_matching_findings_run_id", "matching_findings", ["matching_run_id"])
    op.create_index("ix_matching_findings_inv_severity", "matching_findings", ["invoice_id", "severity"])

    op.create_table(
        "field_corrections",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("invoice_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("field_path", sa.String(length=120), nullable=False),
        sa.Column("previous_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column("previous_attempt_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("corrected_by", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_field_corrections_invoice_id_invoices", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["previous_attempt_id"], ["extraction_attempts.id"], name="fk_field_corrections_attempt_id_extraction_attempts"),
        sa.ForeignKeyConstraint(["corrected_by"], ["users.id"], name="fk_field_corrections_corrected_by_users"),
        sa.PrimaryKeyConstraint("id", name="pk_field_corrections"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_field_corrections_inv_created", "field_corrections", ["invoice_id", "created_at"])

    op.create_table(
        "blocker_overrides",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("invoice_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("matching_finding_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("reviewer_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("original_severity", sa.Enum("Blocker", name="override_orig_severity_enum"), nullable=False),
        sa.Column("overridden_status", sa.String(length=40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_note", sa.Text(), nullable=False),
        sa.Column("evidence_document_path", sa.String(length=512), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_blocker_overrides_invoice_id_invoices", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["matching_finding_id"], ["matching_findings.id"], name="fk_blocker_overrides_finding_id_matching_findings", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"], name="fk_blocker_overrides_reviewer_id_users"),
        sa.PrimaryKeyConstraint("id", name="pk_blocker_overrides"),
        sa.UniqueConstraint("matching_finding_id", name="uq_blocker_overrides_finding"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_blocker_overrides_invoice_id", "blocker_overrides", ["invoice_id"])

    op.create_table(
        "audit_chain_state",
        sa.Column(
            "id",
            mysql.TINYINT(unsigned=True),
            autoincrement=False,
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("current_sequence_no", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("current_head_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_audit_chain_state_singleton_row"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_chain_state"),
        **MYSQL_TABLE_ARGS,
    )

    op.create_table(
        "audit_events",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("sequence_no", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("invoice_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("actor_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("actor_role_snapshot", sa.String(length=80), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=60), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("before_json", mysql.JSON(), nullable=True),
        sa.Column("after_json", mysql.JSON(), nullable=True),
        sa.Column("prev_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("event_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_audit_events_invoice_id_invoices", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], name="fk_audit_events_actor_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_events"),
        sa.UniqueConstraint("sequence_no", name="uq_audit_events_sequence_no"),
        sa.UniqueConstraint("event_hash", name="uq_audit_events_event_hash"),
        **MYSQL_TABLE_ARGS,
    )
    op.create_index("ix_audit_events_inv_created", "audit_events", ["invoice_id", "created_at"])


def downgrade() -> None:
    op.drop_table("audit_events")
    op.drop_table("audit_chain_state")
    op.drop_table("blocker_overrides")
    op.drop_table("field_corrections")
    op.drop_table("matching_findings")

    op.drop_constraint("fk_invoices_current_matching_run", "invoices", type_="foreignkey")
    op.drop_constraint("fk_invoices_current_extraction_attempt", "invoices", type_="foreignkey")

    op.drop_table("matching_runs")
    op.drop_table("extraction_field_evidence")
    op.drop_table("invoice_lines")
    op.drop_table("extraction_attempts")
    op.drop_table("invoices")
    op.drop_table("uploaded_documents")
    op.drop_table("dn_lines")
    op.drop_table("delivery_notes")
    op.drop_table("po_lines")
    op.drop_table("purchase_orders")
    op.drop_table("hsn_rates")
    op.drop_table("vendors")
    op.drop_table("system_config")
    op.drop_table("user_sessions")
    op.drop_table("user_roles")
    op.drop_table("roles")
    op.drop_table("users")
