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
    anthropic_api_key: str | None = None
    primary_model: str = "claude-sonnet-5-5"
    fallback_model: str = "claude-haiku-5-5"
    llm_timeout_seconds: float = 30.0
    semantic_cache_threshold: float = 0.94
    llm_ratelimit_capacity: int = 20
    llm_ratelimit_refill_per_sec: float = 5.0
    rollback_webhook_url: str | None = None
    cors_origins: list[str] = ["http://localhost:3000"]
    inline_investigation_delay: float = 1.5


@lru_cache
def get_settings() -> Settings:
    return Settings()
