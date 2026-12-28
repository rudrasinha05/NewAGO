"""Economics Router."""

from fastapi import APIRouter
from ago.modules.economics import VirtualCreditAccount

router = APIRouter(prefix="/economics", tags=["economics"])

@router.get("/account/{account_id}")
def get_account(account_id: str):
    return VirtualCreditAccount(account_id=account_id)
