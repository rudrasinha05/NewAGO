"""PostgreSQL Connection Pool, Tenant-Scoped Session Guard & Read-Only Probes (S07 A07.01, LOC-002..006)."""

from __future__ import annotations

import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from ago.config import AgoSettings, get_settings, redact_database_url

SEED_OR_FIXTURE_MARKERS: tuple[str, ...] = (
    "seed_fixture",
    "mock_tenant",
    "dummy_placeholder",
    "test_fixture_only",
)

DESTRUCTIVE_DELETE_RE = re.compile(r"^\s*(DELETE\s+FROM|TRUNCATE\s+|DROP\s+TABLE)\b", re.IGNORECASE)


class GuardViolationError(RuntimeError):
    """Raised when a query or operation violates Founder DB data-protection guards (LOC-003..010)."""


def assert_no_seed_or_fixture_write(payload_text: str, settings: AgoSettings | None = None) -> None:
    """Prevent seed, mock, or test fixture records from entering a non-disposable Founder DB (LOC-003)."""
    cfg = settings or get_settings()
    if cfg.is_disposable_test_db and cfg.allow_seed_data:
        return
    lower = payload_text.lower()
    for marker in SEED_OR_FIXTURE_MARKERS:
        if marker in lower:
            raise GuardViolationError(
                f"Blocked seed/mock/fixture write containing {marker!r} into non-disposable database (LOC-003)."
            )


def assert_no_unconfirmed_suspicious_deletion(
    sql: str,
    *,
    founder_confirmed: bool = False,
) -> None:
    """LOC-006: Never silently delete suspicious records without provenance check and Founder decision."""
    if DESTRUCTIVE_DELETE_RE.match(sql) and not founder_confirmed:
        raise GuardViolationError(
            "Destructive DELETE/TRUNCATE/DROP blocked without explicit founder_confirmed=True (LOC-006, LOC-010)."
        )


@dataclass
class DatabaseHealthProbe:
    """Bounded liveness/readiness/latency probe result (A11.L02)."""

    driver: str
    connected: bool
    readonly_verified: bool
    latency_ms: float
    database_url_redacted: str
    applied_migration_count: int | None = None
    error: str | None = None


@dataclass
class DatabaseSession:
    """Tenant-scoped PostgreSQL session wrapper supporting asyncpg, psycopg, or offline inspection."""

    raw_connection: Any | None
    driver: str
    settings: AgoSettings
    tenant_id: str | None = None
    readonly: bool = False
    _executed_queries: list[str] = field(default_factory=list, repr=False)

    @property
    def is_connected(self) -> bool:
        return self.raw_connection is not None

    async def bind_tenant(self, tenant_id: str) -> None:
        """Bind session to a specific tenant via PostgreSQL transaction-local GUC (S05 A05.07, S07 A07.01)."""
        cleaned = tenant_id.strip()
        if not cleaned or not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", cleaned):
            raise GuardViolationError(f"Invalid tenant_id format: {tenant_id!r}")
        self.tenant_id = cleaned
        if self.raw_connection is not None:
            await self.execute("SELECT set_config('ago.current_tenant_id', $1, true)", cleaned)

    async def execute(self, sql: str, *params: Any, founder_confirmed_delete: bool = False) -> Any:
        if self.readonly and not sql.lstrip().upper().startswith(("SELECT", "SHOW", "WITH")):
            raise GuardViolationError("Read-only session rejected mutating SQL statement (LOC-002).")
        assert_no_unconfirmed_suspicious_deletion(sql, founder_confirmed=founder_confirmed_delete)
        assert_no_seed_or_fixture_write(f"{sql} {params!r}", self.settings)
        self._executed_queries.append(sql)

        if self.raw_connection is None:
            raise GuardViolationError(
                "PostgreSQL connection is not active. Start local PostgreSQL and run `ago-doctor`."
            )

        if self.driver == "asyncpg":
            return await self.raw_connection.execute(sql, *params)
        if self.driver == "psycopg_async":
            pg_sql = re.sub(r"\$(\d+)", "%s", sql)
            cur = await self.raw_connection.execute(pg_sql, params)
            return cur
        raise GuardViolationError(f"Unsupported database driver: {self.driver}")

    async def fetch_all(self, sql: str, *params: Any) -> list[dict[str, Any]]:
        self._executed_queries.append(sql)
        if self.raw_connection is None:
            raise GuardViolationError("PostgreSQL connection is not active.")
        if self.driver == "asyncpg":
            rows = await self.raw_connection.fetch(sql, *params)
            return [dict(r) for r in rows]
        if self.driver == "psycopg_async":
            pg_sql = re.sub(r"\$(\d+)", "%s", sql)
            cur = await self.raw_connection.execute(pg_sql, params)
            cols = [desc.name for desc in (cur.description or [])]
            fetched = await cur.fetchall()
            return [dict(zip(cols, row, strict=False)) for row in fetched]
        raise GuardViolationError(f"Unsupported database driver: {self.driver}")

    async def fetch_one(self, sql: str, *params: Any) -> dict[str, Any] | None:
        rows = await self.fetch_all(sql, *params)
        return rows[0] if rows else None


class DatabasePool:
    """Managed PostgreSQL connection pool with explicit no-auto-migrate startup preflight (A11.L01)."""

    def __init__(self, settings: AgoSettings | None = None) -> None:
        self.settings = settings or get_settings()
        self._pool: Any | None = None
        self._driver: str = "uninitialized"

    @property
    def driver(self) -> str:
        return self._driver

    @property
    def is_open(self) -> bool:
        return self._pool is not None

    @staticmethod
    def detect_available_driver() -> str:
        try:
            import asyncpg  # noqa: F401

            return "asyncpg"
        except ImportError:
            pass
        try:
            import psycopg  # noqa: F401
            import psycopg_pool  # noqa: F401

            return "psycopg_async"
        except ImportError:
            return "none_installed"

    async def open(self, *, connect_timeout_s: float = 2.5) -> bool:
        """Open connection pool if driver & PostgreSQL are reachable; NEVER runs migrations (A11.L01)."""
        self.settings.validate_fail_closed()
        if self._pool is not None:
            return True

        detected = self.detect_available_driver()
        self._driver = detected
        if detected == "none_installed":
            return False

        try:
            if detected == "asyncpg":
                import asyncpg

                self._pool = await asyncpg.create_pool(
                    dsn=self.settings.database_url,
                    min_size=self.settings.db_pool_min_size,
                    max_size=self.settings.db_pool_max_size,
                    timeout=connect_timeout_s,
                    command_timeout=self.settings.db_statement_timeout_ms / 1000.0,
                )
                return True

            if detected == "psycopg_async":
                from psycopg_pool import AsyncConnectionPool

                pool = AsyncConnectionPool(
                    conninfo=self.settings.database_url,
                    min_size=self.settings.db_pool_min_size,
                    max_size=self.settings.db_pool_max_size,
                    open=False,
                    kwargs={"autocommit": False},
                )
                await pool.open(wait=True, timeout=connect_timeout_s)
                self._pool = pool
                return True
        except Exception:
            self._pool = None
            return False
        return False

    async def close(self) -> None:
        if self._pool is None:
            return
        try:
            await self._pool.close()
        finally:
            self._pool = None

    @asynccontextmanager
    async def session(
        self,
        *,
        tenant_id: str | None = None,
        readonly: bool = False,
    ) -> AsyncIterator[DatabaseSession]:
        if self._pool is None:
            sess = DatabaseSession(
                raw_connection=None,
                driver=self._driver,
                settings=self.settings,
                tenant_id=tenant_id,
                readonly=readonly,
            )
            yield sess
            return

        if self._driver == "asyncpg":
            async with self._pool.acquire() as conn:
                async with conn.transaction(readonly=readonly):
                    sess = DatabaseSession(
                        raw_connection=conn,
                        driver="asyncpg",
                        settings=self.settings,
                        readonly=readonly,
                    )
                    if tenant_id:
                        await sess.bind_tenant(tenant_id)
                    yield sess
            return

        if self._driver == "psycopg_async":
            async with self._pool.connection() as conn:
                async with conn.transaction():
                    sess = DatabaseSession(
                        raw_connection=conn,
                        driver="psycopg_async",
                        settings=self.settings,
                        readonly=readonly,
                    )
                    if tenant_id:
                        await sess.bind_tenant(tenant_id)
                    yield sess
            return

        raise GuardViolationError(f"Unknown pool driver state: {self._driver}")

    async def check_connectivity_readonly(self, *, timeout_s: float = 1.5) -> DatabaseHealthProbe:
        """Execute a strictly read-only `SELECT 1` + migration count probe without mutating schema (LOC-002)."""
        started = time.perf_counter()
        redacted_url = redact_database_url(self.settings.database_url)
        detected = self.detect_available_driver()
        if detected == "none_installed":
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            return DatabaseHealthProbe(
                driver="none_installed",
                connected=False,
                readonly_verified=True,
                latency_ms=elapsed,
                database_url_redacted=redacted_url,
                error="PostgreSQL Python driver (asyncpg/psycopg) not installed in current interpreter.",
            )

        if self._pool is None:
            opened = await self.open(connect_timeout_s=timeout_s)
            if not opened:
                elapsed = round((time.perf_counter() - started) * 1000.0, 2)
                return DatabaseHealthProbe(
                    driver=detected,
                    connected=False,
                    readonly_verified=True,
                    latency_ms=elapsed,
                    database_url_redacted=redacted_url,
                    error="PostgreSQL unreachable on configured loopback endpoint.",
                )

        try:
            async with self.session(readonly=True) as sess:
                await sess.fetch_one("SELECT 1 AS ok")
                table_row = await sess.fetch_one(
                    "SELECT to_regclass('public.schema_migrations')::text AS reg"
                )
                applied_count: int | None = 0
                if table_row and table_row.get("reg"):
                    cnt = await sess.fetch_one("SELECT COUNT(*)::int AS cnt FROM schema_migrations")
                    applied_count = int(cnt["cnt"]) if cnt else 0
                elapsed = round((time.perf_counter() - started) * 1000.0, 2)
                return DatabaseHealthProbe(
                    driver=self._driver,
                    connected=True,
                    readonly_verified=True,
                    latency_ms=elapsed,
                    database_url_redacted=redacted_url,
                    applied_migration_count=applied_count,
                )
        except Exception as exc:
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            return DatabaseHealthProbe(
                driver=self._driver,
                connected=False,
                readonly_verified=True,
                latency_ms=elapsed,
                database_url_redacted=redacted_url,
                error=str(exc),
            )


_GLOBAL_POOL: DatabasePool | None = None


def get_db_pool() -> DatabasePool:
    global _GLOBAL_POOL
    if _GLOBAL_POOL is None:
        _GLOBAL_POOL = DatabasePool(get_settings())
    return _GLOBAL_POOL


async def init_db_pool(settings: AgoSettings | None = None) -> DatabasePool:
    global _GLOBAL_POOL
    if _GLOBAL_POOL is None or settings is not None:
        _GLOBAL_POOL = DatabasePool(settings or get_settings())
    await _GLOBAL_POOL.open()
    return _GLOBAL_POOL


async def close_db_pool() -> None:
    global _GLOBAL_POOL
    if _GLOBAL_POOL is not None:
        await _GLOBAL_POOL.close()
        _GLOBAL_POOL = None


async def get_db() -> AsyncIterator[DatabaseSession]:
    """FastAPI dependency yielding a managed DatabaseSession (S05 A05.03)."""
    pool = get_db_pool()
    async with pool.session() as sess:
        yield sess
