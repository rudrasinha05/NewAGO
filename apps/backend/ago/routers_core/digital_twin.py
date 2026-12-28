"""Digital Twin Router."""

from fastapi import APIRouter
from ago.modules.digital_twin import SimulationScenario

router = APIRouter(prefix="/digital-twin", tags=["digital_twin"])

@router.post("/simulate")
def simulate(scenario: SimulationScenario):
    return {"result": "success", "scenario": scenario}
