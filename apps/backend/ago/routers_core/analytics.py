"""S33 Analytics Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from ago.modules.analytics import (
    AnalyticsMetric,
    KPIDomain,
    ScheduledReportDefinition,
    get_analytics_repo,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.post("/metrics")
def record_metric(metric: AnalyticsMetric) -> AnalyticsMetric:
    return get_analytics_repo().record_metric(metric)


@router.get("/kpis")
def compute_kpis(
    tenant_id: str = Query(default="default"),
    domain: KPIDomain | None = Query(default=None),
    metric_name: str | None = Query(default=None),
) -> dict[str, Any]:
    return get_analytics_repo().compute_kpis(
        tenant_id=tenant_id, domain=domain, metric_name=metric_name
    )


@router.get("/anomalies")
def detect_anomalies(
    metric_name: str = Query(...),
    tenant_id: str = Query(default="default"),
    z_threshold: float = Query(default=2.0, gt=0.0),
) -> dict[str, Any]:
    return get_analytics_repo().detect_anomalies(
        tenant_id=tenant_id, metric_name=metric_name, z_threshold=z_threshold
    )


@router.post("/reports")
def create_report(report: ScheduledReportDefinition) -> ScheduledReportDefinition:
    return get_analytics_repo().create_report(report)


@router.get("/reports")
def list_reports(tenant_id: str = Query(default="default")) -> list[ScheduledReportDefinition]:
    return get_analytics_repo().list_reports(tenant_id)
