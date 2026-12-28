"""Initial ChainGuard schema with pgvector, pg_trgm, and RLS.

Revision ID: 001_initial_schema
Revises: None
Create Date: 2026-12-28 00:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "tenants",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(100), nullable=False, unique=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )

    op.create_table(
        "suppliers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("erp_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("aliases", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("country", sa.String(100), nullable=False),
        sa.Column("primary_port", sa.String(120), nullable=False),
        sa.Column("lead_time_days", sa.Integer, nullable=False),
        sa.Column("reliability_score", sa.Float, nullable=False, server_default="0.9"),
        sa.Column("name_embedding", Vector(384), nullable=True),
        sa.UniqueConstraint("tenant_id", "erp_code", name="uq_suppliers_tenant_erp"),
    )
    op.create_index("ix_suppliers_tenant_id", "suppliers", ["tenant_id"])

    op.create_table(
        "backup_suppliers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "primary_supplier_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("suppliers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("erp_code", sa.String(64), nullable=False),
        sa.Column("country", sa.String(100), nullable=False),
        sa.Column("air_freight_lead_days", sa.Integer, nullable=False),
        sa.Column("air_freight_cost_usd", sa.Float, nullable=False),
        sa.Column("sea_freight_lead_days", sa.Integer, nullable=False),
        sa.Column("sea_freight_cost_usd", sa.Float, nullable=False),
        sa.Column("unit_cost_delta_pct", sa.Float, nullable=False),
    )
    op.create_index(
        "ix_backup_suppliers_tenant_primary",
        "backup_suppliers",
        ["tenant_id", "primary_supplier_id"],
    )

    op.create_table(
        "skus",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sku_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("current_stock", sa.Integer, nullable=False),
        sa.Column("daily_burn_rate", sa.Float, nullable=False),
        sa.Column("safety_stock_days", sa.Integer, nullable=False),
        sa.Column("unit_margin_usd", sa.Float, nullable=False),
        sa.UniqueConstraint("tenant_id", "sku_code", name="uq_skus_tenant_code"),
    )
    op.create_index("ix_skus_tenant_id", "skus", ["tenant_id"])

    op.create_table(
        "purchase_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("po_number", sa.String(64), nullable=False),
        sa.Column(
            "supplier_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("suppliers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "sku_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("skus.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("quantity", sa.Integer, nullable=False),
        sa.Column("expected_eta", sa.Date, nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="IN_TRANSIT"),
        sa.UniqueConstraint("tenant_id", "po_number", name="uq_po_tenant_number"),
    )
    op.create_index(
        "ix_po_tenant_supplier", "purchase_orders", ["tenant_id", "supplier_id"]
    )

    op.create_table(
        "disruption_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_type", sa.String(32), nullable=False, server_default="EMAIL"),
        sa.Column("raw_text", sa.Text, nullable=False),
        sa.Column("language", sa.String(16), nullable=False, server_default="en"),
        sa.Column(
            "extracted_entities", postgresql.JSONB, nullable=False, server_default="[]"
        ),
        sa.Column(
            "resolved_supplier_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("suppliers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "resolution_confidence", sa.Float, nullable=False, server_default="0.0"
        ),
        sa.Column("severity", sa.String(16), nullable=False, server_default="LOW"),
        sa.Column("days_to_stockout", sa.Float, nullable=True),
        sa.Column(
            "revenue_at_risk_usd", sa.Float, nullable=False, server_default="0.0"
        ),
        sa.Column(
            "routing_decision",
            sa.String(32),
            nullable=False,
            server_default="AUTO_LOGGED",
        ),
        sa.Column("recommended_action", postgresql.JSONB, nullable=True),
        sa.Column("drafted_email", sa.Text, nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="OPEN"),
        sa.Column(
            "processing_latency_ms", sa.Integer, nullable=False, server_default="0"
        ),
        sa.Column(
            "llm_invoked", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_events_tenant_risk",
        "disruption_events",
        ["tenant_id", "revenue_at_risk_usd"],
    )
    op.create_index(
        "ix_events_tenant_created", "disruption_events", ["tenant_id", "created_at"]
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "event_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("disruption_events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("actor", sa.String(32), nullable=False, server_default="SYSTEM"),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("details", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_audit_logs_tenant_created", "audit_logs", ["tenant_id", "created_at"]
    )

    # Enable RLS and create non-superuser role when privileges allow (safe on Neon Free)
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'chainguard_app') THEN
                CREATE ROLE chainguard_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
            END IF;
            GRANT USAGE ON SCHEMA public TO chainguard_app;
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO chainguard_app;
            GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO chainguard_app;
        EXCEPTION WHEN insufficient_privilege THEN
            RAISE NOTICE 'Skipping chainguard_app role setup due to insufficient_privilege';
        END
        $$;
        """
    )

    for tbl in (
        "suppliers",
        "backup_suppliers",
        "skus",
        "purchase_orders",
        "disruption_events",
        "audit_logs",
    ):
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation_policy ON {tbl}
            USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
            """
        )


def downgrade() -> None:
    for tbl in (
        "audit_logs",
        "disruption_events",
        "purchase_orders",
        "skus",
        "backup_suppliers",
        "suppliers",
        "tenants",
    ):
        op.drop_table(tbl)
