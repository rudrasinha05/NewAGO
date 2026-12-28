"""Planning Router."""

from fastapi import APIRouter
from ago.modules.planning import PlanItem

router = APIRouter(prefix="/planning", tags=["planning"])

@router.post("/items")
def create_plan(item: PlanItem):
    return item
