"""Memory module for AGO."""

from pydantic import BaseModel

class MemoryItem(BaseModel):
    memory_id: str
    content: str
    memory_type: str = "episodic"
