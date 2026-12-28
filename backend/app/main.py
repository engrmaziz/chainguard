"""ChainGuard FastAPI application entrypoint."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes_incidents import router as incidents_router
from app.api.routes_metrics import router as metrics_router
from app.api.routes_simulate import router as simulate_router
from app.config import get_settings
from app.db.rls import init_rls
from app.db.session import dispose_engine, get_engine, init_db
from app.nlp.extractor import get_extractor
from app.nlp.resolver import get_embedder

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize DB, RLS policies, and CPU NLP singletons on startup."""
    logger.info("Starting ChainGuard backend...")
    await init_db()
    await init_rls(get_engine())
    # Preload CPU NLP models once at startup
    get_extractor().load()
    get_embedder().load()
    logger.info(
        "ChainGuard ready (NER=%s, Embedder=%s)",
        get_extractor().model_name,
        get_settings().embedding_model,
    )
    yield
    await dispose_engine()


app = FastAPI(
    title="ChainGuard API",
    description="NLP-Driven Supply Chain Disruption & Exception Resolution Engine",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(incidents_router, prefix="/api")
app.include_router(metrics_router, prefix="/api")
app.include_router(simulate_router, prefix="/api")


@app.get("/api/health", tags=["health"])
async def health_check() -> dict[str, str]:
    """Liveness & model status endpoint."""
    settings = get_settings()
    return {
        "status": "ok",
        "service": "chainguard",
        "ner_model": get_extractor().model_name,
        "embedding_model": settings.embedding_model,
        "llm_model": settings.gemini_model,
    }
