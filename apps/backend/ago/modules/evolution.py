"""Evolution module for AGO."""

from pydantic import BaseModel

class EvolutionRecord(BaseModel):
    generation: int
    mutation_type: str
    description: str
