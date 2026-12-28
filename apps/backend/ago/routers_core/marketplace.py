"""Marketplace Router."""

from fastapi import APIRouter
from ago.modules.marketplace import MarketplaceItem

router = APIRouter(prefix="/marketplace", tags=["marketplace"])

@router.post("/items")
def publish_item(item: MarketplaceItem):
    return item
