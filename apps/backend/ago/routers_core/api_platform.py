"""API Platform Router."""

from fastapi import APIRouter
from ago.modules.api_platform import APIEndpointRegistration

router = APIRouter(prefix="/api-platform", tags=["api_platform"])

@router.post("/endpoints")
def register_endpoint(endpoint: APIEndpointRegistration):
    return endpoint
