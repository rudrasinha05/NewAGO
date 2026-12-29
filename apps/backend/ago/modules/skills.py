"""Skills Library & Governance module for AGO (SKL-001..005).

Provides:
- FULL 127 built-in unique, short, sourced AGO-original skills across ALL 21 domains:
  software_development, design, graphics, product, project_management, qa, data, ai,
  business, opportunity_finding, marketing, sales, finance, legal, hr, operations,
  research, writing, education, communication, politics_public_policy.
- Auto skill matching with scored ranking and receipt naming.
- Skill gap recording.
- Full lifecycle: STARK (CTO) draft -> JARVIS (CEO) approve/deny -> Founder retire/restore.
- Per-skill QA pass/fail tracking and pass rate computation.
- Thread-safe repository semantics, tenant scoping for custom skills, and audit trail.
"""

from __future__ import annotations

import re
import threading
import uuid
from datetime import UTC, datetime
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.domain.primitives import (
    BusinessRuleViolation,
    ConstitutionalViolation,
    TenantIsolationViolation,
)

SKILL_DOMAINS: Tuple[str, ...] = (
    "software_development",
    "design",
    "graphics",
    "product",
    "project_management",
    "qa",
    "data",
    "ai",
    "business",
    "opportunity_finding",
    "marketing",
    "sales",
    "finance",
    "legal",
    "hr",
    "operations",
    "research",
    "writing",
    "education",
    "communication",
    "politics_public_policy",
)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class SkillDefinition(BaseModel):
    skill_id: str
    domain: str
    name: str
    description: str = ""
    source: str = "AGO Original Core Spec v1 (SKL-001)"
    tags: List[str] = Field(default_factory=list)
    status: str = "draft"  # draft, approved, denied, retired
    version: int = 1
    tenant_id: str = "global"
    authored_by: str = "STARK (CTO)"
    reviewed_by: Optional[str] = None
    deny_reason: Optional[str] = None
    qa_passes: int = 0
    qa_fails: int = 0
    built_in: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def qa_pass_rate(self) -> float:
        total = self.qa_passes + self.qa_fails
        return round(self.qa_passes / total, 4) if total > 0 else 1.0


class SkillMatchResult(BaseModel):
    receipt_id: str
    receipt_name: str
    task_query: str
    matched_skills: List[Dict[str, object]] = Field(default_factory=list)
    gap_detected: bool = False
    recorded_gap_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SkillGapRecord(BaseModel):
    gap_id: str = Field(default_factory=lambda: f"gap-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    domain: str
    query: str
    reason: str
    recorded_by: str = "auto_matcher"
    status: str = "open"  # open, drafted, resolved
    linked_skill_id: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SkillAuditEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: f"skl-evt-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    actor: str
    skill_id: str
    action: str
    detail: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


# ---------------------------------------------------------------------------
# 127 Built-in Unique, Short, Sourced AGO-Original Skills Across 21 Domains
# (7 in software_development + 6 in each of the remaining 20 domains = 127)
# ---------------------------------------------------------------------------

_BUILTIN_SKILL_SPECS: Dict[str, List[Tuple[str, str, List[str]]]] = {
    "software_development": [
        ("REST API Design", "Design versioned, idempotent REST endpoints with typed schemas.", ["api", "rest", "backend", "openapi"]),
        ("PostgreSQL Schema Modeling", "Model normalized relational schemas with constraints and indexes.", ["sql", "postgres", "database", "schema"]),
        ("Async Python Architecture", "Build concurrent FastAPI services with clean bounded layers.", ["python", "fastapi", "async", "backend"]),
        ("TypeScript Frontend Architecture", "Structure modular React/Next.js components with strict typing.", ["typescript", "react", "frontend", "nextjs"]),
        ("Secure Auth & Cryptography", "Implement scrypt hashing, HMAC tokens, and fail-closed RBAC.", ["auth", "security", "hmac", "rbac"]),
        ("Git Workflow & Code Review", "Execute atomic commits, clean diffs, and structured PR reviews.", ["git", "review", "pr", "diff"]),
        ("Refactoring & Tech Debt", "Simplify coupled modules while preserving public contracts.", ["refactor", "clean-code", "architecture", "maintainability"]),
    ],
    "design": [
        ("Design System Tokens", "Define consistent spacing, color, typography, and elevation tokens.", ["tokens", "design-system", "ui"]),
        ("Wireframing & User Flows", "Map end-to-end task journeys with clear states and edge cases.", ["wireframe", "ux", "flow"]),
        ("Accessibility Auditing", "Verify WCAG contrast, focus order, labels, and keyboard navigation.", ["a11y", "wcag", "accessibility"]),
        ("Responsive Layout Craft", "Adapt interfaces cleanly across desktop, tablet, and mobile.", ["responsive", "layout", "css"]),
        ("Interaction Microstates", "Specify loading, empty, error, disabled, and confirmation states.", ["states", "interaction", "ux"]),
        ("Information Architecture", "Organize navigation hierarchies so tasks take minimal clicks.", ["ia", "navigation", "structure"]),
    ],
    "graphics": [
        ("SVG Icon Crafting", "Produce crisp vector icons aligned to a consistent pixel grid.", ["svg", "icon", "vector"]),
        ("Data Chart Visuals", "Design clear, honest charts with labeled axes and accessible palettes.", ["chart", "visualization", "dataviz"]),
        ("Brand Mark Composition", "Compose balanced geometric logos and monochrome variants.", ["logo", "brand", "identity"]),
        ("Diagram & Flowchart Layout", "Render legible architecture, sequence, and governance diagrams.", ["diagram", "mermaid", "flowchart"]),
        ("Color Palette Engineering", "Build harmonious light/dark palettes with verified contrast ratios.", ["color", "palette", "contrast"]),
        ("Typography Pairing", "Pair readable display and body typefaces with strict hierarchy.", ["typography", "fonts", "hierarchy"]),
    ],
    "product": [
        ("PRD Authoring", "Write crisp requirements with scope, non-goals, and acceptance criteria.", ["prd", "requirements", "spec"]),
        ("User Story Slicing", "Decompose epics into vertically deliverable, testable slices.", ["story", "slice", "backlog"]),
        ("Feature Prioritization", "Rank initiatives using impact, effort, risk, and strategic fit.", ["prioritization", "rice", "roadmap"]),
        ("North Star Metric Design", "Define measurable product outcome metrics and guardrail KPIs.", ["metrics", "kpi", "outcomes"]),
        ("Discovery Interview Synthesis", "Distill qualitative user interviews into validated problem statements.", ["discovery", "interviews", "uxr"]),
        ("Release Readiness Check", "Verify launch criteria, rollback plan, docs, and stakeholder signoff.", ["launch", "release", "readiness"]),
    ],
    "project_management": [
        ("Work Breakdown Structure", "Break large programs into owned milestones and deliverables.", ["wbs", "milestones", "planning"]),
        ("Dependency Mapping", "Identify critical paths, upstream blockers, and parallel tracks.", ["dependencies", "critical-path", "schedule"]),
        ("Risk Register Management", "Track likelihood, impact, owners, and mitigation triggers.", ["risk", "mitigation", "register"]),
        ("Sprint Capacity Planning", "Balance work assignments against realistic team throughput.", ["sprint", "capacity", "agile"]),
        ("Status & Blocker Reporting", "Deliver concise progress digests highlighting risks and decisions.", ["status", "reporting", "blockers"]),
        ("Postmortem Facilitation", "Run blameless reviews yielding concrete preventive actions.", ["postmortem", "retro", "learning"]),
    ],
    "qa": [
        ("Unit Test Design", "Author deterministic unit tests covering edge cases and invariants.", ["unit-test", "pytest", "testing"]),
        ("Integration Contract Testing", "Verify service boundaries, serialization, and error envelopes.", ["integration", "contract", "api-test"]),
        ("End-to-End Flow Verification", "Validate critical user journeys across UI, API, and storage.", ["e2e", "verification", "smoke"]),
        ("Security Regression Testing", "Probe auth bypass, tenant leakage, and input validation flaws.", ["security-test", "rbac", "tenant"]),
        ("Defect Triage & Repro", "Capture minimal reproduction steps, severity, and root cause.", ["bug", "triage", "repro"]),
        ("Release Gate Signoff", "Enforce zero-skip, zero-fake-pass evidence gates before release.", ["gate", "evidence", "qa-gate"]),
    ],
    "data": [
        ("ETL Pipeline Design", "Build idempotent extract-transform-load jobs with validation checks.", ["etl", "pipeline", "data"]),
        ("SQL Query Optimization", "Eliminate bottlenecks with query plans, indexes, and batching.", ["sql", "performance", "indexing"]),
        ("Data Quality Validation", "Assert schema conformance, completeness, freshness, and bounds.", ["quality", "validation", "freshness"]),
        ("Analytics Event Taxonomy", "Standardize event names, properties, and tenant scoping.", ["analytics", "events", "tracking"]),
        ("Cohort & Funnel Analysis", "Measure activation, retention, and drop-off across cohorts.", ["cohort", "funnel", "retention"]),
        ("Metric Reconciliation", "Cross-check dashboard aggregates against authoritative ledgers.", ["reconciliation", "audit", "metrics"]),
    ],
    "ai": [
        ("Structured Prompt Engineering", "Write unambiguous instructions with explicit output schemas.", ["prompt", "llm", "structured"]),
        ("RAG Retrieval Tuning", "Improve grounding via chunking, hybrid search, and reranking.", ["rag", "retrieval", "embeddings"]),
        ("LLM Evaluation Harness", "Measure accuracy, latency, and hallucination rates on fixed sets.", ["eval", "benchmark", "llm"]),
        ("Model Tier Routing", "Match task complexity to strong or light/local models in budget.", ["routing", "budget", "models"]),
        ("Agent Tool Sandboxing", "Restrict tool calls with schemas, timeouts, and least privilege.", ["agent", "tools", "safety"]),
        ("Guardrail & Policy Filtering", "Block prompt injection, secret leakage, and disallowed outputs.", ["guardrails", "safety", "policy"]),
    ],
    "business": [
        ("Business Model Canvas", "Map value proposition, channels, costs, and revenue streams.", ["bmc", "strategy", "business"]),
        ("Unit Economics Modeling", "Estimate CAC, LTV, gross margin, and payback periods.", ["unit-economics", "ltv", "cac"]),
        ("Pricing Tier Structuring", "Design transparent tiers aligned to customer value metrics.", ["pricing", "tiers", "packaging"]),
        ("Competitive Landscape Matrix", "Compare alternatives on capability, pricing, and moat.", ["competitors", "positioning", "strategy"]),
        ("Executive Decision Memo", "Frame options, trade-offs, recommendation, and decision ask.", ["memo", "executive", "decision"]),
        ("Partnership Evaluation", "Assess strategic alignment, SLA obligations, and exit terms.", ["partnership", "alliance", "strategy"]),
    ],
    "opportunity_finding": [
        ("Market Signal Scanning", "Monitor industry shifts, regulation, and emerging demand cues.", ["signals", "trends", "market"]),
        ("Pain Point Mining", "Extract recurring unmet needs from support logs and user forums.", ["pain-points", "discovery", "needs"]),
        ("Gap Matrix Analysis", "Spot underserved segments where incumbents underdeliver.", ["gap-analysis", "segment", "whitespace"]),
        ("Rapid Hypothesis Sizing", "Quantify rough TAM/SAM/SOM and validation effort quickly.", ["tam", "sizing", "hypothesis"]),
        ("Low-Cost Experiment Design", "Test demand assumptions via concise smoke tests before building.", ["experiment", "mvp", "validation"]),
        ("Opportunity Scoring Rubric", "Score ideas on urgency, willingness to pay, and feasibility.", ["scoring", "rubric", "opportunities"]),
    ],
    "marketing": [
        ("Positioning & Messaging", "Articulate sharp target audience, problem, and differentiation.", ["positioning", "messaging", "copy"]),
        ("Content Calendar Planning", "Sequence educational and launch assets across key channels.", ["content", "calendar", "editorial"]),
        ("SEO Technical Basics", "Optimize metadata, semantic headings, links, and crawlability.", ["seo", "metadata", "search"]),
        ("Landing Page Conversion", "Structure hero, proof, objections, and clear primary CTA.", ["landing", "cro", "conversion"]),
        ("Campaign Attribution Tracking", "Tag links and funnels to measure channel ROI accurately.", ["attribution", "utm", "campaign"]),
        ("Launch Communications Kit", "Prepare announcement note, FAQ, changelog, and social snippets.", ["launch", "announcement", "comms"]),
    ],
    "sales": [
        ("ICP Qualification", "Verify prospect fit against budget, authority, need, and timing.", ["icp", "qualification", "bant"]),
        ("Discovery Call Framing", "Prepare open questions uncovering quantified business pain.", ["discovery", "sales", "call"]),
        ("Value Proposal Drafting", "Tailor proposals connecting deliverables directly to ROI.", ["proposal", "roi", "sales"]),
        ("Objection Handling Guide", "Address pricing, security, and migration concerns truthfully.", ["objections", "enablement", "sales"]),
        ("Pipeline Stage Hygiene", "Keep deal next steps, dates, and exit criteria up to date.", ["pipeline", "crm", "forecast"]),
        ("Renewal & Expansion Review", "Surface realized value and expansion triggers before renewal.", ["renewal", "expansion", "cs"]),
    ],
    "finance": [
        ("Budget Variance Tracking", "Compare planned vs actual spend and flag overruns early.", ["budget", "variance", "fp&a"]),
        ("Virtual Credit Accounting", "Keep internal AI virtual credits strictly separate from cash.", ["credits", "accounting", "ago"]),
        ("Cashflow Forecasting", "Project short-term inflows, commitments, and runway scenarios.", ["cashflow", "runway", "forecast"]),
        ("Cost Center Allocation", "Attribute compute and operating spend across departments.", ["cost-center", "allocation", "finance"]),
        ("Financial Risk Flagging", "Detect anomalies, concentration risk, and unbudgeted spend.", ["risk", "controls", "finance"]),
        ("Board Finance Packet", "Summarize burn, budget adherence, and unit metrics concisely.", ["board", "packet", "finance"]),
    ],
    "legal": [
        ("Contract Clause Review", "Flag indemnity, IP, liability cap, and termination risks.", ["contract", "review", "clauses"]),
        ("Privacy & Data Governance", "Check data minimization, retention, and consent obligations.", ["privacy", "gdpr", "data-gov"]),
        ("License Compliance Audit", "Verify OSS dependency licenses match distribution policy.", ["license", "oss", "compliance"]),
        ("Policy Drafting & Hygiene", "Author clear internal policies with owners and review dates.", ["policy", "governance", "compliance"]),
        ("Terms & SLA Verification", "Ensure uptime commitments and remedies align with capability.", ["sla", "tos", "legal"]),
        ("IP Provenance Tracking", "Record authorship and license origins for delivered artifacts.", ["ip", "provenance", "legal"]),
    ],
    "hr": [
        ("Role Scorecard Definition", "Clarify mission, responsibilities, skills, and success metrics.", ["role", "scorecard", "hiring"]),
        ("Structured Interview Rubric", "Design consistent competency questions and rating anchors.", ["interview", "rubric", "hiring"]),
        ("Onboarding Checklist Design", "Sequence access, context, and first-week milestones smoothly.", ["onboarding", "checklist", "people"]),
        ("Capability Gap Mapping", "Compare team skill coverage against upcoming roadmap needs.", ["skills-matrix", "gaps", "hr"]),
        ("Performance Feedback Craft", "Write specific, actionable, evidence-backed review feedback.", ["feedback", "performance", "people"]),
        ("Workload Wellbeing Check", "Spot sustained overload and recommend sustainable pacing.", ["workload", "wellbeing", "hr"]),
    ],
    "operations": [
        ("SOP Authoring", "Document repeatable step-by-step operating procedures clearly.", ["sop", "runbook", "ops"]),
        ("Incident Response Runbook", "Define triage, containment, escalation, and recovery steps.", ["incident", "runbook", "sre"]),
        ("SLA & Queue Monitoring", "Track response times, backlog age, and escalation thresholds.", ["sla", "queue", "monitoring"]),
        ("Vendor Access Management", "Enforce least-privilege credentials and periodic access reviews.", ["vendor", "access", "security"]),
        ("Process Bottleneck Removal", "Measure cycle time and eliminate redundant handoff steps.", ["process", "lean", "ops"]),
        ("Audit Trail Verification", "Confirm critical actions emit immutable, timestamped records.", ["audit", "compliance", "ops"]),
    ],
    "research": [
        ("Primary Source Verification", "Cross-check claims against authoritative original references.", ["sources", "verification", "research"]),
        ("Literature Synthesis", "Distill multi-source findings into structured evidence tables.", ["synthesis", "literature", "summary"]),
        ("Structured Fact-Checking", "Separate verified facts, assumptions, and open unknowns.", ["fact-check", "evidence", "accuracy"]),
        ("Market Benchmarking", "Compare standards, pricing, and performance across peers.", ["benchmark", "market", "research"]),
        ("Hypothesis Tree Framing", "Decompose ambiguous questions into testable sub-hypotheses.", ["hypothesis", "mece", "analysis"]),
        ("Research Brief Authoring", "Package findings, confidence levels, and citations concisely.", ["brief", "citations", "research"]),
    ],
    "writing": [
        ("Technical Documentation", "Write accurate setup guides, API references, and architecture notes.", ["docs", "technical-writing", "markdown"]),
        ("Executive Summary Craft", "Compress long analyses into crisp decision-ready paragraphs.", ["summary", "executive", "writing"]),
        ("Editorial Clarity Editing", "Tighten prose, eliminate jargon, and improve logical flow.", ["editing", "clarity", "style"]),
        ("UX Microcopy Writing", "Craft clear button labels, helper text, and error messages.", ["microcopy", "ux-writing", "errors"]),
        ("Changelog & Release Notes", "Highlight user-facing changes, fixes, and migration steps.", ["changelog", "release-notes", "writing"]),
        ("Structured Proposal Writing", "Build persuasive, well-evidenced narratives with clear asks.", ["proposal", "narrative", "writing"]),
    ],
    "education": [
        ("Curriculum Sequencing", "Order concepts from fundamentals to applied mastery.", ["curriculum", "learning", "design"]),
        ("Learning Objective Writing", "Define observable, measurable outcomes per training module.", ["objectives", "outcomes", "education"]),
        ("Worked Example Creation", "Illustrate abstract concepts with concrete annotated steps.", ["examples", "tutorial", "teaching"]),
        ("Assessment Rubric Design", "Score learner mastery consistently with transparent criteria.", ["rubric", "assessment", "quiz"]),
        ("Onboarding Playbook Tutoring", "Coach newcomers through codebase and governance workflows.", ["tutoring", "playbook", "training"]),
        ("Concept Simplification", "Explain complex technical topics plainly without losing accuracy.", ["eli5", "explanation", "clarity"]),
    ],
    "communication": [
        ("Stakeholder Alignment Updates", "Keep sponsors informed with concise progress and asks.", ["stakeholder", "alignment", "update"]),
        ("Async Written Etiquette", "Lead with context, decision needed, and deadline clearly.", ["async", "writing", "comms"]),
        ("Conflict De-escalation", "Reframe disagreements around shared facts and constraints.", ["mediation", "conflict", "comms"]),
        ("Meeting Agenda & Notes", "Drive focused meetings ending with owned action items.", ["agenda", "notes", "meetings"]),
        ("Escalation Notice Drafting", "Communicate risks or incidents calmly with impact and ETA.", ["escalation", "incident", "comms"]),
        ("Cross-Team Handoff Brief", "Transfer ownership cleanly with links, state, and gotchas.", ["handoff", "brief", "collaboration"]),
    ],
    "politics_public_policy": [
        ("Policy Brief Drafting", "Summarize issue scope, evidence, options, and tradeoffs.", ["policy", "brief", "public"]),
        ("Regulatory Impact Assessment", "Evaluate compliance cost, equity, and enforcement feasibility.", ["regulation", "impact", "assessment"]),
        ("Stakeholder Ecosystem Mapping", "Identify institutions, coalitions, and incentive structures.", ["stakeholders", "coalition", "policy"]),
        ("Governance Framework Design", "Specify checks, balances, transparency, and appeal paths.", ["governance", "checks-balances", "policy"]),
        ("Public Consultation Synthesis", "Categorize feedback themes fairly with representative citations.", ["consultation", "feedback", "public"]),
        ("AI Safety Policy Alignment", "Map org practices to emerging AI governance standards.", ["ai-policy", "standards", "safety"]),
    ],
}


def build_builtin_skills() -> Dict[str, SkillDefinition]:
    """Instantiate all 127 built-in unique, short, sourced AGO-original skills."""
    skills: Dict[str, SkillDefinition] = {}
    for domain in SKILL_DOMAINS:
        entries = _BUILTIN_SKILL_SPECS[domain]
        for idx, (name, desc, tags) in enumerate(entries, start=1):
            skill_id = f"ago-{domain}-{idx:02d}"
            skills[skill_id] = SkillDefinition(
                skill_id=skill_id,
                domain=domain,
                name=name,
                description=desc,
                source=f"AGO Original Core Catalog v1 ({domain}, SKL-001)",
                tags=list(tags),
                status="approved",
                version=1,
                tenant_id="global",
                authored_by="AGO Core",
                reviewed_by="JARVIS (CEO)",
                built_in=True,
            )
    return skills


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) >= 2}


# ---------------------------------------------------------------------------
# SkillLibrary (preserves exact test_core_modules contract)
# ---------------------------------------------------------------------------

class SkillLibrary:
    """Thread-safe PostgreSQL-backed AGO Skills Library with 127 built-in skills, matching, gaps, and governance."""

    MODULE = "skills"

    def __init__(self, preload_builtins: bool = True) -> None:
        self._lock = threading.RLock()
        if preload_builtins:
            self._seed_builtins()

    def _seed_builtins(self) -> None:
        rows = pg_store.fetch_all(
            """
            SELECT record_id FROM module_records
            WHERE module_name = %s AND record_kind = 'skill'
            """,
            (self.MODULE,),
        )
        existing_ids = {str(r["record_id"]) for r in rows}
        for skill_id, skill in build_builtin_skills().items():
            if skill_id not in existing_ids:
                self._save_skill(skill)

    def _save_skill(self, skill: SkillDefinition) -> None:
        pg_store.upsert_record(
            skill.tenant_id,
            self.MODULE,
            "skill",
            skill.skill_id,
            skill.model_dump(mode="json"),
        )

    def _get_skill(self, skill_id: str) -> Optional[SkillDefinition]:
        row = pg_store.fetch_one(
            """
            SELECT payload FROM module_records
            WHERE module_name = %s AND record_kind = 'skill' AND record_id = %s
            LIMIT 1
            """,
            (self.MODULE, str(skill_id)),
        )
        return SkillDefinition.model_validate(row["payload"]) if row else None

    @property
    def skills(self) -> Dict[str, SkillDefinition]:
        rows = pg_store.list_all_tenant_records(self.MODULE, "skill")
        return {s.skill_id: s for s in (SkillDefinition.model_validate(r) for r in rows)}

    @property
    def gaps(self) -> Dict[str, SkillGapRecord]:
        rows = pg_store.list_all_tenant_records(self.MODULE, "gap")
        return {g.gap_id: g for g in (SkillGapRecord.model_validate(r) for r in rows)}

    @property
    def audit_log(self) -> List[SkillAuditEvent]:
        rows = pg_store.list_all_tenant_records(self.MODULE, "audit")
        return [SkillAuditEvent.model_validate(r) for r in rows]

    @property
    def match_receipts(self) -> List[SkillMatchResult]:
        rows = pg_store.list_all_tenant_records(self.MODULE, "match_receipt")
        return [SkillMatchResult.model_validate(r) for r in rows]

    def _audit(self, tenant_id: str, actor: str, skill_id: str, action: str, detail: str) -> None:
        event = SkillAuditEvent(tenant_id=tenant_id, actor=actor, skill_id=skill_id, action=action, detail=detail)
        pg_store.upsert_record(
            event.tenant_id,
            self.MODULE,
            "audit",
            event.event_id,
            event.model_dump(mode="json"),
        )

    def domain_counts(self) -> Dict[str, int]:
        with self._lock:
            counts: Dict[str, int] = {d: 0 for d in SKILL_DOMAINS}
            for s in self.skills.values():
                if s.built_in:
                    counts[s.domain] = counts.get(s.domain, 0) + 1
            return counts

    def list_skills(
        self,
        *,
        domain: Optional[str] = None,
        status: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> List[SkillDefinition]:
        with self._lock:
            result: List[SkillDefinition] = []
            for s in self.skills.values():
                if domain and s.domain != domain:
                    continue
                if status and s.status != status:
                    continue
                if tenant_id and s.tenant_id not in {"global", tenant_id}:
                    continue
                result.append(s.model_copy(deep=True))
            return result

    # --- Lifecycle: STARK (CTO) draft -> JARVIS (CEO) approve/deny -> Founder retire/restore ---

    def draft_skill(self, skill: SkillDefinition, actor: str = "STARK (CTO)") -> SkillDefinition:
        with self._lock:
            skill.status = "draft"
            skill.authored_by = actor
            skill.deny_reason = None
            skill.updated_at = datetime.now(UTC)
            self._save_skill(skill)
            self._audit(skill.tenant_id, actor, skill.skill_id, "draft", f"Drafted skill '{skill.name}' in '{skill.domain}'.")
            return skill

    def ceo_approve(self, skill_id: str, actor: str = "JARVIS (CEO)") -> Optional[SkillDefinition]:
        with self._lock:
            skill = self._get_skill(skill_id)
            if skill is None:
                return None
            skill.status = "approved"
            skill.reviewed_by = actor
            skill.deny_reason = None
            skill.updated_at = datetime.now(UTC)
            self._save_skill(skill)
            self._audit(skill.tenant_id, actor, skill_id, "ceo_approve", f"Approved skill '{skill.name}'.")
            return skill

    def ceo_deny(self, skill_id: str, reason: str, actor: str = "JARVIS (CEO)") -> Optional[SkillDefinition]:
        with self._lock:
            if not reason or not reason.strip():
                raise BusinessRuleViolation("CEO skill denial requires a reason.", code="missing_deny_reason")
            skill = self._get_skill(skill_id)
            if skill is None:
                return None
            skill.status = "denied"
            skill.reviewed_by = actor
            skill.deny_reason = reason.strip()
            skill.updated_at = datetime.now(UTC)
            self._save_skill(skill)
            self._audit(skill.tenant_id, actor, skill_id, "ceo_deny", f"Denied skill '{skill.name}': {skill.deny_reason}")
            return skill

    def founder_retire(self, skill_id: str, actor: str = "Founder") -> Optional[SkillDefinition]:
        with self._lock:
            skill = self._get_skill(skill_id)
            if skill is None:
                return None
            skill.status = "retired"
            skill.reviewed_by = actor
            skill.updated_at = datetime.now(UTC)
            self._save_skill(skill)
            self._audit(skill.tenant_id, actor, skill_id, "founder_retire", f"Retired skill '{skill.name}'.")
            return skill

    def founder_restore(self, skill_id: str, actor: str = "Founder", actor_role: str = "Founder") -> Optional[SkillDefinition]:
        with self._lock:
            if actor_role != "Founder":
                raise ConstitutionalViolation("Only Founder may restore a retired skill.", code="founder_only_restore")
            skill = self._get_skill(skill_id)
            if skill is None:
                return None
            skill.status = "approved"
            skill.reviewed_by = actor
            skill.updated_at = datetime.now(UTC)
            self._save_skill(skill)
            self._audit(skill.tenant_id, actor, skill_id, "founder_restore", f"Restored skill '{skill.name}'.")
            return skill

    # --- QA Pass/Fail Tracking ---

    def record_qa_result(self, skill_id: str, passed: bool, actor: str = "IndependentQA") -> SkillDefinition:
        with self._lock:
            skill = self._get_skill(skill_id)
            if skill is None:
                raise BusinessRuleViolation(f"Skill '{skill_id}' not found.", code="skill_not_found")
            if passed:
                skill.qa_passes += 1
            else:
                skill.qa_fails += 1
            skill.updated_at = datetime.now(UTC)
            self._save_skill(skill)
            self._audit(
                skill.tenant_id,
                actor,
                skill_id,
                "qa_result",
                f"QA {'PASS' if passed else 'FAIL'} (rate={skill.qa_pass_rate:.2%}).",
            )
            return skill.model_copy(deep=True)

    # --- Auto Skill Matching + Receipt Naming + Gap Recording ---

    def record_gap(
        self,
        *,
        tenant_id: str,
        domain: str,
        query: str,
        reason: str,
        recorded_by: str = "auto_matcher",
    ) -> SkillGapRecord:
        if not tenant_id or not tenant_id.strip():
            raise TenantIsolationViolation("tenant_id is required.", code="missing_resource_tenant")
        with self._lock:
            gap = SkillGapRecord(
                tenant_id=tenant_id.strip(),
                domain=domain,
                query=query.strip(),
                reason=reason.strip(),
                recorded_by=recorded_by,
            )
            pg_store.upsert_record(
                gap.tenant_id,
                self.MODULE,
                "gap",
                gap.gap_id,
                gap.model_dump(mode="json"),
            )
            self._audit(gap.tenant_id, recorded_by, gap.gap_id, "gap_recorded", f"Gap in '{domain}': {reason.strip()}")
            return gap.model_copy(deep=True)

    def match_skills(
        self,
        *,
        tenant_id: str,
        query: str,
        domain: Optional[str] = None,
        top_k: int = 3,
        min_score: float = 0.15,
        auto_record_gap: bool = True,
    ) -> SkillMatchResult:
        if not tenant_id or not tenant_id.strip():
            raise TenantIsolationViolation("tenant_id is required.", code="missing_resource_tenant")
        q_tokens = _tokenize(query)
        with self._lock:
            scored: List[Tuple[float, SkillDefinition]] = []
            for s in self.skills.values():
                if s.status != "approved":
                    continue
                if s.tenant_id not in {"global", tenant_id}:
                    continue
                if domain and s.domain != domain:
                    continue
                doc_tokens = _tokenize(f"{s.name} {s.description} {s.domain.replace('_', ' ')} {' '.join(s.tags)}")
                if not q_tokens or not doc_tokens:
                    continue
                overlap = len(q_tokens & doc_tokens)
                score = overlap / max(1, len(q_tokens))
                if score >= min_score:
                    # Slight boost for strong QA pass rate
                    weighted = round(score * (0.85 + 0.15 * s.qa_pass_rate), 4)
                    scored.append((weighted, s))

            scored.sort(key=lambda item: item[0], reverse=True)
            top = scored[: max(1, top_k)]
            receipt_id = f"rcpt-{uuid.uuid4().hex[:10]}"
            matched_payload = [
                {
                    "skill_id": s.skill_id,
                    "name": s.name,
                    "domain": s.domain,
                    "score": sc,
                    "qa_pass_rate": s.qa_pass_rate,
                }
                for sc, s in top
            ]
            gap_detected = len(top) == 0
            recorded_gap_id: Optional[str] = None
            if gap_detected and auto_record_gap:
                gap = self.record_gap(
                    tenant_id=tenant_id,
                    domain=domain or "general",
                    query=query,
                    reason="No approved skill met minimum match score threshold.",
                )
                recorded_gap_id = gap.gap_id

            names_slug = "-".join(re.sub(r"[^a-z0-9]+", "", s.name.lower())[:12] for _, s in top) or "no-match-gap"
            receipt = SkillMatchResult(
                receipt_id=receipt_id,
                receipt_name=f"skill-receipt__{receipt_id}__{names_slug}",
                task_query=query,
                matched_skills=matched_payload,
                gap_detected=gap_detected,
                recorded_gap_id=recorded_gap_id,
            )
            pg_store.upsert_record(
                tenant_id.strip(),
                self.MODULE,
                "match_receipt",
                receipt.receipt_id,
                receipt.model_dump(mode="json"),
            )
            return receipt
