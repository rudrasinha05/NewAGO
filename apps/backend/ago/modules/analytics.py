"""Analytics module for AGO."""

from pydantic import BaseModel

class AnalyticsMetric(BaseModel):
    metric_name: str
    value: float
    timestamp: str
