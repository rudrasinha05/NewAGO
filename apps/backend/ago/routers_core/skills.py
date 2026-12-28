"""Skills Router (SKL-001..005)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ago.modules.skills import SKILL_DOMAINS, SkillDefinition, SkillLibrary

router = APIRouter(prefix="/skills", tags=["skills"])
library = SkillLibrary()


class MatchRequest(BaseModel):
    tenant_id: str = "default"
    query: str
    domain: Optional[str] = None
    top_k: int = 3
    min_score: float = 0.15
    auto_record_gap: bool = True


class GapRequest(BaseModel):
    tenant_id: str = "default"
    domain: str
    query: str
    reason: str
    recorded_by: str = "Manager"


class DenySkillRequest(BaseModel):
    reason: str
    actor: str = "JARVIS (CEO)"


class QAResultRequest(BaseModel):
    passed: bool
    actor: str = "IndependentQA"


@router.get("/summary")
def skills_summary():
    counts = library.domain_counts()
    return {
        "total_skills": len(library.skills),
        "builtin_skill_count": sum(counts.values()),
        "domain_count": len(SKILL_DOMAINS),
        "domains": counts,
    }


@router.get("")
def list_skills(
    domain: Optional[str] = None,
    status: Optional[str] = None,
    tenant_id: Optional[str] = None,
):
    return {"skills": library.list_skills(domain=domain, status=status, tenant_id=tenant_id)}


@router.post("/draft")
def draft_skill(skill: SkillDefinition):
    return library.draft_skill(skill)


@router.post("/{skill_id}/approve")
def approve_skill(skill_id: str):
    approved = library.ceo_approve(skill_id)
    if approved is None:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found.")
    return approved


@router.post("/{skill_id}/deny")
def deny_skill(skill_id: str, req: DenySkillRequest):
    denied = library.ceo_deny(skill_id, reason=req.reason, actor=req.actor)
    if denied is None:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found.")
    return denied


@router.post("/{skill_id}/retire")
def retire_skill(skill_id: str):
    retired = library.founder_retire(skill_id)
    if retired is None:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found.")
    return retired


@router.post("/{skill_id}/restore")
def restore_skill(skill_id: str, actor_role: str = "Founder"):
    restored = library.founder_restore(skill_id, actor_role=actor_role)
    if restored is None:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found.")
    return restored


@router.post("/{skill_id}/qa")
def record_skill_qa(skill_id: str, req: QAResultRequest):
    return library.record_qa_result(skill_id, passed=req.passed, actor=req.actor)


@router.post("/match")
def match_skills(req: MatchRequest):
    return library.match_skills(**req.model_dump())


@router.post("/gaps")
def record_gap(req: GapRequest):
    return library.record_gap(**req.model_dump())


@router.get("/gaps")
def list_gaps(tenant_id: Optional[str] = None):
    gaps = [
        g for g in library.gaps.values()
        if tenant_id is None or g.tenant_id == tenant_id
    ]
    return {"gaps": gaps}


@router.get("/audit")
def list_skill_audit():
    return {"audit": library.audit_log}
