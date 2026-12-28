"""Gemini mitigation synthesis & expedite email drafter with token-bucket rate limiter and deterministic fallback."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from pydantic import BaseModel, Field

from app.config import get_settings
from app.engine.blast_radius import BlastRadiusResult

logger = logging.getLogger(__name__)


class MitigationSynthesis(BaseModel):
    """Strict Pydantic v2 structured output schema for Gemini mitigation synthesis."""

    executive_summary: str = Field(
        description="Concise 2-sentence executive summary of the disruption and financial impact."
    )
    recommended_option_id: str = Field(
        description="option_id of the top-ranked backup mitigation option, or 'MONITOR' if none."
    )
    rationale: str = Field(
        description="Concrete cost vs. stockout trade-off explaining why this mitigation is optimal."
    )
    expedite_email_subject: str = Field(
        description="Professional subject line for the backup supplier expedite request."
    )
    expedite_email_body: str = Field(
        description="Ready-to-send email to the backup supplier referencing affected POs and quantities."
    )


class AsyncTokenBucket:
    """Async token-bucket rate limiter capped at max_rpm requests per minute."""

    def __init__(self, max_rpm: int = 8) -> None:
        self.capacity = max(1, max_rpm)
        self.refill_rate = self.capacity / 60.0  # tokens per second
        self.tokens = float(self.capacity)
        self.last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self, timeout_seconds: float = 2.0) -> bool:
        """Attempt to acquire 1 token within timeout_seconds; returns False if rate-limited."""
        deadline = time.monotonic() + timeout_seconds
        while True:
            async with self._lock:
                now = time.monotonic()
                elapsed = now - self.last_refill
                self.tokens = min(
                    float(self.capacity),
                    self.tokens + elapsed * self.refill_rate,
                )
                self.last_refill = now

                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return True

                wait_needed = (1.0 - self.tokens) / self.refill_rate

            remaining = deadline - time.monotonic()
            if remaining <= 0 or wait_needed > remaining:
                return False
            await asyncio.sleep(min(wait_needed, remaining))


_rate_limiter: AsyncTokenBucket | None = None


def get_rate_limiter() -> AsyncTokenBucket:
    global _rate_limiter
    if _rate_limiter is None:
        settings = get_settings()
        _rate_limiter = AsyncTokenBucket(max_rpm=settings.llm_max_rpm)
    return _rate_limiter


def build_deterministic_fallback(
    raw_text: str,
    blast_radius: BlastRadiusResult,
    severity: str,
    tenant_name: str = "Supply Chain Operations",
) -> MitigationSynthesis:
    """
    Deterministic template-based mitigation & expedite email generator.
    Ensures zero downtime when GEMINI_API_KEY is unset or HTTP 429 occurs.
    """
    supplier_label = blast_radius.supplier_name or "Unresolved Supplier"
    rev_risk = blast_radius.revenue_at_risk_usd
    dts = blast_radius.days_to_stockout
    dts_str = f"{dts:.1f} days" if dts is not None else "unknown runway"
    po_list = ", ".join(p.po_number for p in blast_radius.affected_pos[:5]) or "Active POs"
    total_qty = sum(p.quantity for p in blast_radius.affected_pos)
    split_qty = max(1, int(total_qty * 0.5)) if total_qty > 0 else 500

    top_opt = blast_radius.backup_options[0] if blast_radius.backup_options else None

    if top_opt is not None:
        mode_label = "Air Freight" if top_opt.mode == "AIR_FREIGHT" else "Sea Freight"
        exec_summary = (
            f"{severity} disruption affecting {supplier_label} ({blast_radius.delay_days}-day delay) "
            f"exposes {len(blast_radius.affected_pos)} active POs and ${rev_risk:,.0f} in revenue at risk "
            f"with {dts_str} to stockout. "
            f"Immediate split-expedite via {top_opt.backup_supplier_name} ({mode_label}) is recommended "
            f"to protect ${max(0.0, top_opt.net_savings_usd):,.0f} in net margin."
        )
        rationale = (
            f"Splitting 50% of affected volume ({split_qty:,} units) to {top_opt.backup_supplier_name} "
            f"({top_opt.backup_erp_code}) via {mode_label} delivers in {top_opt.lead_time_days} days "
            f"at ${top_opt.total_mitigation_cost_usd:,.0f} total mitigation cost "
            f"(${top_opt.freight_cost_usd:,.0f} freight + ${top_opt.unit_cost_delta_usd:,.0f} unit delta), "
            f"yielding ${top_opt.net_savings_usd:,.0f} net savings versus absorbing the stockout."
        )
        subject = (
            f"URGENT EXPEDITE REQUEST: Split-Shipment ({mode_label}) for {po_list} — {tenant_name}"
        )
        po_lines = "\n".join(
            f"  - {p.po_number} | {p.sku_code} ({p.sku_name}): Expedite {max(1, p.quantity // 2):,} units (Original ETA: {p.expected_eta})"
            for p in blast_radius.affected_pos[:5]
        )
        if not po_lines:
            po_lines = f"  - Expedite buffer allocation: {split_qty:,} units"

        body = (
            f"Hello {top_opt.backup_supplier_name} Logistics & Sales Desk,\n\n"
            f"Due to an active {blast_radius.delay_days}-day supply disruption impacting our primary lane, "
            f"we are requesting an urgent {mode_label} split-expedite under backup agreement {top_opt.backup_erp_code}.\n\n"
            f"Affected Purchase Orders & Requested Split Quantities:\n{po_lines}\n\n"
            f"Target Delivery Window: {top_opt.lead_time_days} days via {mode_label}\n"
            f"Approved Freight Budget: ${top_opt.freight_cost_usd:,.0f} USD\n\n"
            f"Please confirm slot allocation, revised commercial invoice, and airway/bill-of-lading "
            f"booking reference within 4 hours so our procurement team can issue the split PO.\n\n"
            f"Best regards,\n"
            f"{tenant_name} — ChainGuard Exception Resolution Desk"
        )
        return MitigationSynthesis(
            executive_summary=exec_summary,
            recommended_option_id=top_opt.option_id,
            rationale=rationale,
            expedite_email_subject=subject,
            expedite_email_body=body,
        )

    # No backup supplier configured or unresolved supplier
    exec_summary = (
        f"{severity} supply chain alert flagged for manual operator review involving {supplier_label}. "
        f"Estimated exposure is ${rev_risk:,.0f} across {len(blast_radius.affected_pos)} POs ({dts_str} to stockout); "
        f"operator verification of supplier mapping is required before dispatching expedite orders."
    )
    rationale = (
        "No pre-qualified backup option yields positive net savings or supplier resolution confidence "
        "requires human confirmation. Verify the ERP supplier mapping to recalculate live backup options."
    )
    subject = f"ACTION REQUIRED: Supply Disruption Verification — {po_list}"
    body = (
        f"Hello Supplier Account Team,\n\n"
        f"We received the following disruption notice affecting {supplier_label}:\n"
        f"\"{raw_text[:280].strip()}\"\n\n"
        f"Please confirm current production status, revised vessel/flight ETD, and available partial shipment quantities "
        f"for {po_list} at your earliest convenience.\n\n"
        f"Regards,\n{tenant_name} — ChainGuard Exception Resolution Desk"
    )
    return MitigationSynthesis(
        executive_summary=exec_summary,
        recommended_option_id="MANUAL_REVIEW",
        rationale=rationale,
        expedite_email_subject=subject,
        expedite_email_body=body,
    )


DEFAULT_STABLE_GEMINI_MODEL = "gemini-2.5-flash"


async def synthesize_mitigation(
    raw_text: str,
    blast_radius: BlastRadiusResult,
    severity: str,
    tenant_name: str = "Apex Electronics Manufacturing",
    force_fallback: bool = False,
) -> tuple[MitigationSynthesis, bool]:
    """
    Generate structured mitigation & expedite email using Gemini (google-genai SDK)
    with token-bucket rate limiting and fast (<50ms) deterministic fallback on
    missing key, HTTP 400/404/429, or network error.

    Returns: (MitigationSynthesis, llm_invoked_live)
    """
    settings = get_settings()
    api_key = (settings.gemini_api_key or "").strip()

    if force_fallback or not api_key:
        return (
            build_deterministic_fallback(raw_text, blast_radius, severity, tenant_name),
            False,
        )

    limiter = get_rate_limiter()
    acquired = await limiter.acquire(timeout_seconds=0.05)
    if not acquired:
        logger.warning(
            "LLM rate limit (%d RPM) reached; falling back immediately to deterministic synthesis",
            settings.llm_max_rpm,
        )
        return (
            build_deterministic_fallback(raw_text, blast_radius, severity, tenant_name),
            False,
        )

    prompt = (
        "You are ChainGuard, an enterprise supply chain exception resolution engine.\n"
        "Analyze the disruption alert and deterministic ERP blast-radius data below, then return "
        "a structured mitigation recommendation and a ready-to-send expedite email.\n\n"
        f"Tenant: {tenant_name}\n"
        f"Severity: {severity}\n"
        f"Incoming Alert:\n{raw_text}\n\n"
        f"Deterministic Blast Radius & Ranked Backup Options (JSON):\n"
        f"{json.dumps(blast_radius.to_dict(), indent=2)}\n"
    )

    configured_model = (settings.gemini_model or "").strip() or DEFAULT_STABLE_GEMINI_MODEL

    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore

        def _invoke_model(model_name: str) -> str:
            # Disable slow SDK retry loops on 400/404/429 and enforce tight timeout
            http_opts = types.HttpOptions(
                timeout=4500,
                retry_options=types.HttpRetryOptions(attempts=1),
            )
            client = genai.Client(api_key=api_key, http_options=http_opts)
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=MitigationSynthesis,
                    temperature=0.2,
                ),
            )
            return resp.text or ""

        try:
            raw_json = await asyncio.to_thread(_invoke_model, configured_model)
        except Exception as first_exc:
            err_msg = str(first_exc)
            is_not_found = "404" in err_msg or "not found" in err_msg.lower()
            if is_not_found and configured_model != DEFAULT_STABLE_GEMINI_MODEL:
                logger.warning(
                    "Configured GEMINI_MODEL '%s' returned 404 (%s); retrying once with '%s'",
                    configured_model,
                    err_msg,
                    DEFAULT_STABLE_GEMINI_MODEL,
                )
                raw_json = await asyncio.to_thread(
                    _invoke_model, DEFAULT_STABLE_GEMINI_MODEL
                )
            else:
                raise

        parsed = MitigationSynthesis.model_validate_json(raw_json)
        return parsed, True
    except Exception as exc:
        logger.warning(
            "Gemini synthesis fallback triggered [%s]: %s",
            type(exc).__name__,
            exc,
        )
        return (
            build_deterministic_fallback(raw_text, blast_radius, severity, tenant_name),
            False,
        )
