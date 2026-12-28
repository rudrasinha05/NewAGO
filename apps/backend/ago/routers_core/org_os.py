"""Org OS Router."""

from fastapi import APIRouter
from ago.modules.org_os import BoardDebateSession, evaluate_board_consensus

router = APIRouter(prefix="/org-os", tags=["org_os"])

@router.post("/board-debate")
def evaluate_debate(session: BoardDebateSession):
    result = evaluate_board_consensus(session)
    return {"consensus": result, "session": session}
