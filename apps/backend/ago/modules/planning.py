"""Planning module for AGO."""

from pydantic import BaseModel

class PlanItem(BaseModel):
    plan_id: str
    goal: str
    status: str = "draft"
