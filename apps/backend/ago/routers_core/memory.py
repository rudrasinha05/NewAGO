"""S09 Memory Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from ago.modules.memory import MemoryItem, MemoryScope, get_memory_repo

router = APIRouter(prefix="/memory", tags=["memory"])


class ConsolidatePayload(BaseModel):
    tenant_id: str = "default"
    scope: MemoryScope
    scope_id: str
    memory_ids: list[str]
    actor_id: str = "system"


class CorrectProvenancePayload(BaseModel):
    tenant_id: str = "default"
    new_content: str
    new_provenance: str
    actor_id: str = "system"


@router.post("/items")
def add_memory(item: MemoryItem) -> MemoryItem:
    return get_memory_repo().add(item)


@router.get("/search")
def search_memory(
    q: str = Query(...),
    tenant_id: str = Query(default="default"),
    scope: MemoryScope | None = Query(default=None),
    scope_id: str | None = Query(default=None),
    top_k: int = Query(default=5, ge=1, le=50),
) -> list[dict[str, Any]]:
    hits = get_memory_repo().search(
        tenant_id=tenant_id,
        query=q,
        scope=scope,
        scope_id=scope_id,
        top_k=top_k,
    )
    return [
        {
            "memory": h["memory"].model_dump(),
            "score": h["score"],
            "keyword_score": h["keyword_score"],
            "semantic_score": h["semantic_score"],
        }
        for h in hits
    ]


@router.post("/consolidate")
def consolidate_memories(payload: ConsolidatePayload) -> MemoryItem:
    return get_memory_repo().consolidate(
        tenant_id=payload.tenant_id,
        scope=payload.scope,
        scope_id=payload.scope_id,
        memory_ids=payload.memory_ids,
        actor_id=payload.actor_id,
    )


@router.post("/items/{memory_id}/correct")
def correct_memory(memory_id: str, payload: CorrectProvenancePayload) -> MemoryItem:
    return get_memory_repo().correct_provenance(
        tenant_id=payload.tenant_id,
        memory_id=memory_id,
        new_content=payload.new_content,
        new_provenance=payload.new_provenance,
        actor_id=payload.actor_id,
    )


@router.delete("/items/{memory_id}")
def forget_memory(
    memory_id: str,
    tenant_id: str = Query(default="default"),
    actor_id: str = Query(default="system"),
    reason: str = Query(default="retention_policy"),
) -> dict[str, Any]:
    deleted = get_memory_repo().forget(tenant_id, memory_id, actor_id, reason=reason)
    return {"deleted": deleted, "memory_id": memory_id}
