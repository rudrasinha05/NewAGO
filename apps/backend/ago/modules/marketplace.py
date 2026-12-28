"""Marketplace module for AGO."""

from pydantic import BaseModel

class MarketplaceItem(BaseModel):
    item_id: str
    name: str
    item_type: str  # plugin, skill, template
    author: str
