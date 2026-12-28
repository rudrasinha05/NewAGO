"""Skills module for AGO (SKL-001..005)."""

from typing import List, Optional
from pydantic import BaseModel

class SkillDefinition(BaseModel):
    skill_id: str
    domain: str
    name: str
    status: str = "draft"  # draft, approved, retired
    version: int = 1

class SkillLibrary:
    def __init__(self):
        self.skills: Dict[str, SkillDefinition] = {}

    def draft_skill(self, skill: SkillDefinition) -> SkillDefinition:
        skill.status = "draft"
        self.skills[skill.skill_id] = skill
        return skill

    def ceo_approve(self, skill_id: str) -> Optional[SkillDefinition]:
        if skill_id in self.skills:
            self.skills[skill_id].status = "approved"
            return self.skills[skill_id]
        return None

    def founder_retire(self, skill_id: str) -> Optional[SkillDefinition]:
        if skill_id in self.skills:
            self.skills[skill_id].status = "retired"
            return self.skills[skill_id]
        return None
