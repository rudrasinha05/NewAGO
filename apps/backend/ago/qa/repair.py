"""Automatic bug diagnosis and governed source-only repair without rewriting tests (QA-005, QA-006, ACC-97)."""

from __future__ import annotations

import hashlib
import re
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .models import (
    BugDiagnosis,
    RepairAttemptReceipt,
    SandboxExecutionReceipt,
    SandboxFailureCategory,
    StagedFileSpec,
    TestRewriteForbiddenError,
    sha256_str,
)
from .sandbox import DockerSandboxRunner

_TRACEBACK_FILE_RE = re.compile(r'File\s+"(?:/workspace/)?([^"]+)",\s+line\s+(\d+)')


def _extract_test_digests(files: Sequence[StagedFileSpec]) -> Dict[str, str]:
    digests: Dict[str, str] = {}
    for f in files:
        norm = f.path.strip()
        if f.kind == "test" or norm.startswith("tests/"):
            digests[norm] = sha256_str(f.content)
    return digests


def _extract_source_digest(files: Sequence[StagedFileSpec]) -> str:
    hasher = hashlib.sha256()
    pairs: List[Tuple[str, str]] = []
    for f in files:
        norm = f.path.strip()
        if not (f.kind == "test" or norm.startswith("tests/")):
            pairs.append((norm, sha256_str(f.content)))
    for path, dig in sorted(pairs):
        hasher.update(f"{path}:{dig}\n".encode("utf-8"))
    return hasher.hexdigest()


class BugDiagnosisEngine:
    """Analyze redacted sandbox test failures to produce structured source-only repair guidance (ACC-97)."""

    def diagnose(
        self,
        failed_receipt: SandboxExecutionReceipt,
        original_files: Sequence[StagedFileSpec],
    ) -> BugDiagnosis:
        combined = f"{failed_receipt.redacted_stdout}\n{failed_receipt.redacted_stderr}".strip()
        matches = _TRACEBACK_FILE_RE.findall(combined)
        suspected: List[str] = []
        for path, _line in matches:
            if not path.startswith("tests/") and not path.startswith("/usr/") and path not in suspected:
                suspected.append(path)

        lines = [ln.strip() for ln in combined.splitlines() if ln.strip()]
        headline = lines[-1][:240] if lines else f"Test run failed ({failed_receipt.failure_category.value})"

        locked_tests = _extract_test_digests(original_files)
        category = failed_receipt.failure_category
        if category == SandboxFailureCategory.IMPORT_ERROR:
            guidance = "Fix module/symbol import names or package exports in source files without modifying tests."
        elif category == SandboxFailureCategory.SYNTAX_ERROR:
            guidance = "Fix Python syntax/indentation error in source files while keeping tests untouched."
        elif category == SandboxFailureCategory.ASSERTION_FAILURE:
            guidance = "Align implementation return values and edge-case logic in source files to satisfy existing test assertions."
        elif category == SandboxFailureCategory.TIMEOUT:
            guidance = "Eliminate infinite loops or excessive complexity in source code within sandbox timeout."
        else:
            guidance = "Inspect traceback and repair source implementation defects without altering any test file."

        return BugDiagnosis(
            failed_run_id=failed_receipt.run_id,
            failure_category=category,
            suspected_files=suspected,
            error_headline=headline,
            repair_instructions=guidance,
            locked_test_digests=locked_tests,
        )


def verify_source_only_repair(
    original_files: Sequence[StagedFileSpec],
    repaired_files: Sequence[StagedFileSpec],
) -> Tuple[str, str, str]:
    """Enforce QA-005 / ACC-97: verify every original test file is byte-for-byte unchanged.

    Returns `(original_source_digest, repaired_source_digest, locked_test_digest)` or raises
    `TestRewriteForbiddenError`.
    """
    orig_tests = _extract_test_digests(original_files)
    if not orig_tests:
        raise TestRewriteForbiddenError("Original candidate has zero locked test files to anchor repair.")

    new_tests = _extract_test_digests(repaired_files)
    if set(orig_tests.keys()) != set(new_tests.keys()):
        missing = sorted(set(orig_tests.keys()) - set(new_tests.keys()))
        added = sorted(set(new_tests.keys()) - set(orig_tests.keys()))
        raise TestRewriteForbiddenError(
            f"QA-005 / ACC-97 violation: Repair altered test file set (missing={missing}, added={added})."
        )

    for path, orig_digest in orig_tests.items():
        if new_tests[path] != orig_digest:
            raise TestRewriteForbiddenError(
                f"QA-005 / ACC-97 violation: Repair rewrote locked test file '{path}'."
            )

    orig_src_digest = _extract_source_digest(original_files)
    new_src_digest = _extract_source_digest(repaired_files)

    test_hasher = hashlib.sha256()
    for p in sorted(orig_tests):
        test_hasher.update(f"{p}:{orig_tests[p]}\n".encode("utf-8"))
    return orig_src_digest, new_src_digest, test_hasher.hexdigest()


RepairGeneratorCallable = Callable[[BugDiagnosis, Sequence[StagedFileSpec]], Sequence[StagedFileSpec]]


class SourceOnlyRepairCoordinator:
    """Coordinate fresh authorized source-only repair attempts while retaining all prior FAIL receipts (QA-005, QA-006)."""

    def __init__(self, sandbox_runner: DockerSandboxRunner) -> None:
        self._sandbox = sandbox_runner
        self._diagnosis_engine = BugDiagnosisEngine()
        self._repair_history: List[RepairAttemptReceipt] = []

    def list_repairs(self, project_id: Optional[str] = None) -> List[RepairAttemptReceipt]:
        if project_id is None:
            return list(self._repair_history)
        return [r for r in self._repair_history if r.project_id == project_id]

    def execute_authorized_repair(
        self,
        *,
        tenant_id: str = "default-tenant",
        project_id: str,
        task_id: str,
        stage_name: str = "implementation",
        module_id: Optional[str] = None,
        authorized_by_id: str,
        failed_receipt: SandboxExecutionReceipt,
        original_files: Sequence[StagedFileSpec],
        repaired_files: Optional[Sequence[StagedFileSpec]] = None,
        repair_generator: Optional[RepairGeneratorCallable] = None,
    ) -> RepairAttemptReceipt:
        """Validate authorization, guarantee locked tests are unmodified, and retest in a fresh sandbox attempt."""
        if not authorized_by_id.strip():
            raise PermissionError("QA-005 violation: Source-only repair requires an explicit authorized approver ID.")
        if failed_receipt.passed:
            raise ValueError("Repair cannot be triggered for an already-passing sandbox receipt.")

        diagnosis = self._diagnosis_engine.diagnose(failed_receipt, original_files)
        next_attempt = failed_receipt.attempt_number + 1

        candidate_files: Sequence[StagedFileSpec]
        if repaired_files is not None:
            candidate_files = repaired_files
        elif repair_generator is not None:
            candidate_files = repair_generator(diagnosis, original_files)
        else:
            raise ValueError("Either `repaired_files` or `repair_generator` must be provided.")

        try:
            orig_src_dig, rep_src_dig, locked_test_dig = verify_source_only_repair(
                original_files, candidate_files
            )
        except TestRewriteForbiddenError as exc:
            rejected = RepairAttemptReceipt(
                project_id=project_id,
                task_id=task_id,
                authorized_by_id=authorized_by_id,
                original_failed_run_id=failed_receipt.run_id,
                new_attempt_number=next_attempt,
                diagnosis=diagnosis,
                tests_verified_unchanged=False,
                original_source_digest=failed_receipt.source_digest,
                repaired_source_digest="",
                locked_test_digest=failed_receipt.test_digest,
                retest_receipt=None,
                succeeded=False,
                rejection_reason=str(exc),
            )
            self._repair_history.append(rejected)
            raise

        retest = self._sandbox.run_candidate_tests(
            tenant_id=tenant_id,
            project_id=project_id,
            stage_name=stage_name,
            module_id=module_id,
            attempt_number=next_attempt,
            files=candidate_files,
        )
        receipt = RepairAttemptReceipt(
            project_id=project_id,
            task_id=task_id,
            authorized_by_id=authorized_by_id,
            original_failed_run_id=failed_receipt.run_id,
            new_attempt_number=next_attempt,
            diagnosis=diagnosis,
            tests_verified_unchanged=True,
            original_source_digest=orig_src_dig,
            repaired_source_digest=rep_src_dig,
            locked_test_digest=locked_test_dig,
            retest_receipt=retest,
            succeeded=retest.passed,
            rejection_reason=None if retest.passed else f"Retest failed ({retest.failure_category.value}).",
        )
        self._repair_history.append(receipt)
        return receipt
