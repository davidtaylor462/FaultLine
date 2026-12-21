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
    aws_region: str = "us-east-1"
    sqs_events_queue: str = "faultline-events"
    sqs_agent_queue: str = "faultline-agent-commands"
    ratelimit_capacity: int = 50  # token bucket size (burst)
    ratelimit_refill_per_sec: float = 25.0
    idempotency_ttl_seconds: int = 24 * 3600


@lru_cache
def get_settings() -> Settings:
    return Settings()
