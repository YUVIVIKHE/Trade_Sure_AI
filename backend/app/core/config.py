from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"  # development | testing | production
    database_url: str = "postgresql+psycopg://tradesure@127.0.0.1:55432/tradesure"
    redis_url: str = "redis://127.0.0.1:56379/0"
    secret_key: str = ""
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    cookie_secure: bool = True
    cors_origins: str = "http://localhost:5173"
    stale_job_minutes: int = 20  # must exceed the worker time limit
    tasks_eager: bool = False  # run background jobs inline (tests only)

    storage_backend: str = "local"  # local | s3
    storage_path: str = "./.data/storage"
    s3_bucket: str = ""
    s3_endpoint_url: str | None = None

    max_upload_mb: int = 15
    ocr_confidence_threshold: float = 75.0  # demonstration setting

    openai_api_key: str = ""
    openai_model: str = ""
    openai_timeout_seconds: float = 45.0
    ai_provider: str = "openai"  # openai | gemini
    gemini_api_key: str = ""
    gemini_model: str = ""

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True

    login_rate_limit_per_minute: int = 10

    @model_validator(mode="after")
    def _safe(self):
        if len(self.secret_key) < 32:
            raise ValueError("SECRET_KEY must be set and at least 32 characters long")
        if self.environment == "production":
            problems = []
            if not self.cookie_secure:
                problems.append("COOKIE_SECURE must be true")
            if self.tasks_eager:
                problems.append("TASKS_EAGER must be false")
            if "*" in self.cors_origins:
                problems.append("CORS_ORIGINS must not contain *")
            if "change-me" in self.secret_key:
                problems.append("SECRET_KEY is still the placeholder")
            if problems:
                raise ValueError("Unsafe production settings: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
