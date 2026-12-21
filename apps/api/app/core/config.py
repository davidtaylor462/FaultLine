from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://faultline:faultline@localhost:5432/faultline"
    redis_url: str = "redis://localhost:6379/0"
    aws_endpoint_url: str | None = None
    otel_service_name: str = "faultline-api"
    otel_exporter_otlp_endpoint: str | None = None
    log_level: str = "INFO"
    embedding_dim: int = 1536


@lru_cache
def get_settings() -> Settings:
    return Settings()
