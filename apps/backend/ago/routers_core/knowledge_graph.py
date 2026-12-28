"""Knowledge Graph Router."""

from fastapi import APIRouter
from ago.modules.knowledge_graph import KGEntity

router = APIRouter(prefix="/knowledge-graph", tags=["knowledge_graph"])

@router.post("/entities")
def add_entity(entity: KGEntity):
    return entity
