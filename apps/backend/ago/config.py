"""Fail-closed, loopback-guarded AGO configuration (A10.08, A11.L01, LOC-001..010)."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, Field

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
PLACEHOLDER_SECRET_MARKERS: tuple[str, ...] = ("CHANGE_ME", "placeholder", "default", "secret")


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(raw: str | None, default: int) -> int:
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


def redact_database_url(url: str) -> str:
    """Redact credentials in a PostgreSQL connection URI (ACC-10, ACC-156)."""
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        if parts.password is None:
            return url
        user = parts.username or ""
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port else ""
        netloc = f"{user}:***REDACTED***@{host}{port}" if user else f"***REDACTED***@{host}{port}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    except Exception:
        return "***REDACTED_URL***"


class ConfigSecurityError(ValueError):
    """Raised when fail-closed startup configuration checks reject unsafe settings."""


class AgoSettings(BaseModel):
    """Typed runtime settings loaded from environment variables."""

    env: str = Field(default="development")
    bind_host: str = Field(default="127.0.0.1")
    api_port: int = Field(default=8000, ge=1, le=65535)
    web_port: int = Field(default=3000, ge=1, le=65535)

    database_url: str = Field(
        default="postgresql://ago_app:CHANGE_ME_LOCAL_ONLY@127.0.0.1:5432/ago"
    )
    test_database_url: str = Field(
        default="postgresql://ago_test:CHANGE_ME_TEST_ONLY@127.0.0.1:5432/ago_test_disposable"
    )
    db_pool_min_size: int = Field(default=1, ge=1, le=50)
    db_pool_max_size: int = Field(default=10, ge=1, le=100)
    db_statement_timeout_ms: int = Field(default=15000, ge=250, le=300000)

    auto_migrate: bool = Field(default=False)
    allow_seed_data: bool = Field(default=False)
    ready_require_db: bool = Field(default=False)

    session_secret: str = Field(
        default="CHANGE_ME_REPLACE_WITH_64_HEX_CHARS_BEFORE_ANY_REAL_SESSION"
    )
    session_ttl_seconds: int = Field(default=28800, ge=300, le=604800)

    ollama_base_url: str = Field(default="http://127.0.0.1:11434")
    default_local_model: str = Field(default="qwen2.5-coder:3b")
    allow_paid_cloud_apis: bool = Field(default=False)

    redis_enabled: bool = Field(default=False)
    redis_url: str = Field(default="redis://127.0.0.1:6379/0")

    object_storage_dir: str = Field(default="./var/objects")
    backup_dir: str = Field(default="./var/backups")
    github_repo_token: str = Field(default="")
    allow_non_loopback_bind: bool = Field(default=False)

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> AgoSettings:
        src = os.environ if environ is None else environ
        return cls(
            env=src.get("AGO_ENV", "development").strip().lower(),
            bind_host=src.get("AGO_BIND_HOST", "127.0.0.1").strip(),
            api_port=_parse_int(src.get("AGO_API_PORT"), 8000),
            web_port=_parse_int(src.get("AGO_WEB_PORT"), 3000),
            database_url=src.get(
                "AGO_DATABASE_URL",
                "postgresql://ago_app:CHANGE_ME_LOCAL_ONLY@127.0.0.1:5432/ago",
            ).strip(),
            test_database_url=src.get(
                "AGO_TEST_DATABASE_URL",
                "postgresql://ago_test:CHANGE_ME_TEST_ONLY@127.0.0.1:5432/ago_test_disposable",
            ).strip(),
            db_pool_min_size=_parse_int(src.get("AGO_DB_POOL_MIN_SIZE"), 1),
            db_pool_max_size=_parse_int(src.get("AGO_DB_POOL_MAX_SIZE"), 10),
            db_statement_timeout_ms=_parse_int(src.get("AGO_DB_STATEMENT_TIMEOUT_MS"), 15000),
            auto_migrate=_parse_bool(src.get("AGO_AUTO_MIGRATE"), False),
            allow_seed_data=_parse_bool(src.get("AGO_ALLOW_SEED_DATA"), False),
            ready_require_db=_parse_bool(src.get("AGO_READY_REQUIRE_DB"), False),
            session_secret=src.get(
                "AGO_SESSION_SECRET",
                "CHANGE_ME_REPLACE_WITH_64_HEX_CHARS_BEFORE_ANY_REAL_SESSION",
            ),
            session_ttl_seconds=_parse_int(src.get("AGO_SESSION_TTL_SECONDS"), 28800),
            ollama_base_url=src.get("AGO_OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip(),
            default_local_model=src.get("AGO_DEFAULT_LOCAL_MODEL", "qwen2.5-coder:3b").strip(),
            allow_paid_cloud_apis=_parse_bool(src.get("AGO_ALLOW_PAID_CLOUD_APIS"), False),
            redis_enabled=_parse_bool(src.get("AGO_REDIS_ENABLED"), False),
            redis_url=src.get("AGO_REDIS_URL", "redis://127.0.0.1:6379/0").strip(),
            object_storage_dir=src.get("AGO_OBJECT_STORAGE_DIR", "./var/objects").strip(),
            backup_dir=src.get("AGO_BACKUP_DIR", "./var/backups").strip(),
            github_repo_token=src.get("AGO_GITHUB_REPO_TOKEN", "").strip(),
            allow_non_loopback_bind=_parse_bool(src.get("AGO_ALLOW_NON_LOOPBACK_BIND"), False),
        )

    @property
    def is_loopback_bound(self) -> bool:
        return self.bind_host in LOOPBACK_HOSTS

    @property
    def is_disposable_test_db(self) -> bool:
        lower = self.database_url.lower()
        return any(tag in lower for tag in ("_test", "disposable", "ago_ci", "pytest"))

    def validate_fail_closed(self) -> list[str]:
        """Validate runtime invariants; raises ConfigSecurityError on forbidden state."""
        warnings: list[str] = []

        # A11.L01 & LOC-002: automatic startup migrations are strictly forbidden.
        if self.auto_migrate:
            raise ConfigSecurityError(
                "AGO_AUTO_MIGRATE=true violates A11.L01/LOC-002. Startup performs read-only "
                "schema preflight only; run migrations explicitly via `ago-migrate --apply`."
            )

        # LOC-003 & LOC-004: seed/mock/fixture data is forbidden on non-disposable Founder DB.
        if self.allow_seed_data and not self.is_disposable_test_db:
            raise ConfigSecurityError(
                "AGO_ALLOW_SEED_DATA=true on a non-disposable database violates LOC-003/LOC-004."
            )

        # A11.L01: loopback-only guard unless explicitly authorized (e.g., container bridge).
        if not self.is_loopback_bound and not self.allow_non_loopback_bind:
            if self.env == "production":
                raise ConfigSecurityError(
                    f"Non-loopback bind_host={self.bind_host!r} rejected without "
                    "AGO_ALLOW_NON_LOOPBACK_BIND=true (A10.08, A11.L01)."
                )
            warnings.append(
                f"bind_host={self.bind_host!r} is non-loopback in {self.env} mode."
            )

        # A10.08: fail-closed secret verification in production.
        secret_is_weak = len(self.session_secret) < 32 or any(
            marker.lower() in self.session_secret.lower() for marker in PLACEHOLDER_SECRET_MARKERS
        )
        if self.env == "production" and secret_is_weak:
            raise ConfigSecurityError(
                "Production mode requires a strong >=32-byte non-placeholder AGO_SESSION_SECRET (A10.08)."
            )
        if secret_is_weak:
            warnings.append("Using development placeholder AGO_SESSION_SECRET (local scope only).")

        if self.db_pool_min_size > self.db_pool_max_size:
            raise ConfigSecurityError("AGO_DB_POOL_MIN_SIZE cannot exceed AGO_DB_POOL_MAX_SIZE.")

        return warnings

    def redacted_summary(self) -> dict[str, Any]:
        """Safe diagnostic snapshot with all secrets and tokens redacted (ACC-156)."""
        return {
            "env": self.env,
            "bind_host": self.bind_host,
            "is_loopback_bound": self.is_loopback_bound,
            "api_port": self.api_port,
            "web_port": self.web_port,
            "database_url": redact_database_url(self.database_url),
            "auto_migrate": self.auto_migrate,
            "allow_seed_data": self.allow_seed_data,
            "allow_paid_cloud_apis": self.allow_paid_cloud_apis,
            "redis_enabled": self.redis_enabled,
            "ollama_base_url": self.ollama_base_url,
            "default_local_model": self.default_local_model,
            "github_token_configured": bool(self.github_repo_token),
            "session_secret": "***REDACTED***",
        }


@lru_cache(maxsize=1)
def get_settings() -> AgoSettings:
    """Return cached singleton settings from current process environment."""
    return AgoSettings.from_env()


def reset_settings_cache() -> None:
    """Clear settings cache (for isolated tests)."""
    get_settings.cache_clear()
