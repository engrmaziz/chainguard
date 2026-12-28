"""Deterministic urgency scoring and false-alarm triage."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.db.models import Severity
from app.nlp.extractor import parse_delay_days

# Weighted disruption severity scores (0.0 - 1.0)
DISRUPTION_WEIGHTS: dict[str, float] = {
    "factory fire": 0.95,
    "insolvency": 0.95,
    "bankruptcy": 0.95,
    "cyberattack": 0.90,
    "port strike": 0.85,
    "strike": 0.85,
    "production halt": 0.85,
    "power outage": 0.80,
    "customs hold": 0.75,
    "severe weather": 0.72,
    "quality hold": 0.70,
    "port congestion": 0.55,
    "shipping delay": 0.50,
    "minor weather": 0.30,
}

# Multilingual escalation & disruption keywords
ESCALATION_KEYWORDS: tuple[str, ...] = (
    # English
    "urgent",
    "critical",
    "immediate",
    "shutdown",
    "suspended",
    "halted",
    "force majeure",
    "blocked",
    "seized",
    "fire",
    "strike",
    "outage",
    "shortage",
    "stockout",
    "delayed",
    "delay",
    "embargo",
    "bankruptcy",
    "insolvency",
    "quarantine",
    "backlog",
    # Spanish
    "urgente",
    "crítico",
    "retenido",
    "aduana",
    "huelga",
    "retraso",
    "incendio",
    "paralizado",
    "suspendido",
    "bloqueado",
    # Mandarin
    "停电",
    "限电",
    "停产",
    "火灾",
    "罢工",
    "延误",
    "延迟",
    "扣留",
    "紧急",
    "台风",
    "拥堵",
    # German
    "streik",
    "verspätung",
    "ausfall",
    "brand",
    "zoll",
    "gesperrt",
    "dringend",
    "insolvenz",
    "stau",
    "stillstand",
)

# Non-disruptive news / false-alarm indicators
FALSE_ALARM_INDICATORS: tuple[str, ...] = (
    "tourism",
    "festival",
    "trade show",
    "expo opens",
    "ribbon cutting",
    "new park",
    "marathon",
    "cultural event",
    "quarterly earnings",
    "record revenue",
    "new headquarters",
    "charity gala",
    "no operational impact",
    "operations unaffected",
    "unaffected",
    "no disruption",
    "normal operations",
    "sports stadium",
    "real estate",
    "restaurant week",
    "film festival",
    "conference keynote",
)


@dataclass
class TriageResult:
    severity: Severity
    is_false_alarm: bool
    delay_days: int
    urgency_score: float
    reasons: list[str]


def evaluate_triage(
    raw_text: str,
    entities: list[dict[str, Any]],
    resolution_confidence: float,
    has_po_or_sku: bool = False,
) -> TriageResult:
    """
    Deterministically classify severity (LOW, MEDIUM, CRITICAL) and false-alarm status.
    """
    lower = raw_text.lower()
    reasons: list[str] = []

    delay_days = parse_delay_days(entities, raw_text)
    disruption_entities = [
        e for e in entities if e.get("label") == "disruption_type"
    ]
    has_disruption_entity = len(disruption_entities) > 0

    keyword_hits = [kw for kw in ESCALATION_KEYWORDS if kw in lower]
    false_alarm_hits = [fa for fa in FALSE_ALARM_INDICATORS if fa in lower]

    # False-alarm detector:
    # 1. Spec rule: no supplier/PO/SKU resolves above 0.45 confidence AND no disruption entity
    if resolution_confidence < 0.45 and not has_po_or_sku and not has_disruption_entity:
        reasons.append("No supplier/PO/SKU resolved above 0.45 and no disruption event detected")
        return TriageResult(
            severity=Severity.LOW,
            is_false_alarm=True,
            delay_days=0,
            urgency_score=0.0,
            reasons=reasons,
        )

    # 2. Explicit benign news / non-disruptive article with no disruption keywords or delay
    if false_alarm_hits and not has_disruption_entity and delay_days == 0 and len(keyword_hits) == 0:
        reasons.append(f"Benign news indicators detected: {', '.join(false_alarm_hits[:3])}")
        return TriageResult(
            severity=Severity.LOW,
            is_false_alarm=True,
            delay_days=0,
            urgency_score=0.05,
            reasons=reasons,
        )

    # 3. Also catch city/port news that mentions a location without any disruption or delay signal
    if not has_disruption_entity and delay_days == 0 and len(keyword_hits) == 0 and not has_po_or_sku:
        reasons.append("No operational disruption, delay, or PO impact detected in message")
        return TriageResult(
            severity=Severity.LOW,
            is_false_alarm=True,
            delay_days=0,
            urgency_score=0.05,
            reasons=reasons,
        )

    # Compute deterministic urgency score in [0.0, 1.0]
    score = 0.0

    # Delay days component (up to 0.45)
    if delay_days >= 14:
        score += 0.45
        reasons.append(f"Severe delay extracted: {delay_days} days")
    elif delay_days >= 7:
        score += 0.30
        reasons.append(f"Significant delay extracted: {delay_days} days")
    elif delay_days >= 3:
        score += 0.18
        reasons.append(f"Moderate delay extracted: {delay_days} days")
    elif delay_days > 0:
        score += 0.10
        reasons.append(f"Minor delay extracted: {delay_days} days")

    # Disruption type weight component (up to 0.45)
    max_disruption_weight = 0.0
    matched_type = ""
    for ent in disruption_entities:
        ent_text = str(ent.get("text", "")).lower()
        for dtype, weight in DISRUPTION_WEIGHTS.items():
            if dtype in ent_text or any(tok in ent_text for tok in dtype.split()):
                if weight > max_disruption_weight:
                    max_disruption_weight = weight
                    matched_type = dtype
    if max_disruption_weight == 0.0 and has_disruption_entity:
        max_disruption_weight = 0.55
        matched_type = str(disruption_entities[0].get("text", "disruption"))

    if max_disruption_weight > 0:
        score += max_disruption_weight * 0.45
        reasons.append(f"Disruption type '{matched_type}' (weight={max_disruption_weight:.2f})")

    # Multilingual escalation keywords component (up to 0.25)
    if keyword_hits:
        kw_boost = min(0.25, 0.08 * len(keyword_hits))
        score += kw_boost
        reasons.append(f"Escalation keywords: {', '.join(keyword_hits[:4])}")

    # Direct critical triggers
    if re.search(r"\b(factory fire|plant fire|insolvency|bankruptcy|force majeure|停产|火灾)\b", lower):
        score = max(score, 0.85)

    urgency_score = round(min(1.0, score), 4)

    if urgency_score >= 0.70 or delay_days >= 12:
        severity = Severity.CRITICAL
    elif urgency_score >= 0.38 or delay_days >= 5:
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW

    return TriageResult(
        severity=severity,
        is_false_alarm=False,
        delay_days=delay_days,
        urgency_score=urgency_score,
        reasons=reasons,
    )
