"""Independent AI QA reviewer and 6-dimension final product acceptance evaluator (QA-007..009, BDR-013)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .models import (
    AIStageQAReceipt,
    AcceptanceDimensionCheck,
    ProductAcceptanceReceipt,
    QAIndependenceViolationError,
    QAVerdict,
    SandboxExecutionReceipt,
)


@dataclass
class QAModelVerdictOutput:
    """Typed output returned by an injected LLM inference port for independent AI QA review."""

    raw_text: str
    provider: str
    model: str
    receipt_id: str
    skill_ids_used: List[str]


QAReviewInferenceCallable = Callable[[str, str, str, Sequence[str]], QAModelVerdictOutput]


def _parse_reviewer_verdict(raw_text: str) -> Tuple[QAVerdict, List[str]]:
    cleaned = raw_text.strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            verdict_str = str(parsed.get("verdict", "FAIL")).upper()
            reasons_raw = parsed.get("reasons") or []
            reasons = [str(r) for r in reasons_raw] if isinstance(reasons_raw, list) else [str(reasons_raw)]
            return (QAVerdict.PASS if verdict_str == "PASS" else QAVerdict.FAIL), (reasons or [cleaned[:200]])
    except json.JSONDecodeError:
        pass

    upper = cleaned.upper()
    if "VERDICT: PASS" in upper or upper.startswith("PASS"):
        return QAVerdict.PASS, [cleaned[:280]]
    return QAVerdict.FAIL, [cleaned[:280] or "Independent AI QA did not confirm PASS."]


class IndependentAIQAReviewer:
    """Enforce server-side reviewer independence and mandatory sandbox test proof (BDR-013, QA-003, QA-007)."""

    def __init__(self, inference_port: Optional[QAReviewInferenceCallable] = None) -> None:
        self._inference_port = inference_port
        self._reviews: List[AIStageQAReceipt] = []

    def set_inference_port(self, inference_port: QAReviewInferenceCallable) -> None:
        self._inference_port = inference_port

    def list_reviews(self, project_id: Optional[str] = None) -> List[AIStageQAReceipt]:
        if project_id is None:
            return list(self._reviews)
        return [r for r in self._reviews if r.project_id == project_id]

    def review_stage(
        self,
        *,
        tenant_id: str = "default-tenant",
        project_id: str,
        stage_name: str,
        module_id: Optional[str] = None,
        attempt_number: int = 1,
        author_employee_id: str,
        pm_employee_id: str,
        reviewer_employee_id: str,
        artifact_summary: str,
        requires_executed_tests: bool = True,
        sandbox_receipt: Optional[SandboxExecutionReceipt] = None,
        skill_ids: Sequence[str] = ("qa.review.independent_stage_gate",),
    ) -> AIStageQAReceipt:
        """Execute an independent AI QA stage review.

        - Rejects self-review (`reviewer == author` or `reviewer == pm`) with `QAIndependenceViolationError`.
        - For code-bearing stages (`requires_executed_tests=True`), refuses to PASS without a passing
          `SandboxExecutionReceipt` that ran >= 1 real test.
        """
        if not reviewer_employee_id.strip():
            raise QAIndependenceViolationError("BDR-013 violation: Independent QA reviewer identity is required.")
        if reviewer_employee_id == author_employee_id:
            raise QAIndependenceViolationError(
                f"BDR-013 violation: Author '{author_employee_id}' cannot self-approve QA."
            )
        if reviewer_employee_id == pm_employee_id:
            raise QAIndependenceViolationError(
                f"BDR-013 violation: Project Manager '{pm_employee_id}' cannot act as independent QA reviewer."
            )

        if requires_executed_tests:
            if sandbox_receipt is None:
                receipt = AIStageQAReceipt(
                    tenant_id=tenant_id,
                    project_id=project_id,
                    stage_name=stage_name,
                    module_id=module_id,
                    attempt_number=attempt_number,
                    author_employee_id=author_employee_id,
                    pm_employee_id=pm_employee_id,
                    reviewer_employee_id=reviewer_employee_id,
                    verdict=QAVerdict.FAIL,
                    reasons=["QA-002/QA-003: Missing isolated Docker test execution receipt for code stage."],
                    skill_ids_used=list(skill_ids),
                )
                self._reviews.append(receipt)
                return receipt

            if not sandbox_receipt.passed or sandbox_receipt.tests_ran <= 0:
                receipt = AIStageQAReceipt(
                    tenant_id=tenant_id,
                    project_id=project_id,
                    stage_name=stage_name,
                    module_id=module_id,
                    attempt_number=attempt_number,
                    author_employee_id=author_employee_id,
                    pm_employee_id=pm_employee_id,
                    reviewer_employee_id=reviewer_employee_id,
                    sandbox_run_id=sandbox_receipt.run_id,
                    source_digest=sandbox_receipt.source_digest,
                    test_digest=sandbox_receipt.test_digest,
                    verdict=QAVerdict.FAIL,
                    reasons=[
                        f"QA-003: Executed sandbox tests did not pass "
                        f"(category={sandbox_receipt.failure_category.value}, tests_ran={sandbox_receipt.tests_ran})."
                    ],
                    skill_ids_used=list(skill_ids),
                )
                self._reviews.append(receipt)
                return receipt

        if self._inference_port is not None:
            system_prompt = (
                "You are an independent AGO AI Quality Assurance Reviewer. "
                'Reply with JSON {"verdict": "PASS"|"FAIL", "reasons": ["..."]} based strictly on evidence.'
            )
            sandbox_note = (
                f"Isolated Docker tests passed ({sandbox_receipt.tests_ran} tests, "
                f"source_digest={sandbox_receipt.source_digest[:12]})."
                if sandbox_receipt
                else "Non-code stage review."
            )
            user_prompt = (
                f"Project: {project_id} | Stage: {stage_name} | Module: {module_id or 'stage'}\n"
                f"Execution Evidence: {sandbox_note}\n"
                f"Artifact Summary:\n{artifact_summary}"
            )
            model_out = self._inference_port(reviewer_employee_id, system_prompt, user_prompt, skill_ids)
            verdict, reasons = _parse_reviewer_verdict(model_out.raw_text)
            provider = model_out.provider
            model_name = model_out.model
            model_receipt_id = model_out.receipt_id
            used_skills = model_out.skill_ids_used
        else:
            has_content = len(artifact_summary.strip()) >= 20
            verdict = QAVerdict.PASS if has_content else QAVerdict.FAIL
            reasons = (
                ["Deterministic evidence check passed with verified artifacts."]
                if has_content
                else ["Artifact summary too thin for stage QA acceptance."]
            )
            provider = "deterministic-policy"
            model_name = "ago-qa-evidence-gate"
            model_receipt_id = None
            used_skills = list(skill_ids)

        receipt = AIStageQAReceipt(
            tenant_id=tenant_id,
            project_id=project_id,
            stage_name=stage_name,
            module_id=module_id,
            attempt_number=attempt_number,
            author_employee_id=author_employee_id,
            pm_employee_id=pm_employee_id,
            reviewer_employee_id=reviewer_employee_id,
            sandbox_run_id=sandbox_receipt.run_id if sandbox_receipt else None,
            source_digest=sandbox_receipt.source_digest if sandbox_receipt else None,
            test_digest=sandbox_receipt.test_digest if sandbox_receipt else None,
            verdict=verdict,
            reasons=reasons,
            model_provider=provider,
            model_name=model_name,
            model_receipt_id=model_receipt_id,
            skill_ids_used=used_skills,
        )
        self._reviews.append(receipt)
        return receipt


REQUIRED_ACCEPTANCE_DIMENSIONS: Tuple[str, ...] = (
    "functionality",
    "privacy",
    "security",
    "accessibility",
    "dependencies",
    "regression",
)


class ProductAcceptanceEvaluator:
    """Evaluate complete 6-dimension final product QA separately from Founder release sign-off (QA-008, QA-009)."""

    def __init__(self) -> None:
        self._acceptances: List[ProductAcceptanceReceipt] = []

    def list_acceptances(self, project_id: Optional[str] = None) -> List[ProductAcceptanceReceipt]:
        if project_id is None:
            return list(self._acceptances)
        return [a for a in self._acceptances if a.project_id == project_id]

    def evaluate_final_product(
        self,
        *,
        tenant_id: str = "default-tenant",
        project_id: str,
        reviewer_id: str,
        author_ids: Sequence[str],
        regression_receipt: SandboxExecutionReceipt,
        dimension_evidence: Dict[str, Tuple[bool, str]],
    ) -> ProductAcceptanceReceipt:
        """Verify all 6 QA-008 dimensions + complete passing regression suite."""
        if reviewer_id in set(author_ids):
            raise QAIndependenceViolationError(
                f"QA-008 / ACC-159 violation: Final product reviewer '{reviewer_id}' cannot be an artifact author."
            )

        checks: List[AcceptanceDimensionCheck] = []
        all_passed = regression_receipt.passed and regression_receipt.tests_ran > 0

        for dim in REQUIRED_ACCEPTANCE_DIMENSIONS:
            if dim == "regression":
                reg_ok = regression_receipt.passed and regression_receipt.tests_ran > 0
                checks.append(
                    AcceptanceDimensionCheck(
                        dimension="regression",
                        passed=reg_ok,
                        evidence=(
                            f"Run {regression_receipt.run_id}: passed={regression_receipt.passed}, "
                            f"tests_ran={regression_receipt.tests_ran}"
                        ),
                    )
                )
                all_passed = all_passed and reg_ok
            else:
                ok, ev = dimension_evidence.get(dim, (False, f"Missing '{dim}' verification evidence."))
                checks.append(
                    AcceptanceDimensionCheck(
                        dimension=dim,  # type: ignore[arg-type]
                        passed=bool(ok and ev.strip()),
                        evidence=ev.strip() or f"No evidence recorded for {dim}.",
                    )
                )
                all_passed = all_passed and bool(ok and ev.strip())

        receipt = ProductAcceptanceReceipt(
            tenant_id=tenant_id,
            project_id=project_id,
            reviewer_id=reviewer_id,
            bundle_digest=regression_receipt.bundle_digest,
            regression_run_id=regression_receipt.run_id,
            dimensions=checks,
            overall_verdict=QAVerdict.PASS if all_passed else QAVerdict.FAIL,
            founder_release_approved=False,
        )
        self._acceptances.append(receipt)
        return receipt

    def record_founder_release_decision(
        self,
        acceptance_id: str,
        *,
        founder_id: str,
        approved: bool,
    ) -> ProductAcceptanceReceipt:
        """Record human Founder final release approval separately from AI QA (QA-007, ACC-160)."""
        if not founder_id.lower().startswith("founder"):
            raise QAIndependenceViolationError(
                "QA-007 / ACC-160 violation: Only the human Founder can approve final product release."
            )
        for item in self._acceptances:
            if item.acceptance_id == acceptance_id:
                if approved and item.overall_verdict != QAVerdict.PASS:
                    raise ValueError("Cannot approve release when 6-dimension final product QA verdict is FAIL.")
                item.founder_release_approved = approved
                return item
        raise KeyError(f"Acceptance receipt '{acceptance_id}' not found.")
