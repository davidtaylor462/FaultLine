from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://faultline:faultline@localhost:5432/faultline"
    # Deployed (ECS) config: RDS keeps the password in Secrets Manager, so the URL is assembled
    # from parts. An explicit DATABASE_URL always wins.
    db_host: str | None = None
    db_port: int = 5432
    db_name: str = "faultline"
    db_user: str = "faultline"
    db_password: str | None = None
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


    @model_validator(mode="after")
    def _assemble_database_url(self) -> "Settings":
        if self.db_host and "database_url" not in self.model_fields_set:
            auth = f"{quote_plus(self.db_user)}:{quote_plus(self.db_password or '')}"
            self.database_url = f"postgresql+asyncpg://{auth}@{self.db_host}:{self.db_port}/{self.db_name}"
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
