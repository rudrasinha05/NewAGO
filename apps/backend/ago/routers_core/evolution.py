"""Evolution Router."""

from fastapi import APIRouter
from ago.modules.evolution import EvolutionRecord

router = APIRouter(prefix="/evolution", tags=["evolution"])

@router.get("/status")
def evolution_status():
    return {"status": "active"}
