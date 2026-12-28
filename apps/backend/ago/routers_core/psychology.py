"""Psychology Router."""

from fastapi import APIRouter
from ago.modules.psychology import AgentState

router = APIRouter(prefix="/psychology", tags=["psychology"])

@router.get("/agent/{agent_id}")
def get_agent_state(agent_id: str):
    return AgentState(agent_id=agent_id)
