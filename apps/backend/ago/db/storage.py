"""Object Storage, Vector Similarity Index, Redis Guard, Retention & Backup Manifests (S07 A07.03..07.08, LOC-005)."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from ago.config import AgoSettings, get_settings
from ago.db.pool import GuardViolationError


@dataclass(frozen=True, slots=True)
class RetentionPolicy:
    """Explicit data retention and archival rules per table family (S07 A07.07)."""

    table_group: str
    active_retention_days: int
    immutable_audit_protected: bool
    purge_strategy: str


DEFAULT_RETENTION_POLICIES: tuple[RetentionPolicy, ...] = (
    RetentionPolicy(
        table_group="audit_logs, approvals, board_deliberations, qa_runs, releases",
        active_retention_days=3650,
        immutable_audit_protected=True,
        purge_strategy="never_purge_immutable_evidence",
    ),
    RetentionPolicy(
        table_group="projects, project_modules, stages, tasks, task_attempts",
        active_retention_days=1825,
        immutable_audit_protected=True,
        purge_strategy="archive_only_with_founder_approval",
    ),
    RetentionPolicy(
        table_group="sessions, events_outbox",
        active_retention_days=90,
        immutable_audit_protected=False,
        purge_strategy="delete_expired_revoked_or_delivered_after_window",
    ),
    RetentionPolicy(
        table_group="memory_records",
        active_retention_days=365,
        immutable_audit_protected=False,
        purge_strategy="consolidate_to_semantic_and_mark_forgotten_at",
    ),
)


def assert_redis_justified(use_case: str, settings: AgoSettings | None = None) -> None:
    """S07 A07.03: Redis is permitted ONLY for explicitly justified ephemeral cache/queue workloads."""
    cfg = settings or get_settings()
    allowed_use_cases = {"ephemeral_rate_limit_cache", "ephemeral_session_revocation_bloom", "worker_wake_hint"}
    if not cfg.redis_enabled:
        raise GuardViolationError("Redis is disabled by default (AGO_REDIS_ENABLED=false, S07 A07.03).")
    if use_case not in allowed_use_cases:
        raise GuardViolationError(
            f"Redis use case {use_case!r} rejected; PostgreSQL is the sole durable source of truth (S07 A07.03)."
        )


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Deterministic cosine similarity for semantic memory & skill vector ranking (S07 A07.05, S09 A09.04)."""
    if not vec_a or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class ContentAddressedObjectStore:
    """Local content-addressed document & artifact object storage with no-overwrite guarantee (S07 A07.06)."""

    def __init__(self, root_dir: str | Path | None = None) -> None:
        cfg = get_settings()
        self.root_dir = Path(root_dir or cfg.object_storage_dir).resolve()

    def put_bytes(self, tenant_id: str, payload: bytes, *, media_type: str = "application/octet-stream") -> dict[str, str | int]:
        if not tenant_id.strip():
            raise GuardViolationError("Object storage requires a non-empty tenant_id.")
        digest = hashlib.sha256(payload).hexdigest()
        shard_dir = self.root_dir / tenant_id.strip() / digest[:2]
        shard_dir.mkdir(parents=True, exist_ok=True)
        blob_path = shard_dir / f"{digest}.bin"
        meta_path = shard_dir / f"{digest}.meta.json"
        if not blob_path.exists():
            blob_path.write_bytes(payload)
            meta_path.write_text(
                json.dumps(
                    {
                        "sha256": digest,
                        "tenant_id": tenant_id.strip(),
                        "size_bytes": len(payload),
                        "media_type": media_type,
                        "stored_at": datetime.now(UTC).isoformat(),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        return {"sha256": digest, "size_bytes": len(payload), "path": str(blob_path)}

    def get_bytes(self, tenant_id: str, sha256_digest: str) -> bytes:
        blob_path = self.root_dir / tenant_id.strip() / sha256_digest[:2] / f"{sha256_digest}.bin"
        if not blob_path.is_file():
            raise FileNotFoundError(f"Object {sha256_digest} not found for tenant {tenant_id}.")
        data = blob_path.read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        if actual != sha256_digest:
            raise GuardViolationError(f"Object integrity mismatch: expected {sha256_digest}, got {actual}.")
        return data


@dataclass(frozen=True, slots=True)
class BackupManifest:
    """Integrity manifest for guarded no-overwrite local PostgreSQL & object backups (A11.L03, LOC-005)."""

    backup_id: str
    created_at_utc: str
    dump_filename: str
    dump_sha256: str
    dump_size_bytes: int
    migration_head_version: str
    migration_checksums_sha256: str


def create_backup_manifest(
    *,
    backup_id: str,
    dump_file: Path,
    manifest_path: Path,
    migration_head_version: str,
    migration_checksums_sha256: str,
) -> BackupManifest:
    """Write an immutable backup manifest, refusing to overwrite any pre-existing manifest (A11.L03)."""
    if manifest_path.exists():
        raise GuardViolationError(
            f"Refusing to overwrite existing backup manifest {manifest_path} (A11.L03, LOC-005)."
        )
    if not dump_file.is_file():
        raise FileNotFoundError(f"Database dump file missing: {dump_file}")

    raw = dump_file.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    manifest = BackupManifest(
        backup_id=backup_id,
        created_at_utc=datetime.now(UTC).isoformat(),
        dump_filename=dump_file.name,
        dump_sha256=digest,
        dump_size_bytes=len(raw),
        migration_head_version=migration_head_version,
        migration_checksums_sha256=migration_checksums_sha256,
    )
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(asdict(manifest), indent=2), encoding="utf-8")
    return manifest


def verify_backup_manifest(manifest_path: Path, dump_file: Path) -> bool:
    """Verify backup dump file against its recorded SHA-256 and byte length before restore (A07.08, LOC-005)."""
    if not manifest_path.is_file() or not dump_file.is_file():
        return False
    meta = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw = dump_file.read_bytes()
    return (
        len(raw) == int(meta.get("dump_size_bytes", -1))
        and hashlib.sha256(raw).hexdigest() == str(meta.get("dump_sha256", ""))
    )
