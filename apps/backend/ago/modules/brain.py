"""Brain module for AGO (Meta Brain, DNA, Constitution > DNA precedence)."""

from pydantic import BaseModel

class ConstitutionRule(BaseModel):
    rule_id: str
    description: str
    immutable: bool = True

class MetaBrainState(BaseModel):
    dna_version: str
    constitution_version: str
    active: bool = True

def check_precedence(rule: ConstitutionRule, dna_guideline: str) -> bool:
    """Constitution > DNA precedence check."""
    return rule.immutable and bool(rule.description)
