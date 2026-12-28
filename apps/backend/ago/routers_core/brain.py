"""Brain Router."""

from fastapi import APIRouter
from ago.modules.brain import ConstitutionRule, check_precedence

router = APIRouter(prefix="/brain", tags=["brain"])

@router.post("/precedence")
def test_precedence(rule: ConstitutionRule):
    valid = check_precedence(rule, "dna_guideline")
    return {"constitution_precedence": valid}
