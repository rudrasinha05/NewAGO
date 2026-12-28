"""Knowledge Graph module for AGO."""

from pydantic import BaseModel

class KGEntity(BaseModel):
    entity_id: str
    label: str
    properties: dict = {}
