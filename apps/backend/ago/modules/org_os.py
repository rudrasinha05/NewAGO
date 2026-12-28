"""Organization OS module for AGO."""

from typing import List, Dict, Any, Optional
from pydantic import BaseModel

class OrgNode(BaseModel):
    id: str
    name: str
    role: str
    reports_to: Optional[str] = None

class BoardVote(BaseModel):
    seat_id: int
    seat_name: str
    vote: str  # approve, oppose, abstain
    reason: str

class BoardDebateSession(BaseModel):
    proposal_id: str
    votes: List[BoardVote] = []
    status: str = "pending"  # passed, vetoed, overridden
    veto_exercised: bool = False
    override_exercised: bool = False

def evaluate_board_consensus(session: BoardDebateSession) -> str:
    """Evaluate 5-seat Board debate, vote, veto, and Founder override."""
    approves = sum(1 for v in session.votes if v.vote == "approve")
    opposes = sum(1 for v in session.votes if v.vote == "oppose")
    if session.override_exercised:
        return "overridden_by_founder"
    if session.veto_exercised:
        return "vetoed"
    if approves >= 3:
        session.status = "passed"
        return "passed"
    session.status = "rejected"
    return "rejected"
