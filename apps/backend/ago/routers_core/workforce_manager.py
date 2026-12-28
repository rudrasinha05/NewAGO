"""Workforce Manager Router."""

from fastapi import APIRouter
from ago.modules.workforce_manager import WorkforceManager

router = APIRouter(prefix="/workforce", tags=["workforce_manager"])
manager = WorkforceManager()

@router.get("/employees")
def list_employees():
    return manager.employees
