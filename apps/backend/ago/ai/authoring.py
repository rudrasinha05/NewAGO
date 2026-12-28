"""JSON-schema code authoring, bounded self-correction, source-only repair, and 7-role chain (AI-003..007)."""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from .connectors import ProviderRegistry
from .models import (
    AIFailureClassification,
    AuthoringAttemptRecord,
    CandidateFile,
    CodeAuthoringOutcome,
    CodeCandidateBundle,
    GovernedRole,
    HandoffReceipt,
    ModelInferenceReceipt,
    ModelInferenceRequest,
    ProviderKind,
    StaticValidationReport,
    TaskPurpose,
    sha256_text,
)
from .validator import (
    CODE_CANDIDATE_JSON_SCHEMA,
    DEFAULT_ALLOWED_PREFIXES,
    parse_code_candidate_json,
    validate_code_candidate,
)


class CodeAuthoringService:
    """Schema-constrained AI code authoring with fence unwrapping, static validation, and 1-step self-correction."""

    def __init__(self, registry: ProviderRegistry) -> None:
        self._registry = registry

    def author_and_validate_with_self_correction(
        self,
        *,
        tenant_id: str,
        project_id: str,
        task_id: str,
        employee_id: str,
        goal_specification: str,
        module_id: Optional[str] = None,
        skill_ids: Sequence[str] = ("dev.python.clean_module", "qa.unittest.authoring"),
        skill_guidance: Sequence[str] = (
            "Emit complete, self-contained Python source files under src/, unit tests under tests/, and docs under docs/.",
            "Every test file must include real test_* functions asserting expected behavior.",
        ),
        allowed_prefixes: Sequence[str] = DEFAULT_ALLOWED_PREFIXES,
        forbid_touching_paths: Sequence[str] = (),
        required_api_symbols: Optional[Dict[str, Sequence[str]]] = None,
        preferred_provider: Optional[ProviderKind] = None,
        preferred_model: Optional[str] = None,
        max_self_corrections: int = 1,
    ) -> CodeAuthoringOutcome:
        """Author a validated source+test+doc candidate with bounded self-correction (AI-005, AI-006, AI-007).

        Attempts at most `min(max_self_corrections, 1)` self-corrections. If still invalid,
        returns `succeeded=False` and `failure_classification=ENGINEERING_CANDIDATE_INVALID`.
        """
        bounded_corrections = max(0, min(max_self_corrections, 1))
        attempts: List[AuthoringAttemptRecord] = []

        module_clause = f" Target module: {module_id}." if module_id else ""
        protected_clause = (
            f"\nProtected already-integrated paths (NEVER touch or overwrite): {list(forbid_touching_paths)}"
            if forbid_touching_paths
            else ""
        )
        base_prompt = (
            f"Project: {project_id}.{module_clause}\n"
            f"Engineering Goal:\n{goal_specification}\n"
            f"Allowed file prefixes: {list(allowed_prefixes)}.{protected_clause}\n"
            "Return JSON matching the CodeCandidateBundle schema with source, test, and doc files."
        )

        current_prompt = base_prompt
        for attempt_idx in range(bounded_corrections + 1):
            is_retry = attempt_idx > 0
            req = ModelInferenceRequest(
                tenant_id=tenant_id,
                project_id=project_id,
                task_id=task_id,
                employee_id=employee_id,
                role=GovernedRole.ENGINEER.value,
                purpose=TaskPurpose.CODE_REPAIR if is_retry else TaskPurpose.CODE_AUTHORING,
                system_prompt=(
                    "You are an authorized AGO AI Software Engineer. "
                    "Produce clean, working source code, real executable unit tests, and concise documentation."
                ),
                user_prompt=current_prompt,
                skill_ids=list(skill_ids),
                skill_guidance=list(skill_guidance),
                preferred_provider=preferred_provider,
                preferred_model=preferred_model,
                json_schema=CODE_CANDIDATE_JSON_SCHEMA,
                temperature=0.0 if is_retry else 0.1,
            )
            response = self._registry.execute(req)
            bundle, fence_unwrapped, parse_error = parse_code_candidate_json(response.content)

            if bundle is None:
                attempts.append(
                    AuthoringAttemptRecord(
                        attempt_index=attempt_idx,
                        is_self_correction=is_retry,
                        raw_output_sha256=sha256_text(response.content),
                        fence_unwrapped=fence_unwrapped,
                        parsed_json_ok=False,
                        parse_error=parse_error,
                        validation_report=None,
                        inference_receipt=response.receipt,
                    )
                )
                feedback_errors = [parse_error or "Response was not valid JSON."]
            else:
                report = validate_code_candidate(
                    bundle,
                    allowed_prefixes=allowed_prefixes,
                    forbid_touching_paths=forbid_touching_paths,
                    required_api_symbols=required_api_symbols,
                )
                attempts.append(
                    AuthoringAttemptRecord(
                        attempt_index=attempt_idx,
                        is_self_correction=is_retry,
                        raw_output_sha256=sha256_text(response.content),
                        fence_unwrapped=fence_unwrapped,
                        parsed_json_ok=True,
                        validation_report=report,
                        inference_receipt=response.receipt,
                    )
                )
                if report.valid:
                    self._registry.record_proved_outcome(
                        response.receipt.provider, TaskPurpose.CODE_AUTHORING, passed=True
                    )
                    return CodeAuthoringOutcome(
                        succeeded=True,
                        failure_classification=AIFailureClassification.NONE,
                        candidate=bundle,
                        validation_report=report,
                        attempts=attempts,
                        self_corrections_used=attempt_idx,
                    )
                feedback_errors = [
                    f"[{issue.code}] {issue.path or 'bundle'}: {issue.message}" for issue in report.issues
                ]

            if attempt_idx < bounded_corrections:
                current_prompt = (
                    f"{base_prompt}\n\n"
                    "SELF-CORRECTION REQUIRED (final bounded retry):\n"
                    "Your previous candidate failed AGO static validation with these exact errors:\n"
                    + "\n".join(f"- {err}" for err in feedback_errors)
                    + "\nFix every error above and return the corrected JSON bundle."
                )

        last_report: Optional[StaticValidationReport] = attempts[-1].validation_report if attempts else None
        return CodeAuthoringOutcome(
            succeeded=False,
            failure_classification=AIFailureClassification.ENGINEERING_CANDIDATE_INVALID,
            candidate=None,
            validation_report=last_report,
            attempts=attempts,
            self_corrections_used=bounded_corrections,
        )

    def author_source_only_repair(
        self,
        *,
        tenant_id: str,
        project_id: str,
        task_id: str,
        employee_id: str,
        failed_candidate: CodeCandidateBundle,
        redacted_failure_output: str,
        failure_category: str,
        allowed_prefixes: Sequence[str] = DEFAULT_ALLOWED_PREFIXES,
        forbid_touching_paths: Sequence[str] = (),
        preferred_provider: Optional[ProviderKind] = None,
    ) -> CodeAuthoringOutcome:
        """Author a source-only bug fix while keeping all original test files strictly immutable (QA-005, ACC-97)."""
        locked_tests: Dict[str, CandidateFile] = {}
        locked_digests: Dict[str, str] = {}
        source_context: List[str] = []

        for f in failed_candidate.files:
            if f.kind == "test" or f.path.startswith("tests/"):
                locked_tests[f.path] = f
                locked_digests[f.path] = sha256_text(f.content)
            else:
                source_context.append(f"--- {f.path} ({f.kind}) ---\n{f.content}")

        prompt = (
            f"Project: {project_id} — SOURCE-ONLY BUG REPAIR (QA-005 / ACC-97).\n"
            f"Isolated sandbox test failure ({failure_category}):\n{redacted_failure_output}\n\n"
            "IMMUTABLE RULE: You MUST NOT modify, delete, or add any test files under tests/. "
            "Include the exact original test files verbatim and repair ONLY source/doc files.\n\n"
            "Current source/doc files:\n"
            + "\n\n".join(source_context)
            + "\n\nLocked test files (keep byte-for-byte identical):\n"
            + "\n\n".join(f"--- {t.path} (test) ---\n{t.content}" for t in locked_tests.values())
        )

        req = ModelInferenceRequest(
            tenant_id=tenant_id,
            project_id=project_id,
            task_id=task_id,
            employee_id=employee_id,
            role=GovernedRole.ENGINEER.value,
            purpose=TaskPurpose.CODE_REPAIR,
            system_prompt=(
                "You are an AGO AI Engineer performing governed source-only test repair. "
                "Never alter test files; repair only implementation source code so the locked tests pass."
            ),
            user_prompt=prompt,
            skill_ids=["dev.debugging.source_only_repair"],
            skill_guidance=["Diagnose root cause from traceback; fix source module logic without touching tests."],
            preferred_provider=preferred_provider,
            json_schema=CODE_CANDIDATE_JSON_SCHEMA,
            temperature=0.0,
        )

        response = self._registry.execute(req)
        bundle, fence_unwrapped, parse_error = parse_code_candidate_json(response.content)
        if bundle is None:
            attempt = AuthoringAttemptRecord(
                attempt_index=0,
                is_self_correction=False,
                raw_output_sha256=sha256_text(response.content),
                fence_unwrapped=fence_unwrapped,
                parsed_json_ok=False,
                parse_error=parse_error,
                inference_receipt=response.receipt,
            )
            return CodeAuthoringOutcome(
                succeeded=False,
                failure_classification=AIFailureClassification.ENGINEERING_CANDIDATE_INVALID,
                attempts=[attempt],
            )

        report = validate_code_candidate(
            bundle,
            allowed_prefixes=allowed_prefixes,
            forbid_touching_paths=forbid_touching_paths,
            locked_test_digests=locked_digests,
        )
        attempt = AuthoringAttemptRecord(
            attempt_index=0,
            is_self_correction=False,
            raw_output_sha256=sha256_text(response.content),
            fence_unwrapped=fence_unwrapped,
            parsed_json_ok=True,
            validation_report=report,
            inference_receipt=response.receipt,
        )
        return CodeAuthoringOutcome(
            succeeded=report.valid,
            failure_classification=(
                AIFailureClassification.NONE
                if report.valid
                else AIFailureClassification.ENGINEERING_CANDIDATE_INVALID
            ),
            candidate=bundle if report.valid else None,
            validation_report=report,
            attempts=[attempt],
        )


DEFAULT_SEVEN_ROLE_ROSTER: Tuple[Tuple[GovernedRole, str, str], ...] = (
    (GovernedRole.CEO, "emp-ceo-jarvis", "gov.executive.charter_alignment"),
    (GovernedRole.CTO, "emp-cto-stark", "arch.system.technical_feasibility"),
    (GovernedRole.CFO, "emp-cfo-ledger", "fin.budget.virtual_credit_guard"),
    (GovernedRole.CISO, "emp-ciso-shield", "sec.appsec.zero_trust_review"),
    (GovernedRole.CQO, "emp-cqo-veritas", "qa.governance.testability_gate"),
    (GovernedRole.PM, "emp-pm-atlas", "pm.delivery.milestone_decomposition"),
    (GovernedRole.ENGINEER, "emp-eng-forge", "dev.python.clean_module"),
)


class GovernedRoleChainRunner:
    """Execute bounded sequential inference across 7 distinct governed identities (AI-003, ACC-139)."""

    def __init__(self, registry: ProviderRegistry) -> None:
        self._registry = registry

    def run_seven_role_chain(
        self,
        *,
        tenant_id: str,
        project_id: str,
        brief: str,
        roster: Sequence[Tuple[GovernedRole, str, str]] = DEFAULT_SEVEN_ROLE_ROSTER,
    ) -> Dict[str, object]:
        """Run all 7 distinct Board/PM/Engineer identities sequentially with linked handoff receipts."""
        if len(roster) < 7:
            raise ValueError("AI-003 requires at least 7 distinct role identities.")

        seen_employees = set()
        for role, emp_id, _ in roster:
            if emp_id in seen_employees:
                raise ValueError(f"AI-003 violation: Duplicate employee identity '{emp_id}' for role {role.value}.")
            seen_employees.add(emp_id)

        outputs: List[Dict[str, str]] = []
        receipts: List[ModelInferenceReceipt] = []
        handoffs: List[HandoffReceipt] = []
        prior_context = f"Founder Brief:\n{brief.strip()}"

        for idx, (role, emp_id, skill_id) in enumerate(roster):
            purpose = (
                TaskPurpose.PM_SCOPE
                if role == GovernedRole.PM
                else TaskPurpose.ARCHITECTURE_PLAN
                if role in (GovernedRole.CTO, GovernedRole.ENGINEER)
                else TaskPurpose.BOARD_DEBATE
            )
            req = ModelInferenceRequest(
                tenant_id=tenant_id,
                project_id=project_id,
                task_id=f"{project_id}-chain-{idx + 1}-{role.value.lower()}",
                employee_id=emp_id,
                role=role.value,
                purpose=purpose,
                system_prompt=(
                    f"You are {emp_id} holding governed seat/role {role.value} inside AGO. "
                    "Provide concise, evidence-based assessment within your exact scope."
                ),
                user_prompt=f"{prior_context}\n\nProvide your {role.value} assessment and handoff decision.",
                skill_ids=[skill_id],
                skill_guidance=[f"Apply governed {role.value} checklist skill '{skill_id}'."],
                max_output_tokens=512,
            )
            res = self._registry.execute(req)
            receipts.append(res.receipt)
            outputs.append(
                {
                    "role": role.value,
                    "employee_id": emp_id,
                    "skill_id": skill_id,
                    "output": res.content,
                    "receipt_id": res.receipt.receipt_id,
                }
            )
            prior_context = f"{prior_context}\n\n[{role.value} ({emp_id})]: {res.content.strip()}"

            if idx + 1 < len(roster):
                next_role, next_emp_id, _ = roster[idx + 1]
                handoffs.append(
                    HandoffReceipt(
                        tenant_id=tenant_id,
                        project_id=project_id,
                        from_employee_id=emp_id,
                        from_role=role.value,
                        to_employee_id=next_emp_id,
                        to_role=next_role.value,
                        inference_receipt_id=res.receipt.receipt_id,
                        artifact_sha256=res.receipt.output_sha256,
                        skill_ids_used=[skill_id],
                        summary=res.content.strip()[:240],
                    )
                )

        return {
            "project_id": project_id,
            "roles_executed": len(outputs),
            "distinct_identities": len(seen_employees),
            "steps": outputs,
            "receipts": receipts,
            "handoffs": handoffs,
        }
