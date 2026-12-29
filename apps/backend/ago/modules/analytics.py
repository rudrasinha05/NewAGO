"""S33 Analytics & KPI Intelligence Module for AGO.

Computes executive, department, employee, finance, QA, and security KPIs strictly
from recorded event metrics (never synthetic revenue). Supports KPI lineage,
statistical z-score anomaly detection, and scheduled report definitions.
"""

from __future__ import annotations

import math
import threading
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.domain import BusinessRuleViolation

_MODULE = "analytics"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


KPIDomain = Literal["executive", "department", "employee", "finance", "qa", "security"]


class AnalyticsMetric(BaseModel):
    """Backward-compatible metric event record."""

    metric_name: str
    value: float
    timestamp: str
    tenant_id: str = "default"
    domain: KPIDomain = "executive"
    entity_id: str = "org"
    source_event_id: str | None = None
    is_synthetic: Literal[False] = False
    unit: str = "count"
    metadata: dict[str, Any] = Field(default_factory=dict)


class ScheduledReportDefinition(BaseModel):
    report_id: str = Field(default_factory=lambda: _new_id("ana-rpt"))
    tenant_id: str = "default"
    name: str
    domain: KPIDomain
    metric_names: list[str]
    cron_expression: str  # e.g. "0 9 * * 1"
    recipients: list[str] = Field(default_factory=list)
    enabled: bool = True
    created_by: str = "system"
    created_at: str = Field(default_factory=_now_iso)


class AnalyticsRepository:
    """Thread-safe tenant-scoped KPI analytics & anomaly detection repository (PostgreSQL-backed)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def record_metric(self, metric: AnalyticsMetric) -> AnalyticsMetric:
        with self._lock:
            record_id = _new_id("ana-met")
            pg_store.upsert_record(metric.tenant_id, _MODULE, "metric", record_id, metric.model_dump(mode="json"))
            return metric.model_copy(deep=True)

    def _list_metrics(self, tenant_id: str) -> list[AnalyticsMetric]:
        rows = pg_store.list_records(tenant_id, _MODULE, "metric")
        return [
            m
            for m in (AnalyticsMetric.model_validate(r) for r in rows)
            if m.tenant_id == tenant_id
        ]

    def compute_kpis(
        self,
        tenant_id: str,
        domain: KPIDomain | None = None,
        metric_name: str | None = None,
    ) -> dict[str, Any]:
        """Compute KPI aggregates with explicit event-count lineage."""
        with self._lock:
            filtered = [
                m
                for m in self._list_metrics(tenant_id)
                if (domain is None or m.domain == domain)
                and (metric_name is None or m.metric_name == metric_name)
            ]
            grouped: dict[str, list[AnalyticsMetric]] = {}
            for m in filtered:
                grouped.setdefault(m.metric_name, []).append(m)

            kpis: dict[str, Any] = {}
            for name, items in grouped.items():
                values = [i.value for i in items]
                avg = sum(values) / len(values)
                lineage_refs = [i.source_event_id for i in items if i.source_event_id]
                kpis[name] = {
                    "count": len(values),
                    "sum": round(sum(values), 4),
                    "avg": round(avg, 4),
                    "min": round(min(values), 4),
                    "max": round(max(values), 4),
                    "latest": values[-1],
                    "is_synthetic": False,
                    "lineage_event_ids": lineage_refs[-20:],
                }

            return {
                "tenant_id": tenant_id,
                "domain_filter": domain,
                "total_events_used": len(filtered),
                "synthetic_data_included": False,
                "kpis": kpis,
                "computed_at": _now_iso(),
            }

    def detect_anomalies(
        self,
        tenant_id: str,
        metric_name: str,
        z_threshold: float = 2.0,
    ) -> dict[str, Any]:
        """Detect statistical anomalies using population z-score."""
        with self._lock:
            series = [
                m
                for m in self._list_metrics(tenant_id)
                if m.metric_name == metric_name
            ]
            if len(series) < 3:
                return {
                    "metric_name": metric_name,
                    "sample_count": len(series),
                    "anomalies": [],
                    "note": "Need at least 3 data points for z-score anomaly detection",
                }
            values = [m.value for m in series]
            mean = sum(values) / len(values)
            variance = sum((v - mean) ** 2 for v in values) / len(values)
            std = math.sqrt(variance)
            anomalies: list[dict[str, Any]] = []
            if std > 0:
                for m in series:
                    z = (m.value - mean) / std
                    if abs(z) >= z_threshold:
                        anomalies.append(
                            {
                                "timestamp": m.timestamp,
                                "value": m.value,
                                "z_score": round(z, 3),
                                "source_event_id": m.source_event_id,
                                "entity_id": m.entity_id,
                            }
                        )
            return {
                "metric_name": metric_name,
                "sample_count": len(series),
                "mean": round(mean, 4),
                "stddev": round(std, 4),
                "z_threshold": z_threshold,
                "anomaly_count": len(anomalies),
                "anomalies": anomalies,
            }

    def create_report(self, report: ScheduledReportDefinition) -> ScheduledReportDefinition:
        with self._lock:
            if not report.metric_names:
                raise BusinessRuleViolation("Scheduled report must include at least one metric name")
            pg_store.upsert_record(report.tenant_id, _MODULE, "report", report.report_id, report.model_dump(mode="json"))
            return report.model_copy(deep=True)

    def list_reports(self, tenant_id: str) -> list[ScheduledReportDefinition]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "report")
            return [
                r
                for r in (ScheduledReportDefinition.model_validate(x) for x in rows)
                if r.tenant_id == tenant_id
            ]


_default_repo = AnalyticsRepository()


def get_analytics_repo() -> AnalyticsRepository:
    return _default_repo
