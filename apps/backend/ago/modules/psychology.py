"""Psychology module for AGO."""

from pydantic import BaseModel

class AgentState(BaseModel):
    agent_id: str
    morale: float = 1.0
    confidence: float = 1.0
