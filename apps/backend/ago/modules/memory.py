"""S09 Hierarchical Memory Module for AGO.

Supports employee/department/project/company memory scopes, episodic/short-term/
semantic memory types, hybrid keyword + vector cosine semantic search, memory
consolidation/summarization, retention/forgetting, and provenance correction.
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ago.domain import BusinessRuleViolation, TenantIsolationViolation


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


MemoryScope = Literal["employee", "department", "project", "company"]


def _tokenize(text: str) -> list[str]:
    return [tok for tok in re.findall(r"[a-z0-9_]+", text.lower()) if len(tok) > 1]


def _embed_text(text: str, dim: int = 32) -> list[float]:
    vec = [0.0] * dim
    tokens = _tokenize(text)
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = digest[0] % dim
        sign = 1.0 if (digest[1] & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class MemoryItem(BaseModel):
    """Backward-compatible memory record."""

    memory_id: str
    content: str
    memory_type: str = "episodic"
    tenant_id: str = "default"
    scope: MemoryScope = "project"
    scope_id: str = "default"
    provenance: str = "unspecified"
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    embedding: list[float] | None = None
    retention_until: str | None = None
    corrected_from_id: str | None = None
    archived: bool = False
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


class MemoryAuditEntry(BaseModel):
    audit_id: str = Field(default_factory=lambda: _new_id("mem-aud"))
    tenant_id: str
    memory_id: str
    action: str
    actor_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=_now_iso)


class MemoryRepository:
    """Thread-safe tenant-scoped hierarchical memory store."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._items: dict[str, MemoryItem] = {}
        self._audit: list[MemoryAuditEntry] = []

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _log(self, tenant_id: str, memory_id: str, action: str, actor_id: str, details: dict[str, Any]) -> None:
        self._audit.append(
            MemoryAuditEntry(
                tenant_id=tenant_id,
                memory_id=memory_id,
                action=action,
                actor_id=actor_id,
                details=details,
            )
        )

    def add(self, item: MemoryItem, actor_id: str = "system") -> MemoryItem:
        with self._lock:
            if item.embedding is None:
                item.embedding = _embed_text(item.content)
            self._items[item.memory_id] = item
            self._log(
                item.tenant_id,
                item.memory_id,
                "memory_added",
                actor_id,
                {"scope": item.scope, "scope_id": item.scope_id, "memory_type": item.memory_type},
            )
            return item.model_copy(deep=True)

    def search(
        self,
        tenant_id: str,
        query: str,
        scope: MemoryScope | None = None,
        scope_id: str | None = None,
        top_k: int = 5,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        query_tokens = set(_tokenize(query))
        query_vec = _embed_text(query)
        scored: list[dict[str, Any]] = []
        with self._lock:
            for item in self._items.values():
                if item.tenant_id != tenant_id:
                    continue
                if item.archived and not include_archived:
                    continue
                if scope is not None and item.scope != scope:
                    continue
                if scope_id is not None and item.scope_id != scope_id:
                    continue

                item_tokens = set(_tokenize(item.content))
                kw_score = (
                    len(query_tokens & item_tokens) / max(1, len(query_tokens))
                    if query_tokens
                    else 0.0
                )
                emb = item.embedding or _embed_text(item.content)
                cos_score = _cosine_similarity(query_vec, emb) if len(query_vec) == len(emb) else 0.0
                combined = round((0.5 * kw_score) + (0.4 * max(0.0, cos_score)) + (0.1 * item.importance), 4)
                scored.append(
                    {
                        "memory": item.model_copy(deep=True),
                        "score": combined,
                        "keyword_score": round(kw_score, 4),
                        "semantic_score": round(cos_score, 4),
                    }
                )
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:top_k]

    def consolidate(
        self,
        tenant_id: str,
        scope: MemoryScope,
        scope_id: str,
        memory_ids: list[str],
        actor_id: str,
    ) -> MemoryItem:
        with self._lock:
            sources: list[MemoryItem] = []
            for mid in memory_ids:
                item = self._items.get(mid)
                if item is None:
                    raise BusinessRuleViolation(f"Memory '{mid}' not found")
                self._assert_tenant(item.tenant_id, tenant_id, mid)
                sources.append(item)

            if not sources:
                raise BusinessRuleViolation("At least one memory_id is required for consolidation")

            combined_text = " | ".join(s.content.strip() for s in sources)
            summary = MemoryItem(
                memory_id=_new_id("mem-sum"),
                content=f"[CONSOLIDATED x{len(sources)}] {combined_text}",
                memory_type="consolidated",
                tenant_id=tenant_id,
                scope=scope,
                scope_id=scope_id,
                provenance=f"consolidated:{','.join(memory_ids)}",
                importance=round(max(s.importance for s in sources), 2),
                embedding=_embed_text(combined_text),
            )
            self._items[summary.memory_id] = summary
            for s in sources:
                s.archived = True
                s.updated_at = _now_iso()
            self._log(
                tenant_id,
                summary.memory_id,
                "memories_consolidated",
                actor_id,
                {"source_memory_ids": memory_ids},
            )
            return summary.model_copy(deep=True)

    def correct_provenance(
        self,
        tenant_id: str,
        memory_id: str,
        new_content: str,
        new_provenance: str,
        actor_id: str,
    ) -> MemoryItem:
        with self._lock:
            old = self._items.get(memory_id)
            if old is None:
                raise BusinessRuleViolation(f"Memory '{memory_id}' not found")
            self._assert_tenant(old.tenant_id, tenant_id, memory_id)
            old.archived = True
            old.updated_at = _now_iso()
            corrected = MemoryItem(
                memory_id=_new_id("mem-cor"),
                content=new_content,
                memory_type=old.memory_type,
                tenant_id=tenant_id,
                scope=old.scope,
                scope_id=old.scope_id,
                provenance=new_provenance,
                importance=old.importance,
                embedding=_embed_text(new_content),
                corrected_from_id=memory_id,
            )
            self._items[corrected.memory_id] = corrected
            self._log(
                tenant_id,
                corrected.memory_id,
                "memory_corrected",
                actor_id,
                {"corrected_from_id": memory_id, "new_provenance": new_provenance},
            )
            return corrected.model_copy(deep=True)

    def forget(self, tenant_id: str, memory_id: str, actor_id: str, reason: str = "retention_policy") -> bool:
        with self._lock:
            item = self._items.get(memory_id)
            if item is None:
                raise BusinessRuleViolation(f"Memory '{memory_id}' not found")
            self._assert_tenant(item.tenant_id, tenant_id, memory_id)
            del self._items[memory_id]
            self._log(tenant_id, memory_id, "memory_forgotten", actor_id, {"reason": reason})
            return True


_default_repo = MemoryRepository()


def get_memory_repo() -> MemoryRepository:
    return _default_repo
