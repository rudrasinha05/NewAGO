"""S31 Knowledge Graph Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from ago.modules.knowledge_graph import (
    KGEdge,
    KGEntity,
    NodeType,
    get_knowledge_graph_repo,
)

router = APIRouter(prefix="/knowledge-graph", tags=["knowledge_graph"])


@router.post("/entities")
def add_entity(entity: KGEntity) -> KGEntity:
    return get_knowledge_graph_repo().upsert_entity(entity)


@router.get("/entities")
def list_entities(
    tenant_id: str = Query(default="default"),
    node_type: NodeType | None = Query(default=None),
    actor_role: str | None = Query(default=None),
) -> list[KGEntity]:
    return get_knowledge_graph_repo().list_entities(
        tenant_id, node_type=node_type, actor_role=actor_role
    )


@router.get("/entities/{entity_id}")
def get_entity(
    entity_id: str,
    tenant_id: str = Query(default="default"),
    actor_role: str | None = Query(default=None),
) -> KGEntity:
    return get_knowledge_graph_repo().get_entity(tenant_id, entity_id, actor_role=actor_role)


@router.get("/entities/{entity_id}/versions")
def get_entity_versions(
    entity_id: str, tenant_id: str = Query(default="default")
) -> list[KGEntity]:
    return get_knowledge_graph_repo().get_versions(tenant_id, entity_id)


@router.post("/edges")
def add_edge(edge: KGEdge) -> KGEdge:
    return get_knowledge_graph_repo().add_edge(edge)


@router.get("/path")
def find_path(
    start_id: str = Query(...),
    end_id: str = Query(...),
    max_depth: int = Query(default=6, ge=1, le=20),
    tenant_id: str = Query(default="default"),
    actor_role: str | None = Query(default=None),
) -> dict[str, Any]:
    return get_knowledge_graph_repo().bfs_path(
        tenant_id=tenant_id,
        start_id=start_id,
        end_id=end_id,
        max_depth=max_depth,
        actor_role=actor_role,
    )
