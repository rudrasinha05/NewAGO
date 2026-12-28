"""Digital Twin module for AGO."""

from pydantic import BaseModel

class SimulationScenario(BaseModel):
    scenario_id: str
    target_domain: str
    parameters: dict
