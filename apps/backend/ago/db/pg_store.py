"""Real PostgreSQL persistence helper (psycopg v3, parameterised SQL only, tenant-scoped).

Used by backend modules to persist state durably across `create_app()` restarts.
Never stores business state only in memory; every write issues a parameterised
INSERT/UPDATE/DELETE against PostgreSQL.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row

_DEFAULT_DSN = "postgresql://ago_app:ago_local_dev_only@127.0.0.1:5432/ago"

_lock = threading.RLock()
_active_dsn: str | None = None


def get_dsn() -> str:
    return (
        os.environ.get("AGO_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or _DEFAULT_DSN
    )


def reset_pool() -> None:
    """Reset cached DSN state (simulates app restart / new pool creation)."""
    global _active_dsn
    with _lock:
        _active_dsn = None


def _open_conn(dsn: str | None = None) -> psycopg.Connection[dict[str, Any]]:
    target = dsn or get_dsn()
    return psycopg.connect(target, autocommit=False, row_factory=dict_row)


@contextmanager
def db_conn(dsn: str | None = None) -> Iterator[psycopg.Connection[dict[str, Any]]]:
    conn = _open_conn(dsn)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def stable_uuid(value: str) -> str:
    """Convert any identifier string into a deterministic UUID string."""
    try:
        return str(uuid.UUID(str(value)))
    except Exception:
        digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()
        return str(uuid.UUID(digest[:32]))


def ensure_tenant(tenant_id: str, name: str | None = None) -> str:
    """Ensure a tenant row exists in `tenants` table using parameterised SQL."""
    tid = stable_uuid(tenant_id)
    slug = f"t-{tid[:12]}"
    display = name or f"Tenant {tenant_id}"
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO tenants (id, slug, display_name)
                VALUES (%s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (tid, slug, display),
            )
    return tid


def upsert_record(
    tenant_id: str,
    module_name: str,
    record_kind: str,
    record_id: str,
    payload: dict[str, Any],
) -> None:
    """Durably upsert a tenant-scoped JSONB record in PostgreSQL `module_records`."""
    tid = ensure_tenant(tenant_id)
    encoded = json.dumps(payload, default=str)
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO module_records (tenant_id, module_name, record_kind, record_id, payload, updated_at)
                VALUES (%s, %s, %s, %s, %s::jsonb, NOW())
                ON CONFLICT (tenant_id, module_name, record_kind, record_id)
                DO UPDATE SET payload = EXCLUDED.payload, updated_at = NOW()
                """,
                (tid, module_name, record_kind, str(record_id), encoded),
            )


def get_record(
    tenant_id: str,
    module_name: str,
    record_kind: str,
    record_id: str,
) -> dict[str, Any] | None:
    tid = stable_uuid(tenant_id)
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT payload FROM module_records
                WHERE tenant_id = %s AND module_name = %s AND record_kind = %s AND record_id = %s
                """,
                (tid, module_name, record_kind, str(record_id)),
            )
            row = cur.fetchone()
            return dict(row["payload"]) if row else None


def list_records(
    tenant_id: str,
    module_name: str,
    record_kind: str,
) -> list[dict[str, Any]]:
    tid = stable_uuid(tenant_id)
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT record_id, payload, created_at, updated_at FROM module_records
                WHERE tenant_id = %s AND module_name = %s AND record_kind = %s
                ORDER BY updated_at ASC
                """,
                (tid, module_name, record_kind),
            )
            return [dict(r["payload"]) for r in cur.fetchall()]


def list_all_tenant_records(
    module_name: str,
    record_kind: str,
) -> list[dict[str, Any]]:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT payload FROM module_records
                WHERE module_name = %s AND record_kind = %s
                ORDER BY updated_at ASC
                """,
                (module_name, record_kind),
            )
            return [dict(r["payload"]) for r in cur.fetchall()]


def delete_record(
    tenant_id: str,
    module_name: str,
    record_kind: str,
    record_id: str,
) -> bool:
    tid = stable_uuid(tenant_id)
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM module_records
                WHERE tenant_id = %s AND module_name = %s AND record_kind = %s AND record_id = %s
                """,
                (tid, module_name, record_kind, str(record_id)),
            )
            return cur.rowcount > 0


def count_records(tenant_id: str, module_name: str, record_kind: str) -> int:
    tid = stable_uuid(tenant_id)
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*) AS cnt FROM module_records
                WHERE tenant_id = %s AND module_name = %s AND record_kind = %s
                """,
                (tid, module_name, record_kind),
            )
            row = cur.fetchone()
            return int(row["cnt"]) if row else 0


def execute_sql(sql: str, params: tuple[Any, ...] = ()) -> int:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.rowcount


def fetch_one(sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
            return dict(row) if row else None


def fetch_all(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]


def is_postgres_available() -> bool:
    try:
        row = fetch_one("SELECT 1 AS ok")
        return bool(row and row.get("ok") == 1)
    except Exception:
        return False


def clear_module_for_tenant(tenant_id: str, module_name: str) -> int:
    tid = stable_uuid(tenant_id)
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM module_records WHERE tenant_id = %s AND module_name = %s",
                (tid, module_name),
            )
            return cur.rowcount
