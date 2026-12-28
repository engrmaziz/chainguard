"""SQLAlchemy 2.0 ORM models for ChainGuard with pgvector and multi-tenant RLS."""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime, timezone
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all ChainGuard models."""


class POStatus(str, enum.Enum):
    IN_TRANSIT = "IN_TRANSIT"
    DELAYED = "DELAYED"
    SPLIT_EXPEDITED = "SPLIT_EXPEDITED"
    DELIVERED = "DELIVERED"


class SourceType(str, enum.Enum):
    EMAIL = "EMAIL"
    CARRIER_NOTE = "CARRIER_NOTE"
    NEWS = "NEWS"
    PDF_OCR = "PDF_OCR"


class Severity(str, enum.Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    CRITICAL = "CRITICAL"


class RoutingDecision(str, enum.Enum):
    AUTO_LOGGED = "AUTO_LOGGED"
    HITL_REVIEW = "HITL_REVIEW"
    FALSE_ALARM = "FALSE_ALARM"


class EventStatus(str, enum.Enum):
    OPEN = "OPEN"
    APPROVED = "APPROVED"
    EDITED = "EDITED"
    DISMISSED = "DISMISSED"


class AuditActor(str, enum.Enum):
    SYSTEM = "SYSTEM"
    OPERATOR = "OPERATOR"


class AuditAction(str, enum.Enum):
    INGESTED = "INGESTED"
    AUTO_LOGGED = "AUTO_LOGGED"
    ROUTED_HITL = "ROUTED_HITL"
    APPROVED = "APPROVED"
    EDITED_MAPPING = "EDITED_MAPPING"
    DISMISSED = "DISMISSED"


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class Supplier(Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "erp_code", name="uq_suppliers_tenant_erp"),
        Index("ix_suppliers_tenant_id", "tenant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    erp_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    aliases: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    country: Mapped[str] = mapped_column(String(100), nullable=False)
    primary_port: Mapped[str] = mapped_column(String(120), nullable=False)
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False)
    reliability_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.9)
    name_embedding: Mapped[list[float] | None] = mapped_column(
        Vector(384), nullable=True
    )

    backup_suppliers: Mapped[list[BackupSupplier]] = relationship(
        back_populates="primary_supplier", cascade="all, delete-orphan"
    )
    purchase_orders: Mapped[list[PurchaseOrder]] = relationship(
        back_populates="supplier"
    )


class BackupSupplier(Base):
    __tablename__ = "backup_suppliers"
    __table_args__ = (
        Index("ix_backup_suppliers_tenant_primary", "tenant_id", "primary_supplier_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    primary_supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("suppliers.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    erp_code: Mapped[str] = mapped_column(String(64), nullable=False)
    country: Mapped[str] = mapped_column(String(100), nullable=False)
    air_freight_lead_days: Mapped[int] = mapped_column(Integer, nullable=False)
    air_freight_cost_usd: Mapped[float] = mapped_column(Float, nullable=False)
    sea_freight_lead_days: Mapped[int] = mapped_column(Integer, nullable=False)
    sea_freight_cost_usd: Mapped[float] = mapped_column(Float, nullable=False)
    unit_cost_delta_pct: Mapped[float] = mapped_column(Float, nullable=False)

    primary_supplier: Mapped[Supplier] = relationship(back_populates="backup_suppliers")


class SKU(Base):
    __tablename__ = "skus"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sku_code", name="uq_skus_tenant_code"),
        Index("ix_skus_tenant_id", "tenant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    sku_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    current_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    daily_burn_rate: Mapped[float] = mapped_column(Float, nullable=False)
    safety_stock_days: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_margin_usd: Mapped[float] = mapped_column(Float, nullable=False)

    purchase_orders: Mapped[list[PurchaseOrder]] = relationship(back_populates="sku")


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "po_number", name="uq_po_tenant_number"),
        Index("ix_po_tenant_supplier", "tenant_id", "supplier_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    po_number: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("suppliers.id", ondelete="CASCADE"),
        nullable=False,
    )
    sku_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("skus.id", ondelete="CASCADE"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    expected_eta: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[POStatus] = mapped_column(
        Enum(POStatus, name="po_status_enum", native_enum=False),
        default=POStatus.IN_TRANSIT,
        nullable=False,
    )

    supplier: Mapped[Supplier] = relationship(back_populates="purchase_orders")
    sku: Mapped[SKU] = relationship(back_populates="purchase_orders")


class DisruptionEvent(Base):
    __tablename__ = "disruption_events"
    __table_args__ = (
        Index("ix_events_tenant_risk", "tenant_id", "revenue_at_risk_usd"),
        Index("ix_events_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    source_type: Mapped[SourceType] = mapped_column(
        Enum(SourceType, name="source_type_enum", native_enum=False),
        default=SourceType.EMAIL,
        nullable=False,
    )
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    extracted_entities: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    resolved_supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("suppliers.id", ondelete="SET NULL"),
        nullable=True,
    )
    resolution_confidence: Mapped[float] = mapped_column(
        Float, default=0.0, nullable=False
    )
    severity: Mapped[Severity] = mapped_column(
        Enum(Severity, name="severity_enum", native_enum=False),
        default=Severity.LOW,
        nullable=False,
    )
    days_to_stockout: Mapped[float | None] = mapped_column(Float, nullable=True)
    revenue_at_risk_usd: Mapped[float] = mapped_column(
        Float, default=0.0, nullable=False
    )
    routing_decision: Mapped[RoutingDecision] = mapped_column(
        Enum(RoutingDecision, name="routing_decision_enum", native_enum=False),
        default=RoutingDecision.AUTO_LOGGED,
        nullable=False,
    )
    recommended_action: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    drafted_email: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[EventStatus] = mapped_column(
        Enum(EventStatus, name="event_status_enum", native_enum=False),
        default=EventStatus.OPEN,
        nullable=False,
    )
    processing_latency_ms: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    llm_invoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    resolved_supplier: Mapped[Supplier | None] = relationship()
    audit_logs: Mapped[list[AuditLog]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("disruption_events.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor: Mapped[AuditActor] = mapped_column(
        Enum(AuditActor, name="audit_actor_enum", native_enum=False),
        default=AuditActor.SYSTEM,
        nullable=False,
    )
    action: Mapped[AuditAction] = mapped_column(
        Enum(AuditAction, name="audit_action_enum", native_enum=False),
        nullable=False,
    )
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    event: Mapped[DisruptionEvent] = relationship(back_populates="audit_logs")
