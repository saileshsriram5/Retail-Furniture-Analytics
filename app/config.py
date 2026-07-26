from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Needed to WRITE diagnoses/recommendations (Claude). The app still runs
    # without it — it falls back to a rule-based diagnosis from the stats.
    anthropic_api_key: str = ""
    claude_model: str = "claude-opus-4-8"

    # Seeded sample data (the returns table + the SKU catalog).
    returns_csv: str = "./data/returns.csv"
    skus_csv: str = "./data/skus.csv"

    # Chroma store for semantic search over customer comments.
    chroma_dir: str = "./data/chroma"
    top_k: int = 5


@lru_cache
def get_settings() -> Settings:
    return Settings()
