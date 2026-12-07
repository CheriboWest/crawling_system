"""Centralised application configuration.

All configuration is read from environment variables (optionally via a local
``.env`` file). Secrets are held as ``SecretStr`` so they never appear in
``repr()`` output, tracebacks or logs.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache

from pydantic import (
    AliasChoices,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

SUPPORTED_DB_DRIVER = "mysql+pymysql"


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class LogFormat(StrEnum):
    JSON = "json"
    TEXT = "text"


class ConfigurationError(RuntimeError):
    """Raised when configuration is missing or invalid for the current environment."""


def normalise_database_url(raw: str) -> URL:
    """Parse a MySQL URL and normalise it to the PyMySQL driver with utf8mb4.

    Accepts ``mysql://`` (as provided by Railway's MySQL plugin) and
    ``mysql+pymysql://``. Any other dialect/driver is rejected. Error messages
    never echo the URL, because it contains credentials.
    """
    try:
        url = make_url(raw.strip())
    except ArgumentError as exc:
        raise ValueError("DATABASE_URL is not a valid database URL") from exc

    if url.drivername in ("mysql", SUPPORTED_DB_DRIVER):
        url = url.set(drivername=SUPPORTED_DB_DRIVER)
    else:
        raise ValueError(
            f"DATABASE_URL must use the 'mysql' or '{SUPPORTED_DB_DRIVER}' scheme "
            f"(got '{url.drivername}')"
        )
    if not url.host:
        raise ValueError("DATABASE_URL must include a host")
    if not url.database:
        raise ValueError("DATABASE_URL must include a database name")
    if "charset" not in url.query:
        url = url.update_query_dict({"charset": "utf8mb4"})
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application -------------------------------------------------------
    app_name: str = "Competition Discovery Agent"
    app_env: AppEnv = AppEnv.DEVELOPMENT
    log_level: str = "INFO"
    log_format: LogFormat = LogFormat.JSON

    # --- API server --------------------------------------------------------
    api_host: str = "0.0.0.0"
    # Railway injects PORT; it takes precedence over API_PORT when present.
    api_port: int = Field(
        default=8000, ge=1, le=65535, validation_alias=AliasChoices("PORT", "API_PORT")
    )

    # --- Database ----------------------------------------------------------
    database_url: SecretStr | None = None
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=5, ge=0, le=100)
    db_pool_timeout_seconds: int = Field(default=10, ge=1, le=300)
    db_pool_recycle_seconds: int = Field(default=280, ge=30)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)

    # --- Claude (prepared for a future phase; not used in Phase 1) --------
    anthropic_api_key: SecretStr | None = None
    claude_model: str = "claude-sonnet-5-5"

    # --- Crawling ----------------------------------------------------------
    crawl_request_timeout: float = Field(default=20.0, gt=0, le=300)
    crawl_max_concurrency: int = Field(default=4, ge=1, le=32)
    crawl_user_agent: str = "CompetitionDiscoveryAgent/0.1 (+contact: set CRAWL_USER_AGENT)"
    crawl_max_retries: int = Field(default=2, ge=0, le=10)
    crawl_retry_backoff_seconds: float = Field(default=1.0, ge=0, le=60)
    crawl_per_host_delay_seconds: float = Field(default=2.0, ge=0, le=120)
    crawl_max_response_bytes: int = Field(default=5_000_000, ge=1024)
    crawl_respect_robots_txt: bool = True

    # --- Validators --------------------------------------------------------
    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be one of DEBUG, INFO, WARNING, ERROR, CRITICAL")
        return level

    @field_validator("database_url", "anthropic_api_key", mode="before")
    @classmethod
    def _empty_secret_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        url = normalise_database_url(value.get_secret_value())
        return SecretStr(url.render_as_string(hide_password=False))

    @field_validator("crawl_user_agent")
    @classmethod
    def _validate_user_agent(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("CRAWL_USER_AGENT must not be empty")
        return value

    @model_validator(mode="after")
    def _validate_production(self) -> Settings:
        if self.app_env is AppEnv.PRODUCTION:
            if self.database_url is None:
                raise ValueError("DATABASE_URL is required when APP_ENV=production")
            if "set CRAWL_USER_AGENT" in self.crawl_user_agent:
                raise ValueError(
                    "CRAWL_USER_AGENT must identify the operator (e.g. a contact URL or "
                    "email) when APP_ENV=production"
                )
        return self

    # --- Convenience -------------------------------------------------------
    @property
    def is_production(self) -> bool:
        return self.app_env is AppEnv.PRODUCTION

    @property
    def database_configured(self) -> bool:
        return self.database_url is not None

    def sqlalchemy_url(self) -> URL:
        if self.database_url is None:
            raise ConfigurationError("DATABASE_URL is not configured")
        return make_url(self.database_url.get_secret_value())

    def safe_database_url(self) -> str:
        """Database URL with the password masked, safe for logs."""
        if self.database_url is None:
            return "<not configured>"
        return self.sqlalchemy_url().render_as_string(hide_password=True)

    def secret_values(self) -> list[str]:
        """Raw secret values, used by the logging redaction filter."""
        secrets: list[str] = []
        if self.anthropic_api_key is not None:
            secrets.append(self.anthropic_api_key.get_secret_value())
        if self.database_url is not None:
            password = self.sqlalchemy_url().password
            if password:
                secrets.append(str(password))
        return [s for s in secrets if len(s) >= 4]


def load_settings(**overrides: object) -> Settings:
    """Build settings, converting validation errors into a credential-free message.

    Pydantic's own error text includes the rejected input value, which for
    DATABASE_URL would contain the password, so it must never be logged as-is.
    """
    try:
        return Settings(**overrides)  # type: ignore[arg-type]
    except ValidationError as exc:
        problems = []
        for err in exc.errors(include_input=False, include_url=False):
            location = ".".join(str(part) for part in err["loc"]) or "settings"
            message = err["msg"].removeprefix("Value error, ")
            problems.append(f"{location.upper()}: {message}")
        raise ConfigurationError("Invalid configuration: " + "; ".join(problems)) from None


@lru_cache
def get_settings() -> Settings:
    return load_settings()
