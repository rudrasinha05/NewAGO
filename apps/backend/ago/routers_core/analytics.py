"""Analytics Router."""

from fastapi import APIRouter
from ago.modules.analytics import AnalyticsMetric

router = APIRouter(prefix="/analytics", tags=["analytics"])

@router.post("/metrics")
def record_metric(metric: AnalyticsMetric):
    return metric
