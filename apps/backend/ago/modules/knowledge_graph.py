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

from ago.db import pg_store
from ago.domain import BusinessRuleViolation, TenantIsolationViolation

_MODULE = "knowledge_graph"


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


def _fetch_any_tenant(record_kind: str, record_id: str) -> dict[str, Any] | None:
    row = pg_store.fetch_one(
        "SELECT payload FROM module_records WHERE module_name = %s AND record_kind = %s AND record_id = %s LIMIT 1",
        (_MODULE, record_kind, str(record_id)),
    )
    return dict(row["payload"]) if row else None


class KnowledgeGraphRepository:
    """Thread-safe tenant-scoped knowledge graph with BFS traversal and versioning (PostgreSQL-backed)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _check_acl(self, node: KGEntity, actor_role: str | None) -> None:
        if node.acl_roles and actor_role is not None and actor_role not in node.acl_roles:
            raise TenantIsolationViolation(
                f"Role '{actor_role}' lacks ACL access to knowledge node '{node.entity_id}'"
            )

    def _get_node_raw(self, tenant_id: str, entity_id: str) -> KGEntity:
        data = pg_store.get_record(tenant_id, _MODULE, "node", entity_id)
        if data is None:
            other = _fetch_any_tenant("node", entity_id)
            if other is not None:
                self._assert_tenant(other.get("tenant_id", ""), tenant_id, entity_id)
            raise BusinessRuleViolation(f"KG entity '{entity_id}' not found")
        return KGEntity.model_validate(data)

    def _log(self, tenant_id: str, entity_id: str, action: str, actor_id: str, details: dict[str, Any]) -> None:
        entry = KGAuditEntry(
            tenant_id=tenant_id,
            entity_id=entity_id,
            action=action,
            actor_id=actor_id,
            details=details,
        )
        pg_store.upsert_record(tenant_id, _MODULE, "audit", entry.audit_id, entry.model_dump(mode="json"))

    def upsert_entity(self, entity: KGEntity, actor_id: str | None = None) -> KGEntity:
        with self._lock:
            existing_data = pg_store.get_record(entity.tenant_id, _MODULE, "node", entity.entity_id)
            if existing_data is None:
                other = _fetch_any_tenant("node", entity.entity_id)
                if other is not None:
                    self._assert_tenant(other.get("tenant_id", ""), entity.tenant_id, entity.entity_id)
            else:
                existing = KGEntity.model_validate(existing_data)
                self._assert_tenant(existing.tenant_id, entity.tenant_id, entity.entity_id)
                entity.version = existing.version + 1
                entity.updated_at = _now_iso()
            encoded = entity.model_dump(mode="json")
            pg_store.upsert_record(entity.tenant_id, _MODULE, "node", entity.entity_id, encoded)
            pg_store.upsert_record(
                entity.tenant_id, _MODULE, "node_version", f"{entity.entity_id}:v{entity.version}", encoded
            )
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
            node = self._get_node_raw(tenant_id, entity_id)
            self._check_acl(node, actor_role)
            return node.model_copy(deep=True)

    def list_entities(
        self,
        tenant_id: str,
        node_type: NodeType | None = None,
        actor_role: str | None = None,
    ) -> list[KGEntity]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "node")
            results: list[KGEntity] = []
            for n in (KGEntity.model_validate(r) for r in rows):
                if n.tenant_id != tenant_id:
                    continue
                if node_type is not None and n.node_type != node_type:
                    continue
                if n.acl_roles and actor_role is not None and actor_role not in n.acl_roles:
                    continue
                results.append(n)
            return results

    def add_edge(self, edge: KGEdge) -> KGEdge:
        with self._lock:
            src_data = pg_store.get_record(edge.tenant_id, _MODULE, "node", edge.source_id)
            if src_data is None:
                other = _fetch_any_tenant("node", edge.source_id)
                if other is not None:
                    self._assert_tenant(other.get("tenant_id", ""), edge.tenant_id, edge.source_id)
                raise BusinessRuleViolation(f"Source node '{edge.source_id}' not found")
            tgt_data = pg_store.get_record(edge.tenant_id, _MODULE, "node", edge.target_id)
            if tgt_data is None:
                other = _fetch_any_tenant("node", edge.target_id)
                if other is not None:
                    self._assert_tenant(other.get("tenant_id", ""), edge.tenant_id, edge.target_id)
                raise BusinessRuleViolation(f"Target node '{edge.target_id}' not found")
            pg_store.upsert_record(edge.tenant_id, _MODULE, "edge", edge.edge_id, edge.model_dump(mode="json"))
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

            nodes = {n.entity_id: n for n in self.list_entities(tenant_id)}
            edge_rows = pg_store.list_records(tenant_id, _MODULE, "edge")
            adj: dict[str, list[KGEdge]] = {}
            for e in (KGEdge.model_validate(r) for r in edge_rows):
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
                    node = nodes.get(nxt)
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
            rows = pg_store.list_records(tenant_id, _MODULE, "node_version")
            versions = [
                v
                for v in (KGEntity.model_validate(r) for r in rows)
                if v.tenant_id == tenant_id and v.entity_id == entity_id
            ]
            versions.sort(key=lambda v: v.version)
            return versions


_default_repo = KnowledgeGraphRepository()


def get_knowledge_graph_repo() -> KnowledgeGraphRepository:
    return _default_repo
