from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PARALLAX_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://parallax:parallax@db:5432/parallax"
    api_token: str = "change-me"
    config_dir: Path = Path("/config")

    # Ingestion
    fetch_concurrency: int = 8
    http_timeout: float = 20.0
    user_agent: str = "Mozilla/5.0 (X11; Linux x86_64) Parallax/0.1 (personal news reader)"
    extract_fulltext: bool = True

    # Clustering
    embedding_model: str = "intfloat/multilingual-e5-small"
    cluster_window_hours: int = 72
    cluster_threshold: float = 0.84

    @property
    def raw_dsn(self) -> str:
        """libpq-DSN (ohne SQLAlchemy-Treiberpräfix) für psycopg/procrastinate."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://")


@lru_cache
def get_settings() -> Settings:
    return Settings()
