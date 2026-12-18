import json
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


def read_config(path: Path) -> dict:
    """Configuration uses the JSON subset of YAML (no extra YAML dependency)."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: use JSON-compatible YAML, as in the supplied examples") from exc


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT / ".env"), extra="ignore")
    google_cloud_project: str = ""
    google_cloud_location: str = "us-central1"
    gemini_model_lite: str = ""
    gemini_model_fast: str = ""
    gemini_model_pro: str = ""
    embedding_model: str = ""
    embedding_dim: int = 768
    database_url: str = "postgresql+psycopg://insights:insights@localhost:5432/insights"
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    reddit_user_agent: str = "insights-research/0.1"
    bq_max_bytes_billed: int = Field(default=1000000000, gt=0)
    live_enabled: bool = False
    pricing_confirmed: bool = False
    max_usd_per_run: float = Field(default=1.0, gt=0)
    max_tokens_per_run: int = Field(default=200000, gt=0)
    max_docs_per_source: int = Field(default=80, gt=0)
    max_total_docs: int = Field(default=400, gt=0)
    max_input_tokens: int = Field(default=24000, gt=0)
    max_output_tokens: int = Field(default=2500, gt=0)
    min_document_chars: int = 120
    chunk_tokens: int = Field(default=320, ge=250, le=400)
    chunk_overlap: int = Field(default=40, ge=0, le=100)
    cache_ttl_hours: int = Field(default=24, ge=24)
    max_loops: int = Field(default=1, ge=0, le=1)
    min_verified_findings: int = 4
    use_pro: bool = False
    dynamic_pages: bool = False
    rss_feeds: list[str] = []
    trends_provider: str = "disabled"
    trends_endpoint: str | None = None
    pricing: dict[str, dict[str, float]] = {}
    confidence_weights: dict[str, float] = {
        "source_count": 0.30,
        "tier": 0.25,
        "recency": 0.20,
        "entailment": 0.15,
        "types": 0.10,
    }
    data_dir: Path = ROOT / "data"
    reports_dir: Path = ROOT / "reports"

    @model_validator(mode="after")
    def validate_config(self):
        if self.embedding_dim != 768:
            raise ValueError("Schema requires 768 dimensions; migrate and re-embed to change it")
        if set(self.confidence_weights) != {
            "source_count",
            "tier",
            "recency",
            "entailment",
            "types",
        }:
            raise ValueError("Invalid confidence weight keys")
        if (
            any(v < 0 for v in self.confidence_weights.values())
            or abs(sum(self.confidence_weights.values()) - 1) > 0.0001
        ):
            raise ValueError("Confidence weights must be nonnegative and sum to 1")
        if any(v < 0 for rates in self.pricing.values() for v in rates.values()):
            raise ValueError("Prices cannot be negative")
        return self

    def require_live(self):
        import os

        if os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY"):
            raise ValueError(
                "API-key authentication is not supported; use Vertex Application Default Credentials"
            )
        if not self.live_enabled:
            raise ValueError(
                "Live access disabled. Set LIVE_ENABLED=true only for an approved real run."
            )
        if (
            not self.google_cloud_project
            or not self.gemini_model_fast
            or not self.gemini_model_lite
            or not self.embedding_model
        ):
            raise ValueError("Set the Vertex project and model IDs before a live run")
        if not self.pricing_confirmed:
            raise ValueError(
                "Verify current Vertex model availability/pricing and set PRICING_CONFIRMED=true"
            )
        models = [self.gemini_model_lite, self.gemini_model_fast, self.embedding_model]
        if self.use_pro:
            models.append(self.gemini_model_pro)
        if any(
            not model or model not in self.pricing or "input" not in self.pricing[model]
            for model in models
        ):
            raise ValueError(
                "Configure verified input/output pricing for every selected Vertex model"
            )
        if any(
            "output" not in self.pricing[model] for model in models if model != self.embedding_model
        ):
            raise ValueError("Generation models require output pricing")


def get_settings(**overrides) -> Settings:
    # Environment has precedence over file defaults, explicit overrides have precedence over both.
    import os

    defaults = read_config(ROOT / "config/settings.yaml")
    environment = Settings()
    env_values = environment.model_dump()
    for key in defaults:
        if key.upper() not in os.environ and key not in environment.model_fields_set:
            env_values[key] = defaults[key]
    return Settings(**(env_values | overrides))
