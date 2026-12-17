"""Application configuration loaded from environment variables / local .env."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Typed application settings backed by environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    APP_NAME: str = "Deccan Retail Invoice Matching Agent"
    APP_ENV: Literal["local", "test", "production"] = "local"
    LOG_LEVEL: str = "INFO"

    BACKEND_HOST: str = "127.0.0.1"
    BACKEND_PORT: int = 8000
    FRONTEND_ORIGIN: str = "http://localhost:5173"

    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = 3306
    DB_NAME: str = "invoice_agent"
    DB_TEST_NAME: str = "invoice_agent_test"
    DB_APP_USER: str = "invoice_app_user"
    DB_APP_PASSWORD: SecretStr = SecretStr("")
    DB_MIGRATION_USER: str = "invoice_migrator"
    DB_MIGRATION_PASSWORD: SecretStr = SecretStr("")

    CSRF_SECRET: SecretStr = SecretStr("")
    ADMIN_BOOTSTRAP_SECRET: SecretStr = SecretStr("")
    DESIGNATED_ADMIN_FULL_NAME: str = "Amith Ratna"
    DESIGNATED_ADMIN_USERNAME: str = ""
    DESIGNATED_ADMIN_EMAIL: str = ""
    SESSION_TTL_MINUTES: int = 480
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    COOKIE_SECURE: bool = False

    UPLOAD_STORAGE_DIR: Path = PROJECT_ROOT / "data" / "uploads"
    MAX_UPLOAD_SIZE_MB: int = 15
    MAX_PDF_PAGES: int = 25
    MAX_PDF_TEXT_CHARS: int = 500000
    MAX_PDF_PARSE_SECONDS: float = 15.0
    PDF_TERMINATE_GRACE_SECONDS: float = 2.0

    # LLM Extraction Provider (Stage 4+)
    LLM_PROVIDER: Literal["gemini", "mock"] = "gemini"
    GEMINI_API_KEY: SecretStr = SecretStr("")
    GEMINI_MODEL: str = "gemini-2.5-flash"
    LLM_TIMEOUT_SECONDS: int = 30
    LLM_MAX_RETRIES: int = 2
    USE_MOCK_LLM: bool = True

    AUDIT_RETENTION_YEARS: int = 7
    BACKUP_STORAGE_DIR: Path = PROJECT_ROOT / "data" / "backups"

    # RAG Configuration (Stage 8 — isolated local knowledge retrieval)
    RAG_INDEX_DIR: Path = PROJECT_ROOT / "data" / "rag_index"
    RAG_STORAGE_DIR: Path = PROJECT_ROOT / "data" / "rag_index" / "docs"
    RAG_MAX_DOC_SIZE_MB: int = 15
    RAG_CHUNK_MAX_CHARS: int = 900
    RAG_CHUNK_MIN_CHARS: int = 140
    RAG_CHUNK_OVERLAP_PARAGRAPHS: int = 1
    RAG_TOP_K: int = 5
    RAG_MIN_HYBRID_SCORE: float = 0.08
    RAG_MIN_LEXICAL_OVERLAP: int = 1
    RAG_RETRIEVAL_TIMEOUT_MS: int = 3000
    RAG_EMBEDDING_PROVIDER: Literal["local_hybrid"] = "local_hybrid"
    RAG_EMBEDDING_DIM: int = 512
    RAG_USE_MOCK_GENERATOR: bool = True

    # Configurable business rule defaults (also stored in system_config table)
    DEFAULT_PRICE_TOLERANCE_PCT: str = "0.01"
    DEFAULT_PRICE_TOLERANCE_FLOOR: str = "0.50"
    DEFAULT_LINE_ARITHMETIC_TOLERANCE: str = "0.05"
    DEFAULT_INVOICE_TOTAL_TOLERANCE: str = "1.00"
    DEFAULT_MAX_ROUND_OFF_ABS: str = "1.00"
    DEFAULT_POSSIBLE_DUPLICATE_DAYS: int = 7
    DEFAULT_RAPIDFUZZ_THRESHOLD: int = 75

    @field_validator("COOKIE_SECURE")
    @classmethod
    def validate_cookie_secure(cls, v: bool, info) -> bool:
        """Enforce Secure cookies when running outside local/test HTTP development."""
        app_env = info.data.get("APP_ENV", "local")
        if app_env == "production" and not v:
            raise ValueError("COOKIE_SECURE must be True in production environments.")
        return v

    @field_validator("SESSION_TTL_MINUTES")
    @classmethod
    def validate_ttl(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("SESSION_TTL_MINUTES must be positive.")
        return v

    def build_mysql_url(self, *, use_migrator: bool = False, database_name: str | None = None) -> URL:
        """Build a SQLAlchemy MySQL+PyMySQL URL safely without string interpolation."""
        user = self.DB_MIGRATION_USER if use_migrator else self.DB_APP_USER
        password = (
            self.DB_MIGRATION_PASSWORD.get_secret_value()
            if use_migrator
            else self.DB_APP_PASSWORD.get_secret_value()
        )
        return URL.create(
            drivername="mysql+pymysql",
            username=user,
            password=password,
            host=self.DB_HOST,
            port=self.DB_PORT,
            database=database_name or self.DB_NAME,
            query={"charset": "utf8mb4"},
        )


def get_settings() -> Settings:
    """Return a freshly loaded Settings instance."""
    return Settings()
