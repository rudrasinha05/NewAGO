"""Economics module for AGO (virtual credits != money)."""

from pydantic import BaseModel

class VirtualCreditAccount(BaseModel):
    account_id: str
    balance: float = 1000.0
    currency_type: str = "virtual_credits" # != real money
