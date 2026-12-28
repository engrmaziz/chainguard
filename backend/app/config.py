"""Application configuration loaded from environment variables."""

from __future__ import annotations

import importlib.util
import os
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_DEMO_TENANT_ID = "11111111-1111-4111-8111-111111111111"
NORDIC_TENANT_ID = "22222222-2222-4222-8222-222222222222"


def _has_local_ml_packages() -> bool:
    """Return True if optional heavy local ML packages (gliner) are installed."""
    return importlib.util.find_spec("gliner") is not None


class Settings(BaseSettings):
    """ChainGuard runtime settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = (
        "postgresql+asyncpg://chainguard:chainguard_dev@localhost:5432/chainguard"
    )
    nlp_mode: str = "serverless"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gliner_model: str = "fastino/gliner2.5-multi-v1"
    gliner_fallback_model: str = "fastino/gliner2.5-small-v1"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    domain: str = "localhost"
    confidence_auto_threshold: float = 0.85
    revenue_hitl_threshold: float = 10000.0
    llm_max_rpm: int = 8
    default_tenant_id: str = DEFAULT_DEMO_TENANT_ID

    @property
    def effective_nlp_mode(self) -> str:
        """Resolve active NLP mode: strictly 'serverless' on Vercel or when gliner is absent."""
        if os.getenv("VERCEL") == "1":
            return "serverless"
        requested = (self.nlp_mode or "serverless").strip().lower()
        if requested == "local_ml" and _has_local_ml_packages():
            return "local_ml"
        return "serverless"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
