from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "SideQuest SIG — Esports Telemetry Engine"
    APP_VERSION: str = "1.2.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    ADMIN_API_KEY: str = "sidequest-poc-2026"
    DATABASE_URL: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/esports_telemetry"
    )
    REDIS_URL: str = "redis://localhost:6379/0"
    DISCORD_WEBHOOK_URL: str | None = None
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Rewrite postgres:// or postgresql:// URLs to postgresql+asyncpg://."""
        if isinstance(value, str):
            if value.startswith("postgres://"):
                return value.replace("postgres://", "postgresql+asyncpg://", 1)
            if value.startswith("postgresql://"):
                return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        return value


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
