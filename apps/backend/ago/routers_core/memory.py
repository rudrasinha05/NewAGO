"""Memory Router."""

from fastapi import APIRouter
from ago.modules.memory import MemoryItem

router = APIRouter(prefix="/memory", tags=["memory"])

@router.post("/items")
def add_memory(item: MemoryItem):
    return item
