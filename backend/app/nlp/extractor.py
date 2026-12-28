"""CPU-optimized GLiNER2.5 entity extractor with deterministic regex post-processing."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, asdict
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

EXTRACTION_LABELS: list[str] = [
    "supplier_name",
    "location_port",
    "po_number",
    "sku_code",
    "delay_days",
    "disruption_type",
]

# Regex patterns for high-precision structured supply-chain entities
PO_REGEX = re.compile(r"\bPO[-\s]?\d{4,8}\b", re.IGNORECASE)
SKU_REGEX = re.compile(r"\bSKU[-\s]?[A-Z0-9]{2,6}(?:-[A-Z0-9]{2,6})?\b", re.IGNORECASE)
DELAY_REGEX = re.compile(
    r"\b(\d{1,3})\s*(?:-\s*\d{1,3}\s*)?(?:calendar\s+|business\s+|working\s+)?(days?|weeks?|wks?|d[ií]as?|semanas?|Tage?n?|Wochen?)\b"
    r"|(\d{1,3})\s*(天|周|星期)",
    re.IGNORECASE,
)

DISRUPTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:factory\s+fire|plant\s+fire|warehouse\s+fire|fire\s+outbreak|火灾|incendio|Brand)\b", re.IGNORECASE), "factory fire"),
    (re.compile(r"\b(?:port\s+strike|labor\s+strike|dockworkers?\s+strike|union\s+strike|strike|Streik|huelga|罢工)\b", re.IGNORECASE), "port strike"),
    (re.compile(r"\b(?:customs\s+hold|customs\s+inspection|retenci[oó]n\s+aduanera|retenido\s+en\s+aduana|aduana|Zoll|海关扣留)\b", re.IGNORECASE), "customs hold"),
    (re.compile(r"\b(?:power\s+outage|blackout|grid\s+failure|electricity\s+rationing|停电|限电|Stromausfall|apag[oó]n)\b", re.IGNORECASE), "power outage"),
    (re.compile(r"\b(?:insolvency|bankruptcy|chapter\s+11|receivership|Insolvenz|quiebra|破产)\b", re.IGNORECASE), "insolvency"),
    (re.compile(r"\b(?:typhoon|hurricane|cyclone|flooding|flood|earthquake|severe\s+weather|storm|台风|洪水|Sturm)\b", re.IGNORECASE), "severe weather"),
    (re.compile(r"\b(?:port\s+congestion|vessel\s+congestion|container\s+backlog|berth\s+delay|congestion|Stau|congesti[oó]n|拥堵)\b", re.IGNORECASE), "port congestion"),
    (re.compile(r"\b(?:equipment\s+failure|machine\s+breakdown|line\s+shutdown|production\s+halt|halt|停产|Ausfall)\b", re.IGNORECASE), "production halt"),
    (re.compile(r"\b(?:cyber\s*attack|ransomware|erp\s+outage|system\s+breach)\b", re.IGNORECASE), "cyberattack"),
    (re.compile(r"\b(?:quality\s+hold|quarantine|recall|defect|batch\s+failure)\b", re.IGNORECASE), "quality hold"),
    (re.compile(r"\b(?:shipping\s+delay|transit\s+delay|vessel\s+delay|carrier\s+delay|delayed|retraso|Versp[aä]tung|延迟|延误)\b", re.IGNORECASE), "shipping delay"),
]


@dataclass
class ExtractedEntity:
    text: str
    label: str
    start: int
    end: int
    score: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def detect_language(text: str) -> str:
    """Lightweight deterministic language detector for en, es, zh, de."""
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh"
    lower = text.lower()
    es_hits = sum(
        1
        for w in ("aduana", "retraso", "días", "envío", "puerto", "retenido", "proveedor", "huelga", "semana")
        if w in lower
    )
    de_hits = sum(
        1
        for w in ("hafen", "streik", "verspätung", "tage", "lieferung", "zoll", "ausfall", "wochen", "werk")
        if w in lower
    )
    if es_hits >= 2:
        return "es"
    if de_hits >= 2:
        return "de"
    return "en"


def parse_delay_days(entities: list[dict[str, Any]], raw_text: str) -> int:
    """Extract numeric delay in days from entities or raw text."""
    candidates: list[int] = []

    def _extract_from_str(s: str) -> None:
        for m in DELAY_REGEX.finditer(s):
            if m.group(1) and m.group(2):
                val = int(m.group(1))
                unit = m.group(2).lower()
                if unit.startswith(("week", "wk", "semana", "woche")):
                    val *= 7
                candidates.append(val)
            elif m.group(3) and m.group(4):
                val = int(m.group(3))
                unit = m.group(4)
                if unit in ("周", "星期"):
                    val *= 7
                candidates.append(val)

    for ent in entities:
        if ent.get("label") == "delay_days":
            _extract_from_str(str(ent.get("text", "")))

    if not candidates:
        _extract_from_str(raw_text)

    if not candidates:
        return 0
    # Use the maximum reported delay if multiple conflicting ETAs appear
    return min(max(candidates), 120)


class ChainGuardExtractor:
    """Singleton wrapper around GLiNER2.5 with regex post-processing."""

    def __init__(self) -> None:
        self._model: Any = None
        self._model_name: str = "regex-fallback"
        self._loaded: bool = False

    def load(self) -> None:
        """Load GLiNER model once on CPU with graceful fallback chain."""
        if self._loaded:
            return
        self._loaded = True
        settings = get_settings()
        candidates = [
            settings.gliner_model,
            settings.gliner_fallback_model,
            "urchade/gliner_multi-v2.1",
            "urchade/gliner_small-v2.1",
        ]
        # Deduplicate while preserving order
        seen: set[str] = set()
        ordered_candidates = [m for m in candidates if m and not (m in seen or seen.add(m))]

        try:
            from gliner import GLiNER  # type: ignore
        except Exception as exc:
            logger.warning("GLiNER package unavailable (%s); using regex extractor", exc)
            return

        for model_id in ordered_candidates:
            try:
                logger.info("Loading GLiNER model: %s (CPU)", model_id)
                self._model = GLiNER.from_pretrained(model_id)
                self._model_name = model_id
                logger.info("Successfully loaded GLiNER model: %s", model_id)
                return
            except Exception as exc:
                logger.warning("Failed to load GLiNER model %s: %s", model_id, exc)

        logger.warning("All GLiNER models failed to load; running regex/heuristic extractor")

    @property
    def model_name(self) -> str:
        return self._model_name

    def extract(self, text: str, threshold: float = 0.35) -> list[dict[str, Any]]:
        """Extract supply-chain entities with exact character spans and scores."""
        self.load()
        raw_entities: list[ExtractedEntity] = []

        # 1. GLiNER neural NER pass
        if self._model is not None and text.strip():
            try:
                preds = self._model.predict_entities(
                    text, EXTRACTION_LABELS, threshold=threshold
                )
                for p in preds:
                    start = int(p.get("start", 0))
                    end = int(p.get("end", 0))
                    if 0 <= start < end <= len(text):
                        raw_entities.append(
                            ExtractedEntity(
                                text=text[start:end],
                                label=str(p["label"]),
                                start=start,
                                end=end,
                                score=round(float(p.get("score", 0.5)), 4),
                            )
                        )
            except Exception as exc:
                logger.warning("GLiNER inference error: %s", exc)

        # 2. Deterministic regex post-processing for PO numbers, SKUs, delay days, disruption types
        for m in PO_REGEX.finditer(text):
            raw_entities.append(
                ExtractedEntity(
                    text=m.group(0),
                    label="po_number",
                    start=m.start(),
                    end=m.end(),
                    score=0.99,
                )
            )

        for m in SKU_REGEX.finditer(text):
            raw_entities.append(
                ExtractedEntity(
                    text=m.group(0),
                    label="sku_code",
                    start=m.start(),
                    end=m.end(),
                    score=0.99,
                )
            )

        for m in DELAY_REGEX.finditer(text):
            raw_entities.append(
                ExtractedEntity(
                    text=m.group(0),
                    label="delay_days",
                    start=m.start(),
                    end=m.end(),
                    score=0.96,
                )
            )

        for pattern, _canonical in DISRUPTION_PATTERNS:
            for m in pattern.finditer(text):
                raw_entities.append(
                    ExtractedEntity(
                        text=m.group(0),
                        label="disruption_type",
                        start=m.start(),
                        end=m.end(),
                        score=0.92,
                    )
                )

        # 3. Deduplicate overlapping spans (keep higher score, then longer span)
        deduped = self._deduplicate_spans(raw_entities)
        return [e.to_dict() for e in deduped]

    @staticmethod
    def _deduplicate_spans(entities: list[ExtractedEntity]) -> list[ExtractedEntity]:
        """Resolve overlapping spans while keeping highest-confidence non-overlapping spans."""
        sorted_ents = sorted(
            entities,
            key=lambda e: (-e.score, -(e.end - e.start), e.start),
        )
        accepted: list[ExtractedEntity] = []
        for ent in sorted_ents:
            overlaps = any(
                not (ent.end <= a.start or ent.start >= a.end) for a in accepted
            )
            if not overlaps:
                accepted.append(ent)
        accepted.sort(key=lambda e: e.start)
        return accepted


_extractor_singleton: ChainGuardExtractor | None = None


def get_extractor() -> ChainGuardExtractor:
    """Return global singleton extractor."""
    global _extractor_singleton
    if _extractor_singleton is None:
        _extractor_singleton = ChainGuardExtractor()
    return _extractor_singleton
