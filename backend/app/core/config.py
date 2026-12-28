from functools import lru_cache

from pydantic import ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Pydantic otherwise embeds raw values in ValidationError text. This matters
    # for startup failures because settings include credentials and connection URLs.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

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
    knowledge_chunk_chars: int = 1000
    knowledge_chunk_overlap: int = 120
    knowledge_search_limit: int = 8
    knowledge_semantic_candidate_limit: int = 1000
    knowledge_semantic_min_similarity: float = 0.25
    knowledge_embedding_provider: str = "sentence-transformers-local"
    knowledge_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    ocr_confidence_threshold: float = 75.0  # demonstration setting
    tesseract_cmd: str = ""
    tessdata_prefix: str = ""
    tessdata_best_dir: str = ""

    openai_api_key: str = ""
    openai_model: str = ""
    openai_timeout_seconds: float = 45.0
    ai_provider: str = "openai"  # openai | gemini
    ai_agent_mode: str = "local"  # local | live
    ai_max_input_chars: int = 24000
    ai_max_retries: int = 1
    gemini_api_key: str = ""
    gemini_model: str = ""
    knowledge_embedding_api_key: str = ""
    knowledge_embedding_api_model: str = ""

    email_mode: str = "sandbox"  # sandbox | smtp
    email_allowed_domains: str = ""
    email_max_attachment_mb: int = 10
    email_max_retries: int = 3
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    imap_host: str = ""
    imap_port: int = 993
    imap_username: str = ""
    imap_password: str = ""
    imap_folder: str = "INBOX"
    imap_use_ssl: bool = True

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
            if self.email_mode not in ("sandbox", "smtp"):
                problems.append("EMAIL_MODE must be sandbox or smtp")
            if self.ai_agent_mode not in ("local", "live"):
                problems.append("AI_AGENT_MODE must be local or live")
            if problems:
                raise ValueError("Unsafe production settings: " + "; ".join(problems))
        if self.email_mode not in ("sandbox", "smtp"):
            raise ValueError("EMAIL_MODE must be sandbox or smtp")
        if self.ai_agent_mode not in ("local", "live"):
            raise ValueError("AI_AGENT_MODE must be local or live")
        return self


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        # Preserve safe field names while dropping input, context and chained source
        # exceptions. Startup tracebacks must never render a credential value.
        fields = sorted({str(error["loc"][0]) for error in
                         exc.errors(include_input=False, include_context=False, include_url=False)
                         if error.get("loc")})
        summary = ", ".join(fields) if fields else "application settings"
        raise RuntimeError(f"Invalid application configuration for: {summary}") from None
