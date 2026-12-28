"""API Platform module for AGO."""

from pydantic import BaseModel

class APIEndpointRegistration(BaseModel):
    endpoint_id: str
    path: str
    method: str
    active: bool = True
