"""Deterministic Blast-Radius Engine and Backup Supplier Mitigation Ranker."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BackupSupplier, POStatus, PurchaseOrder, SKU, Supplier


@dataclass
class AffectedPOImpact:
    po_id: str
    po_number: str
    sku_code: str
    sku_name: str
    quantity: int
    expected_eta: str
    delayed_eta: str
    current_stock: int
    daily_burn_rate: float
    unit_margin_usd: float
    days_to_stockout: float
    stockout_gap_days: float
    revenue_at_risk_usd: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "po_id": self.po_id,
            "po_number": self.po_number,
            "sku_code": self.sku_code,
            "sku_name": self.sku_name,
            "quantity": self.quantity,
            "expected_eta": self.expected_eta,
            "delayed_eta": self.delayed_eta,
            "current_stock": self.current_stock,
            "daily_burn_rate": round(self.daily_burn_rate, 2),
            "unit_margin_usd": round(self.unit_margin_usd, 2),
            "days_to_stockout": round(self.days_to_stockout, 2),
            "stockout_gap_days": round(self.stockout_gap_days, 2),
            "revenue_at_risk_usd": round(self.revenue_at_risk_usd, 2),
        }


@dataclass
class BackupOption:
    option_id: str
    backup_supplier_id: str
    backup_supplier_name: str
    backup_erp_code: str
    country: str
    mode: str  # "AIR_FREIGHT" or "SEA_FREIGHT"
    lead_time_days: int
    freight_cost_usd: float
    unit_cost_delta_usd: float
    unit_cost_delta_pct: float
    total_mitigation_cost_usd: float
    residual_risk_usd: float
    net_savings_usd: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "option_id": self.option_id,
            "backup_supplier_id": self.backup_supplier_id,
            "backup_supplier_name": self.backup_supplier_name,
            "backup_erp_code": self.backup_erp_code,
            "country": self.country,
            "mode": self.mode,
            "lead_time_days": self.lead_time_days,
            "freight_cost_usd": round(self.freight_cost_usd, 2),
            "unit_cost_delta_usd": round(self.unit_cost_delta_usd, 2),
            "unit_cost_delta_pct": round(self.unit_cost_delta_pct, 2),
            "total_mitigation_cost_usd": round(self.total_mitigation_cost_usd, 2),
            "residual_risk_usd": round(self.residual_risk_usd, 2),
            "net_savings_usd": round(self.net_savings_usd, 2),
        }


@dataclass
class BlastRadiusResult:
    supplier_id: str | None
    supplier_name: str | None
    supplier_erp_code: str | None
    delay_days: int
    days_to_stockout: float | None
    revenue_at_risk_usd: float
    affected_pos: list[AffectedPOImpact] = field(default_factory=list)
    backup_options: list[BackupOption] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "supplier_id": self.supplier_id,
            "supplier_name": self.supplier_name,
            "supplier_erp_code": self.supplier_erp_code,
            "delay_days": self.delay_days,
            "days_to_stockout": round(self.days_to_stockout, 2)
            if self.days_to_stockout is not None
            else None,
            "revenue_at_risk_usd": round(self.revenue_at_risk_usd, 2),
            "affected_pos_count": len(self.affected_pos),
            "affected_pos": [p.to_dict() for p in self.affected_pos],
            "backup_options": [b.to_dict() for b in self.backup_options],
        }


async def calculate_blast_radius(
    session: AsyncSession,
    supplier: Supplier | None,
    delay_days: int,
    today: date | None = None,
) -> BlastRadiusResult:
    """
    Deterministically compute SKU stockout exposure, revenue at risk,
    and rank backup supplier Air/Sea freight mitigations by Net Savings.
    """
    if supplier is None:
        return BlastRadiusResult(
            supplier_id=None,
            supplier_name=None,
            supplier_erp_code=None,
            delay_days=delay_days,
            days_to_stockout=None,
            revenue_at_risk_usd=0.0,
        )

    ref_today = today or date.today()
    effective_delay = max(delay_days, 1)

    stmt = (
        select(PurchaseOrder, SKU)
        .join(SKU, PurchaseOrder.sku_id == SKU.id)
        .where(
            PurchaseOrder.tenant_id == supplier.tenant_id,
            SKU.tenant_id == supplier.tenant_id,
            PurchaseOrder.supplier_id == supplier.id,
            PurchaseOrder.status.in_([POStatus.IN_TRANSIT, POStatus.DELAYED]),
        )
        .order_by(PurchaseOrder.expected_eta.asc())
    )
    rows = (await session.execute(stmt)).all()

    affected_pos: list[AffectedPOImpact] = []
    min_days_to_stockout: float | None = None
    total_revenue_at_risk = 0.0
    total_affected_order_value = 0.0

    for po, sku in rows:
        burn = max(float(sku.daily_burn_rate), 0.1)
        days_to_stockout = float(sku.current_stock) / burn
        delayed_eta = po.expected_eta + timedelta(days=effective_delay)
        days_until_arrival = (delayed_eta - ref_today).days
        stockout_gap_days = max(0.0, float(days_until_arrival) - days_to_stockout)
        rev_at_risk = stockout_gap_days * burn * float(sku.unit_margin_usd)

        if min_days_to_stockout is None or days_to_stockout < min_days_to_stockout:
            min_days_to_stockout = days_to_stockout

        total_revenue_at_risk += rev_at_risk
        # Approximate procurement value for unit cost delta calculation
        total_affected_order_value += float(po.quantity) * max(
            float(sku.unit_margin_usd) * 0.65, 5.0
        )

        affected_pos.append(
            AffectedPOImpact(
                po_id=str(po.id),
                po_number=po.po_number,
                sku_code=sku.sku_code,
                sku_name=sku.name,
                quantity=po.quantity,
                expected_eta=po.expected_eta.isoformat(),
                delayed_eta=delayed_eta.isoformat(),
                current_stock=sku.current_stock,
                daily_burn_rate=burn,
                unit_margin_usd=float(sku.unit_margin_usd),
                days_to_stockout=days_to_stockout,
                stockout_gap_days=stockout_gap_days,
                revenue_at_risk_usd=rev_at_risk,
            )
        )

    # Query backup suppliers and rank Air vs Sea options by Net Savings
    backup_stmt = select(BackupSupplier).where(
        BackupSupplier.tenant_id == supplier.tenant_id,
        BackupSupplier.primary_supplier_id == supplier.id,
    )
    backups = (await session.execute(backup_stmt)).scalars().all()

    backup_options: list[BackupOption] = []
    for b in backups:
        # Unit cost delta applies to expedited split volume (assume 50% split expedite)
        unit_cost_delta_usd = (
            total_affected_order_value * 0.5 * (float(b.unit_cost_delta_pct) / 100.0)
        )

        for mode, lead_days, freight_cost in (
            ("AIR_FREIGHT", b.air_freight_lead_days, float(b.air_freight_cost_usd)),
            ("SEA_FREIGHT", b.sea_freight_lead_days, float(b.sea_freight_cost_usd)),
        ):
            # Residual risk if backup lead_days still exceeds days_to_stockout
            residual_risk = 0.0
            for po_imp in affected_pos:
                residual_gap = max(0.0, float(lead_days) - po_imp.days_to_stockout)
                residual_risk += (
                    residual_gap * po_imp.daily_burn_rate * po_imp.unit_margin_usd
                )
            avoided_risk = max(0.0, total_revenue_at_risk - residual_risk)
            total_cost = freight_cost + unit_cost_delta_usd
            net_savings = avoided_risk - total_cost

            option_id = f"{b.erp_code}_{mode.lower()}"
            backup_options.append(
                BackupOption(
                    option_id=option_id,
                    backup_supplier_id=str(b.id),
                    backup_supplier_name=b.name,
                    backup_erp_code=b.erp_code,
                    country=b.country,
                    mode=mode,
                    lead_time_days=lead_days,
                    freight_cost_usd=freight_cost,
                    unit_cost_delta_usd=unit_cost_delta_usd,
                    unit_cost_delta_pct=float(b.unit_cost_delta_pct),
                    total_mitigation_cost_usd=total_cost,
                    residual_risk_usd=residual_risk,
                    net_savings_usd=net_savings,
                )
            )

    backup_options.sort(key=lambda o: o.net_savings_usd, reverse=True)

    return BlastRadiusResult(
        supplier_id=str(supplier.id),
        supplier_name=supplier.name,
        supplier_erp_code=supplier.erp_code,
        delay_days=effective_delay,
        days_to_stockout=min_days_to_stockout,
        revenue_at_risk_usd=round(total_revenue_at_risk, 2),
        affected_pos=affected_pos,
        backup_options=backup_options,
    )
