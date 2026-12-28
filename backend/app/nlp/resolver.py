"""Dual-mode Entity Resolution:
- NLP_MODE=serverless: PostgreSQL pg_trgm similarity() + word_similarity() + exact PO/SKU lookup (zero PyTorch).
- NLP_MODE=local_ml: Hybrid pg_trgm lexical + pgvector dense cosine RRF (k=60).
"""

from __future__ import annotations

import hashlib
import logging
import math
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import PurchaseOrder, SKU, Supplier

logger = logging.getLogger(__name__)

RRF_K = 60


@dataclass
class ResolutionCandidate:
    supplier_id: uuid.UUID
    erp_code: str
    name: str
    country: str
    primary_port: str
    lexical_score: float
    vector_score: float
    rrf_score: float
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "supplier_id": str(self.supplier_id),
            "erp_code": self.erp_code,
            "name": self.name,
            "country": self.country,
            "primary_port": self.primary_port,
            "lexical_score": round(self.lexical_score, 4),
            "vector_score": round(self.vector_score, 4),
            "rrf_score": round(self.rrf_score, 6),
            "confidence": round(self.confidence, 4),
        }


class EmbeddingService:
    """Lazy CPU embedding service backed by BAAI/bge-small-en-v1.5 (local_ml only)."""

    def __init__(self) -> None:
        self._model: Any = None
        self._loaded: bool = False
        self._model_name: str = "disabled-serverless"

    def load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        settings = get_settings()
        if settings.effective_nlp_mode != "local_ml":
            self._model = None
            self._model_name = "disabled-serverless"
            return

        try:
            from sentence_transformers import SentenceTransformer  # type: ignore

            logger.info("Loading embedding model: %s (CPU)", settings.embedding_model)
            self._model = SentenceTransformer(settings.embedding_model, device="cpu")
            self._model_name = settings.embedding_model
            logger.info("Loaded embedding model: %s", settings.embedding_model)
        except Exception as exc:
            logger.warning(
                "SentenceTransformer unavailable (%s); using deterministic hash embeddings",
                exc,
            )
            self._model_name = "hash-fallback"

    def embed(self, text_input: str) -> list[float]:
        """Return a normalized 384-dim float vector."""
        self.load()
        cleaned = (text_input or "").strip()
        if not cleaned:
            return [0.0] * 384
        if self._model is not None:
            vec = self._model.encode(cleaned, normalize_embeddings=True)
            return [float(x) for x in vec.tolist()]
        return self._fallback_hash_embed(cleaned)

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of strings efficiently on CPU."""
        self.load()
        if not texts:
            return []
        if self._model is not None:
            vecs = self._model.encode(texts, normalize_embeddings=True, batch_size=32)
            return [[float(x) for x in v.tolist()] for v in vecs]
        return [self._fallback_hash_embed(t) for t in texts]

    @staticmethod
    def _fallback_hash_embed(text_input: str) -> list[float]:
        """Deterministic 384-dim n-gram hash embedding fallback."""
        vec = [0.0] * 384
        lower = text_input.lower()
        tokens = [lower[i : i + 3] for i in range(max(1, len(lower) - 2))]
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:2], "big") % 384
            sign = 1.0 if digest[2] % 2 == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


_embedder_singleton: EmbeddingService | None = None


def get_embedder() -> EmbeddingService:
    global _embedder_singleton
    if _embedder_singleton is None:
        _embedder_singleton = EmbeddingService()
    return _embedder_singleton


def _format_pgvector(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


async def resolve_supplier(
    session: AsyncSession,
    entities: list[dict[str, Any]],
    raw_text: str,
    tenant_id: uuid.UUID | None = None,
) -> tuple[Supplier | None, float, list[dict[str, Any]]]:
    """
    Entity resolution supporting both serverless (pg_trgm similarity + word_similarity)
    and local_ml (pg_trgm + pgvector RRF) with explicit defense-in-depth tenant_id filtering.
    """
    settings = get_settings()
    is_serverless = settings.effective_nlp_mode != "local_ml"

    po_mentions = [
        e["text"].upper().replace(" ", "-")
        for e in entities
        if e.get("label") == "po_number"
    ]
    supplier_mentions = [
        e["text"].strip()
        for e in entities
        if e.get("label") == "supplier_name" and len(e["text"].strip()) >= 2
    ]
    port_mentions = [
        e["text"].strip()
        for e in entities
        if e.get("label") == "location_port" and len(e["text"].strip()) >= 2
    ]
    sku_mentions = [
        e["text"].upper().replace(" ", "-")
        for e in entities
        if e.get("label") == "sku_code"
    ]

    # Step 0: Direct PO anchor (deterministic ERP match)
    if po_mentions:
        po_stmt = (
            select(PurchaseOrder, Supplier)
            .join(Supplier, PurchaseOrder.supplier_id == Supplier.id)
            .where(PurchaseOrder.po_number.in_(po_mentions))
        )
        if tenant_id is not None:
            po_stmt = po_stmt.where(
                PurchaseOrder.tenant_id == tenant_id,
                Supplier.tenant_id == tenant_id,
            )
        po_res = await session.execute(po_stmt)
        row = po_res.first()
        if row is not None:
            _po, sup = row
            cand = ResolutionCandidate(
                supplier_id=sup.id,
                erp_code=sup.erp_code,
                name=sup.name,
                country=sup.country,
                primary_port=sup.primary_port,
                lexical_score=1.0,
                vector_score=1.0,
                rrf_score=2.0 / (RRF_K + 1),
                confidence=0.98,
            )
            return sup, 0.98, [cand.to_dict()]

    # Build query string
    if supplier_mentions:
        query_text = " ".join(supplier_mentions[:2])
        is_port_only = False
    elif sku_mentions:
        sku_stmt = (
            select(Supplier)
            .join(PurchaseOrder, PurchaseOrder.supplier_id == Supplier.id)
            .join(SKU, PurchaseOrder.sku_id == SKU.id)
            .where(SKU.sku_code.in_(sku_mentions))
        )
        if tenant_id is not None:
            sku_stmt = sku_stmt.where(
                Supplier.tenant_id == tenant_id,
                PurchaseOrder.tenant_id == tenant_id,
                SKU.tenant_id == tenant_id,
            )
        sku_sup = (await session.execute(sku_stmt.limit(1))).scalar_one_or_none()
        if sku_sup is not None:
            cand = ResolutionCandidate(
                supplier_id=sku_sup.id,
                erp_code=sku_sup.erp_code,
                name=sku_sup.name,
                country=sku_sup.country,
                primary_port=sku_sup.primary_port,
                lexical_score=0.95,
                vector_score=0.90,
                rrf_score=2.0 / (RRF_K + 1),
                confidence=0.92,
            )
            return sku_sup, 0.92, [cand.to_dict()]
        query_text = raw_text[:200].strip()
        is_port_only = False
    elif port_mentions:
        query_text = raw_text[:200].strip()
        is_port_only = False
    else:
        query_text = raw_text[:200].strip()
        is_port_only = False

    if not query_text:
        return None, 0.0, []

    tenant_clause = "WHERE s.tenant_id = :tenant_id" if tenant_id is not None else ""
    tenant_and_clause = "AND s.tenant_id = :tenant_id" if tenant_id is not None else ""

    # Step 1: Lexical search via pg_trgm similarity() + word_similarity() across name, aliases, erp_code
    lexical_sql = text(
        f"""
        SELECT
            s.id,
            s.erp_code,
            s.name,
            s.country,
            s.primary_port,
            GREATEST(
                similarity(lower(s.name), lower(:q)),
                word_similarity(lower(s.name), lower(:q)) * 0.92,
                similarity(lower(s.erp_code), lower(:q)),
                COALESCE(
                    (
                        SELECT MAX(
                            GREATEST(
                                similarity(lower(alias_val), lower(:q)),
                                word_similarity(lower(alias_val), lower(:q)) * 0.95
                            )
                        )
                        FROM jsonb_array_elements_text(s.aliases) AS alias_val
                        WHERE length(alias_val) >= 4
                    ),
                    0.0
                ),
                CASE WHEN :allow_port THEN similarity(lower(s.primary_port), lower(:q)) * 0.72 ELSE 0.0 END
            ) AS lex_score
        FROM suppliers s
        {tenant_clause}
        ORDER BY lex_score DESC
        LIMIT 5
        """
    )
    lex_params: dict[str, Any] = {"q": query_text, "allow_port": is_port_only}
    if tenant_id is not None:
        lex_params["tenant_id"] = tenant_id
    lex_rows = (await session.execute(lexical_sql, lex_params)).mappings().all()

    async def _fetch_supplier(sup_id: uuid.UUID) -> Supplier | None:
        s_stmt = select(Supplier).where(Supplier.id == sup_id)
        if tenant_id is not None:
            s_stmt = s_stmt.where(Supplier.tenant_id == tenant_id)
        return (await session.execute(s_stmt)).scalar_one_or_none()

    # Serverless fast path: pg_trgm lexical + word_similarity only (zero PyTorch)
    if is_serverless:
        if not lex_rows:
            return None, 0.0, []
        candidates: list[ResolutionCandidate] = []
        for rank, row in enumerate(lex_rows, start=1):
            lex = float(row["lex_score"] or 0.0)
            rrf = 1.0 / (RRF_K + rank)
            if is_port_only:
                conf = min(0.70, lex * 0.85)
            else:
                conf = min(0.98, lex)
            candidates.append(
                ResolutionCandidate(
                    supplier_id=row["id"],
                    erp_code=row["erp_code"],
                    name=row["name"],
                    country=row["country"],
                    primary_port=row["primary_port"],
                    lexical_score=lex,
                    vector_score=0.0,
                    rrf_score=rrf,
                    confidence=round(conf, 4),
                )
            )

        best = candidates[0]
        best_supplier = (
            await _fetch_supplier(best.supplier_id)
            if best.confidence >= 0.40
            else None
        )
        return best_supplier, best.confidence, [c.to_dict() for c in candidates]

    # Local ML path: Step 2 Dense vector search via pgvector cosine distance (<=>)
    query_vec = get_embedder().embed(query_text)
    vec_literal = _format_pgvector(query_vec)
    vector_sql = text(
        f"""
        SELECT
            s.id,
            s.erp_code,
            s.name,
            s.country,
            s.primary_port,
            GREATEST(0.0, 1.0 - (s.name_embedding <=> CAST(:qvec AS vector))) AS vec_score
        FROM suppliers s
        WHERE s.name_embedding IS NOT NULL
        {tenant_and_clause}
        ORDER BY s.name_embedding <=> CAST(:qvec AS vector) ASC
        LIMIT 5
        """
    )
    vec_params: dict[str, Any] = {"qvec": vec_literal}
    if tenant_id is not None:
        vec_params["tenant_id"] = tenant_id
    vec_rows = (await session.execute(vector_sql, vec_params)).mappings().all()

    # Step 3: Reciprocal Rank Fusion (RRF, k=60)
    fused: dict[uuid.UUID, dict[str, Any]] = {}

    for rank, row in enumerate(lex_rows, start=1):
        sid = row["id"]
        entry = fused.setdefault(
            sid,
            {
                "supplier_id": sid,
                "erp_code": row["erp_code"],
                "name": row["name"],
                "country": row["country"],
                "primary_port": row["primary_port"],
                "lexical_score": 0.0,
                "vector_score": 0.0,
                "rrf_score": 0.0,
            },
        )
        entry["lexical_score"] = float(row["lex_score"] or 0.0)
        if entry["lexical_score"] > 0.05:
            entry["rrf_score"] += 1.0 / (RRF_K + rank)

    for rank, row in enumerate(vec_rows, start=1):
        sid = row["id"]
        entry = fused.setdefault(
            sid,
            {
                "supplier_id": sid,
                "erp_code": row["erp_code"],
                "name": row["name"],
                "country": row["country"],
                "primary_port": row["primary_port"],
                "lexical_score": 0.0,
                "vector_score": 0.0,
                "rrf_score": 0.0,
            },
        )
        entry["vector_score"] = float(row["vec_score"] or 0.0)
        entry["rrf_score"] += 1.0 / (RRF_K + rank)

    if not fused:
        return None, 0.0, []

    candidates = []
    for entry in fused.values():
        lex = entry["lexical_score"]
        vec = entry["vector_score"]
        rrf_norm = min(1.0, entry["rrf_score"] / (2.0 / (RRF_K + 1)))

        if is_port_only:
            conf = min(0.72, 0.45 * lex + 0.35 * vec + 0.10 * rrf_norm)
        else:
            best_signal = max(lex, vec)
            blended = 0.50 * best_signal + 0.30 * (0.5 * lex + 0.5 * vec) + 0.20 * rrf_norm
            if lex < 0.20 and vec < 0.62:
                blended *= 0.55
            conf = max(0.0, min(0.99, blended))

        candidates.append(
            ResolutionCandidate(
                supplier_id=entry["supplier_id"],
                erp_code=entry["erp_code"],
                name=entry["name"],
                country=entry["country"],
                primary_port=entry["primary_port"],
                lexical_score=lex,
                vector_score=vec,
                rrf_score=entry["rrf_score"],
                confidence=round(conf, 4),
            )
        )

    candidates.sort(key=lambda c: (c.rrf_score, c.confidence), reverse=True)
    top_candidates = candidates[:5]
    best = top_candidates[0]

    best_supplier = (
        await _fetch_supplier(best.supplier_id)
        if best.confidence >= 0.35
        else None
    )
    return best_supplier, best.confidence, [c.to_dict() for c in top_candidates]
