"""Application configuration loaded from environment variables / .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application ---
    APP_NAME: str = "AI CCTV Workforce Monitoring API"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: Literal["development", "test", "staging", "production"] = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"
    LOG_LEVEL: str = "INFO"

    # Local timezone used for "today", daily reports and day boundaries.
    TIMEZONE: str = "Asia/Dhaka"

    # --- Database ---
    DATABASE_URL: str = "postgresql+psycopg://cctv:cctv@localhost:5432/cctv_monitoring"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_ECHO: bool = False

    # --- Security ---
    JWT_SECRET_KEY: str = Field(min_length=32)
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    EVIDENCE_LINK_EXPIRE_SECONDS: int = 300

    # Fernet key (urlsafe base64, 32 bytes) used to encrypt camera credentials
    # and biometric reference pointers at rest.
    FIELD_ENCRYPTION_KEY: str

    CORS_ORIGINS: Annotated[list[str], NoDecode] = ["http://localhost:5173", "http://localhost:3000"]

    # Rate limits (requests per minute, per client IP / per API key)
    RATE_LIMIT_LOGIN_PER_MINUTE: int = 10
    RATE_LIMIT_INGEST_PER_MINUTE: int = 3000
    RATE_LIMIT_ENABLED: bool = True

    # --- Storage ---
    MEDIA_DIR: Path = BASE_DIR / "media"
    EVIDENCE_DIR: Path = BASE_DIR / "media" / "evidence"
    MAX_PHOTO_SIZE_BYTES: int = 5 * 1024 * 1024
    MAX_EVIDENCE_SIZE_BYTES: int = 2 * 1024 * 1024

    # --- Background jobs ---
    ENABLE_BACKGROUND_JOBS: bool = True
    MONITOR_INTERVAL_SECONDS: int = 60

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            if value.startswith("["):
                import json

                return json.loads(value)
            return [v.strip() for v in value.split(",") if v.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


settings = get_settings()
