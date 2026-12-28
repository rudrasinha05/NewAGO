"""Skills Router."""

from fastapi import APIRouter
from ago.modules.skills import SkillDefinition, SkillLibrary

router = APIRouter(prefix="/skills", tags=["skills"])
library = SkillLibrary()

@router.post("/draft")
def draft_skill(skill: SkillDefinition):
    return library.draft_skill(skill)

@router.post("/{skill_id}/approve")
def approve_skill(skill_id: str):
    return library.ceo_approve(skill_id)
