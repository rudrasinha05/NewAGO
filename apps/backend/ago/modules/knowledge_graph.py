"""S31 Knowledge Graph Module for AGO.

Typed nodes (fact, policy, artifact, decision, entity) and typed edges
(supports, contradicts, depends_on, references) with provenance tracking,
versioning, tenant ACL isolation, and BFS path traversal.
"""

from __future__ import annotations

import threading
import uuid
from collections import deque
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ago.domain import BusinessRuleViolation, TenantIsolationViolation


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


NodeType = Literal["fact", "policy", "artifact", "decision", "entity"]
EdgeType = Literal["supports", "contradicts", "depends_on", "references"]


class KGEntity(BaseModel):
    """Backward-compatible knowledge graph node/entity."""

    entity_id: str
    label: str
    properties: dict[str, Any] = Field(default_factory=dict)
    tenant_id: str = "default"
    node_type: NodeType = "entity"
    provenance: str = "unspecified"
    version: int = 1
    acl_roles: list[str] = Field(default_factory=list)
    created_by: str = "system"
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


class KGEdge(BaseModel):
    edge_id: str = Field(default_factory=lambda: _new_id("kg-edge"))
    tenant_id: str = "default"
    source_id: str
    target_id: str
    edge_type: EdgeType
    weight: float = Field(default=1.0, ge=0.0, le=10.0)
    provenance: str = "unspecified"
    created_by: str = "system"
    created_at: str = Field(default_factory=_now_iso)


class KGAuditEntry(BaseModel):
    audit_id: str = Field(default_factory=lambda: _new_id("kg-aud"))
    tenant_id: str
    entity_id: str
    action: str
    actor_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=_now_iso)


class KnowledgeGraphRepository:
    """Thread-safe tenant-scoped knowledge graph with BFS traversal and versioning."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._nodes: dict[str, KGEntity] = {}
        self._node_versions: dict[str, list[KGEntity]] = {}
        self._edges: dict[str, KGEdge] = {}
        self._audit: list[KGAuditEntry] = []

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _check_acl(self, node: KGEntity, actor_role: str | None) -> None:
        if node.acl_roles and actor_role is not None and actor_role not in node.acl_roles:
            raise TenantIsolationViolation(
                f"Role '{actor_role}' lacks ACL access to knowledge node '{node.entity_id}'"
            )

    def _log(self, tenant_id: str, entity_id: str, action: str, actor_id: str, details: dict[str, Any]) -> None:
        self._audit.append(
            KGAuditEntry(
                tenant_id=tenant_id,
                entity_id=entity_id,
                action=action,
                actor_id=actor_id,
                details=details,
            )
        )

    def upsert_entity(self, entity: KGEntity, actor_id: str | None = None) -> KGEntity:
        with self._lock:
            existing = self._nodes.get(entity.entity_id)
            if existing is not None:
                self._assert_tenant(existing.tenant_id, entity.tenant_id, entity.entity_id)
                entity.version = existing.version + 1
                entity.updated_at = _now_iso()
            self._nodes[entity.entity_id] = entity
            self._node_versions.setdefault(entity.entity_id, []).append(entity.model_copy(deep=True))
            self._log(
                entity.tenant_id,
                entity.entity_id,
                "node_upserted",
                actor_id or entity.created_by,
                {"node_type": entity.node_type, "version": entity.version, "provenance": entity.provenance},
            )
            return entity.model_copy(deep=True)

    def get_entity(
        self, tenant_id: str, entity_id: str, actor_role: str | None = None
    ) -> KGEntity:
        with self._lock:
            node = self._nodes.get(entity_id)
            if node is None:
                raise BusinessRuleViolation(f"KG entity '{entity_id}' not found")
            self._assert_tenant(node.tenant_id, tenant_id, entity_id)
            self._check_acl(node, actor_role)
            return node.model_copy(deep=True)

    def list_entities(
        self,
        tenant_id: str,
        node_type: NodeType | None = None,
        actor_role: str | None = None,
    ) -> list[KGEntity]:
        with self._lock:
            results: list[KGEntity] = []
            for n in self._nodes.values():
                if n.tenant_id != tenant_id:
                    continue
                if node_type is not None and n.node_type != node_type:
                    continue
                if n.acl_roles and actor_role is not None and actor_role not in n.acl_roles:
                    continue
                results.append(n.model_copy(deep=True))
            return results

    def add_edge(self, edge: KGEdge) -> KGEdge:
        with self._lock:
            src = self._nodes.get(edge.source_id)
            tgt = self._nodes.get(edge.target_id)
            if src is None:
                raise BusinessRuleViolation(f"Source node '{edge.source_id}' not found")
            if tgt is None:
                raise BusinessRuleViolation(f"Target node '{edge.target_id}' not found")
            self._assert_tenant(src.tenant_id, edge.tenant_id, edge.source_id)
            self._assert_tenant(tgt.tenant_id, edge.tenant_id, edge.target_id)
            self._edges[edge.edge_id] = edge
            self._log(
                edge.tenant_id,
                edge.edge_id,
                "edge_added",
                edge.created_by,
                {
                    "source_id": edge.source_id,
                    "target_id": edge.target_id,
                    "edge_type": edge.edge_type,
                },
            )
            return edge.model_copy(deep=True)

    def bfs_path(
        self,
        tenant_id: str,
        start_id: str,
        end_id: str,
        max_depth: int = 6,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self.get_entity(tenant_id, start_id, actor_role=actor_role)
            self.get_entity(tenant_id, end_id, actor_role=actor_role)
            if start_id == end_id:
                return {"found": True, "path": [start_id], "edges": [], "depth": 0}

            adj: dict[str, list[KGEdge]] = {}
            for e in self._edges.values():
                if e.tenant_id == tenant_id:
                    adj.setdefault(e.source_id, []).append(e)

            visited: set[str] = {start_id}
            queue: deque[tuple[str, list[str], list[dict[str, str]]]] = deque([(start_id, [start_id], [])])

            while queue:
                cur, path, edge_trace = queue.popleft()
                if len(path) - 1 >= max_depth:
                    continue
                for edge in adj.get(cur, []):
                    nxt = edge.target_id
                    if nxt in visited:
                        continue
                    node = self._nodes.get(nxt)
                    if node is None or node.tenant_id != tenant_id:
                        continue
                    if node.acl_roles and actor_role is not None and actor_role not in node.acl_roles:
                        continue
                    new_path = path + [nxt]
                    new_edges = edge_trace + [
                        {"edge_id": edge.edge_id, "edge_type": edge.edge_type, "from": cur, "to": nxt}
                    ]
                    if nxt == end_id:
                        return {
                            "found": True,
                            "path": new_path,
                            "edges": new_edges,
                            "depth": len(new_edges),
                        }
                    visited.add(nxt)
                    queue.append((nxt, new_path, new_edges))

            return {"found": False, "path": [], "edges": [], "depth": -1}

    def get_versions(self, tenant_id: str, entity_id: str) -> list[KGEntity]:
        with self._lock:
            self.get_entity(tenant_id, entity_id)
            return [v.model_copy(deep=True) for v in self._node_versions.get(entity_id, [])]


_default_repo = KnowledgeGraphRepository()


def get_knowledge_graph_repo() -> KnowledgeGraphRepository:
    return _default_repo
