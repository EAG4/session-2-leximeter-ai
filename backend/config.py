"""Configuration loader for the LexiMeter AI FastAPI backend.

Uses pydantic-settings so environment variables from backend/.env are
validated and typed in one place.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve backend/.env regardless of the directory uvicorn is launched from.
ENV_FILE_PATH = Path(__file__).resolve().parent / ".env"


class ModelPricingRate(BaseModel):
    """Standard-tier pricing per 1,000,000 tokens in USD."""

    input_per_million_usd: float
    output_per_million_usd: float
    effective_note: str = ""


DEFAULT_MODEL_PRICING: dict[str, ModelPricingRate] = {
    "gemini-3.5-flash-lite": ModelPricingRate(
        input_per_million_usd=0.30,
        output_per_million_usd=2.50,
        effective_note="Standard-tier reference rate as of 2026-12-27.",
    ),
    "gemini-3.8-flash": ModelPricingRate(
        input_per_million_usd=0.75,
        output_per_million_usd=3.75,
        effective_note="Standard-tier reference rate as of 2026-12-27 (through 2026-12-31).",
    ),
}


class Settings(BaseSettings):
    """Application settings loaded from environment variables or backend/.env."""

    # Empty by default in Phase 1 so /health works before Gemini is wired up.
    gemini_api_key: str = ""

    # Default Gemini model used for AI Insights generation and streaming.
    default_gemini_model: str = "gemini-3.5-flash-lite"

    # Benchmark configuration (Phase 3)
    benchmark_models: list[str] = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    pricing_snapshot_date: str = "2026-12-27"
    is_free_tier: bool = True
    model_pricing: dict[str, ModelPricingRate] = DEFAULT_MODEL_PRICING

    # Bind strictly to localhost loopback for local-only development.
    host: str = "127.0.0.1"
    port: int = 8000

    # Comma-separated allowed origins (avoid wildcards; add exact extension ID in Phase 4).
    allowed_origins: str = "http://127.0.0.1:8000,http://localhost:8000"

    log_level: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=ENV_FILE_PATH,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins(self) -> list[str]:
        """Parse comma-separated ALLOWED_ORIGINS into a clean list of origin strings."""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance so .env is read once per process."""
    return Settings()
