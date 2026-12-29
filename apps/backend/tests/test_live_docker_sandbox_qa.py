"""Real-Docker sandbox QA behaviour tests (QA-004, QA-005, QA-006, AI-008, ACC-127).

Runs real containers against the local Docker daemon with NO mocks.
"""

from __future__ import annotations

import hashlib
import subprocess
from typing import Dict

import pytest

from ago.ai.connectors import ProviderRegistry
from ago.ai.models import (
    BudgetExhaustedError,
    ModelInferenceRequest,
    ProviderKind,
    ResourceBudgetPolicy,
    TaskPurpose,
)
from ago.qa import (
    CandidateStagingArea,
    DockerSandboxRunner,
    QAVerdict,
    SandboxFailureCategory,
    SandboxSecurityProfile,
    SourceOnlyRepairCoordinator,
    StagedFileSpec,
    TestRewriteForbiddenError,
)
from ago.qa.models import sha256_str

LIVE_DOCKER_IMAGE = "python:3.12-slim"


def _expected_group_digest(path_to_content: Dict[str, str]) -> str:
    hasher = hashlib.sha256()
    for path in sorted(path_to_content):
        hasher.update(f"{path}:{sha256_str(path_to_content[path])}\n".encode("utf-8"))
    return hasher.hexdigest()


def _make_runner(timeout_seconds: float = 30.0) -> DockerSandboxRunner:
    profile = SandboxSecurityProfile(
        docker_image=LIVE_DOCKER_IMAGE,
        timeout_seconds=timeout_seconds,
    )
    return DockerSandboxRunner(staging_area=CandidateStagingArea(), profile=profile)


def _require_docker(runner: DockerSandboxRunner) -> None:
    ok, msg = runner.check_docker_available()
    assert ok, f"Real Docker daemon is required for live QA tests: {msg}"


def test_qa004_real_docker_digests_evidence_category_and_redaction() -> None:
    """QA-004: verify source/test digests, exact counts, failure category, and secret redaction on real Docker run."""
    runner = _make_runner()
    _require_docker(runner)

    secret_gh = "ghp_0123456789abcdefghijklmnopqrstuvwxyz"
    secret_openai = "sk-proj-0123456789abcdefghijklmnop"
    secret_db = "postgres://ago_user:supersecret@db.internal:5432/ago"
    secret_literal = "INTERNAL_CANARY_TOKEN_987654"

    src_code = (
        "def multiply(a: int, b: int) -> int:\n"
        "    return a + b  # intentional bug for QA-004\n"
    )
    test_code = (
        "import sys\n"
        "import unittest\n"
        "from src.math_ops import multiply\n\n"
        "class TestMathOps(unittest.TestCase):\n"
        "    def test_zero(self):\n"
        "        self.assertEqual(multiply(0, 0), 0)\n\n"
        "    def test_positive_and_leak_secrets(self):\n"
        f"        print('gh={secret_gh}')\n"
        f"        print('oai={secret_openai}')\n"
        f"        sys.stderr.write('db={secret_db}\\n')\n"
        f"        sys.stderr.write('lit={secret_literal}\\n')\n"
        "        self.assertEqual(multiply(3, 4), 12)\n"
    )

    files = [
        StagedFileSpec(path="src/__init__.py", content="", kind="source"),
        StagedFileSpec(path="src/math_ops.py", content=src_code, kind="source"),
        StagedFileSpec(path="tests/test_math_ops.py", content=test_code, kind="test"),
    ]

    receipt = runner.run_candidate_tests(
        project_id="proj-qa004",
        files=files,
        sensitive_literals=[secret_literal],
    )

    # Hardened Docker flags present on receipt
    cmd_str = " ".join(receipt.docker_command)
    assert "--network none" in cmd_str
    assert "--read-only" in cmd_str
    assert "--user 65534:65534" in cmd_str
    assert "--cap-drop ALL" in cmd_str
    assert "no-new-privileges" in cmd_str
    assert "<STAGED_DIR>:/workspace:ro" in cmd_str

    # Exact verdict, category, and test evidence
    assert receipt.passed is False
    assert receipt.verdict == QAVerdict.FAIL
    assert receipt.failure_category == SandboxFailureCategory.ASSERTION_FAILURE
    assert receipt.tests_ran == 2
    assert receipt.tests_passed == 1
    assert receipt.tests_failed == 1
    assert receipt.tests_errored == 0
    assert receipt.exit_code != 0
    assert receipt.timed_out is False

    # Exact SHA-256 digests
    assert receipt.source_digest == _expected_group_digest(
        {"src/__init__.py": "", "src/math_ops.py": src_code}
    )
    assert receipt.test_digest == _expected_group_digest(
        {"tests/test_math_ops.py": test_code}
    )
    assert receipt.bundle_digest == _expected_group_digest(
        {
            "src/__init__.py": "",
            "src/math_ops.py": src_code,
            "tests/test_math_ops.py": test_code,
        }
    )

    # Secrets and sensitive literals redacted from stdout/stderr
    combined = f"{receipt.redacted_stdout}\n{receipt.redacted_stderr}"
    assert secret_gh not in combined
    assert secret_openai not in combined
    assert secret_db not in combined
    assert secret_literal not in combined
    assert "[REDACTED_GITHUB_TOKEN]" in combined
    assert "[REDACTED_OPENAI_KEY]" in combined
    assert "[REDACTED_DB_URI]" in combined
    assert "[REDACTED_CONFIDENTIAL]" in combined
    assert receipt.redactions_applied >= 4


def test_qa005_repair_refuses_test_rewrite_and_preserves_approval_gates() -> None:
    """QA-005: SourceOnlyRepairCoordinator rejects missing approval and any test modification after real Docker FAIL."""
    runner = _make_runner()
    _require_docker(runner)
    coordinator = SourceOnlyRepairCoordinator(runner)

    buggy_src = "def add(a: int, b: int) -> int:\n    return a - b\n"
    locked_test = (
        "import unittest\n"
        "from src.calc import add\n\n"
        "class TestCalc(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(add(2, 3), 5)\n"
    )
    original_files = [
        StagedFileSpec(path="src/__init__.py", content="", kind="source"),
        StagedFileSpec(path="src/calc.py", content=buggy_src, kind="source"),
        StagedFileSpec(path="tests/test_calc.py", content=locked_test, kind="test"),
    ]

    fail_receipt = runner.run_candidate_tests(
        project_id="proj-qa005",
        files=original_files,
        attempt_number=1,
    )
    assert fail_receipt.passed is False
    assert fail_receipt.failure_category == SandboxFailureCategory.ASSERTION_FAILURE
    fail_snapshot = fail_receipt.model_dump()

    # 1. Approval gate: empty authorized_by_id refused
    with pytest.raises(PermissionError, match="authorized approver"):
        coordinator.execute_authorized_repair(
            project_id="proj-qa005",
            task_id="task-qa005",
            authorized_by_id="   ",
            failed_receipt=fail_receipt,
            original_files=original_files,
            repaired_files=[
                StagedFileSpec(path="src/__init__.py", content="", kind="source"),
                StagedFileSpec(path="src/calc.py", content="def add(a, b):\n    return a + b\n", kind="source"),
                StagedFileSpec(path="tests/test_calc.py", content=locked_test, kind="test"),
            ],
        )

    # 2. Rewriting an existing test file is forbidden
    weakened_test = locked_test.replace("5", "-1")
    with pytest.raises(TestRewriteForbiddenError, match="rewrote locked test file"):
        coordinator.execute_authorized_repair(
            project_id="proj-qa005",
            task_id="task-qa005",
            authorized_by_id="founder-01",
            failed_receipt=fail_receipt,
            original_files=original_files,
            repaired_files=[
                StagedFileSpec(path="src/__init__.py", content="", kind="source"),
                StagedFileSpec(path="src/calc.py", content=buggy_src, kind="source"),
                StagedFileSpec(path="tests/test_calc.py", content=weakened_test, kind="test"),
            ],
        )

    # 3. Dropping/adding test files is forbidden
    with pytest.raises(TestRewriteForbiddenError, match="altered test file set"):
        coordinator.execute_authorized_repair(
            project_id="proj-qa005",
            task_id="task-qa005",
            authorized_by_id="founder-01",
            failed_receipt=fail_receipt,
            original_files=original_files,
            repaired_files=[
                StagedFileSpec(path="src/__init__.py", content="", kind="source"),
                StagedFileSpec(path="src/calc.py", content=buggy_src, kind="source"),
            ],
        )

    # Rejected repair attempts are logged with tests_verified_unchanged=False
    repairs = coordinator.list_repairs(project_id="proj-qa005")
    assert len(repairs) == 2
    assert all(not r.succeeded and not r.tests_verified_unchanged and r.retest_receipt is None for r in repairs)

    # Original FAIL receipt remains untouched in runner history
    stored_fail = runner.get_run(fail_receipt.run_id)
    assert stored_fail is not None
    assert stored_fail.model_dump() == fail_snapshot


def test_qa006_source_only_repair_retest_passes_and_retains_original_fail() -> None:
    """QA-006: source-only repair passes in a fresh real Docker attempt while retaining original FAIL unchanged."""
    runner = _make_runner()
    _require_docker(runner)
    coordinator = SourceOnlyRepairCoordinator(runner)

    buggy_src = "def add(a: int, b: int) -> int:\n    return a - b\n"
    fixed_src = "def add(a: int, b: int) -> int:\n    return a + b\n"
    locked_test = (
        "import unittest\n"
        "from src.calc import add\n\n"
        "class TestCalc(unittest.TestCase):\n"
        "    def test_add_positive(self):\n"
        "        self.assertEqual(add(2, 3), 5)\n\n"
        "    def test_add_negative(self):\n"
        "        self.assertEqual(add(-2, 5), 3)\n"
    )
    original_files = [
        StagedFileSpec(path="src/__init__.py", content="", kind="source"),
        StagedFileSpec(path="src/calc.py", content=buggy_src, kind="source"),
        StagedFileSpec(path="tests/test_calc.py", content=locked_test, kind="test"),
    ]
    repaired_files = [
        StagedFileSpec(path="src/__init__.py", content="", kind="source"),
        StagedFileSpec(path="src/calc.py", content=fixed_src, kind="source"),
        StagedFileSpec(path="tests/test_calc.py", content=locked_test, kind="test"),
    ]

    fail_receipt = runner.run_candidate_tests(
        project_id="proj-qa006",
        files=original_files,
        attempt_number=1,
    )
    assert fail_receipt.passed is False
    assert fail_receipt.verdict == QAVerdict.FAIL
    assert fail_receipt.tests_ran == 2
    fail_snapshot = fail_receipt.model_dump()

    repair_receipt = coordinator.execute_authorized_repair(
        project_id="proj-qa006",
        task_id="task-qa006",
        authorized_by_id="founder-01",
        failed_receipt=fail_receipt,
        original_files=original_files,
        repaired_files=repaired_files,
    )

    assert repair_receipt.succeeded is True
    assert repair_receipt.tests_verified_unchanged is True
    assert repair_receipt.original_failed_run_id == fail_receipt.run_id
    assert repair_receipt.new_attempt_number == 2
    assert repair_receipt.original_source_digest == fail_receipt.source_digest
    assert repair_receipt.repaired_source_digest != fail_receipt.source_digest
    assert repair_receipt.locked_test_digest == fail_receipt.test_digest
    assert repair_receipt.rejection_reason is None

    retest = repair_receipt.retest_receipt
    assert retest is not None
    assert retest.run_id != fail_receipt.run_id
    assert retest.attempt_number == 2
    assert retest.passed is True
    assert retest.verdict == QAVerdict.PASS
    assert retest.failure_category == SandboxFailureCategory.NONE
    assert retest.tests_ran == 2
    assert retest.tests_passed == 2
    assert retest.tests_failed == 0
    assert retest.test_digest == fail_receipt.test_digest
    assert retest.source_digest == repair_receipt.repaired_source_digest

    # Original FAIL receipt must remain completely unchanged alongside new PASS receipt
    history = runner.list_runs(project_id="proj-qa006")
    assert len(history) == 2
    retained_fail = runner.get_run(fail_receipt.run_id)
    assert retained_fail is not None
    assert retained_fail.model_dump() == fail_snapshot


def test_ai008_acc127_real_docker_timeout_kill_and_zero_test_refusal() -> None:
    """AI-008 / ACC-127: real Docker timeout kills container and zero-test run never passes."""
    timeout_runner = _make_runner(timeout_seconds=2.0)
    _require_docker(timeout_runner)

    hang_files = [
        StagedFileSpec(path="src/__init__.py", content="", kind="source"),
        StagedFileSpec(
            path="tests/test_hang.py",
            content=(
                "import time\n"
                "import unittest\n\n"
                "class TestHang(unittest.TestCase):\n"
                "    def test_infinite_wait(self):\n"
                "        while True:\n"
                "            time.sleep(1)\n"
            ),
            kind="test",
        ),
    ]

    timeout_receipt = timeout_runner.run_candidate_tests(
        project_id="proj-timeout",
        files=hang_files,
    )
    assert timeout_receipt.passed is False
    assert timeout_receipt.verdict == QAVerdict.FAIL
    assert timeout_receipt.timed_out is True
    assert timeout_receipt.failure_category == SandboxFailureCategory.TIMEOUT

    container_name = f"ago-qa-{timeout_receipt.run_id[:12]}"
    ps_check = subprocess.run(  # noqa: S603
        ["docker", "ps", "-q", "--filter", f"name=^{container_name}$"],
        capture_output=True,
        text=True,
        timeout=5.0,
        check=False,
    )
    assert ps_check.stdout.strip() == "", f"Timed-out container {container_name} is still running"

    # Zero-test refusal in real Docker
    zero_runner = _make_runner(timeout_seconds=15.0)
    zero_files = [
        StagedFileSpec(path="src/__init__.py", content="", kind="source"),
        StagedFileSpec(
            path="tests/test_empty.py",
            content="def helper_not_a_test():\n    return 42\n",
            kind="test",
        ),
    ]
    zero_receipt = zero_runner.run_candidate_tests(
        project_id="proj-zero-tests",
        files=zero_files,
    )
    assert zero_receipt.passed is False
    assert zero_receipt.verdict == QAVerdict.FAIL
    assert zero_receipt.tests_ran == 0
    assert zero_receipt.failure_category == SandboxFailureCategory.ZERO_TESTS


def test_ai008_acc127_connector_credit_and_monthly_limit_exhaustion() -> None:
    """AI-008 / ACC-127: ago.ai.connectors enforces virtual credit and monthly call-limit exhaustion."""
    # 1. Virtual credit exhaustion
    credit_registry = ProviderRegistry(
        budget_policy=ResourceBudgetPolicy(virtual_credit_limit=1.0, virtual_credits_used=1.0)
    )
    credit_req = ModelInferenceRequest(
        employee_id="emp-01",
        role="ENGINEER",
        purpose=TaskPurpose.GENERAL_REASONING,
        system_prompt="System prompt.",
        user_prompt="Hello world.",
        preferred_provider=ProviderKind.OLLAMA,
    )
    with pytest.raises(BudgetExhaustedError, match="virtual AI credits exhausted"):
        credit_registry.execute(credit_req)

    # 2. Monthly call-limit exhaustion with fallback disabled
    limit_registry = ProviderRegistry(budget_policy=ResourceBudgetPolicy(virtual_credit_limit=100.0))
    limit_registry.configure_provider(
        ProviderKind.OPENAI,
        api_key="sk-proj-test-monthly-limit-key-123456",
        monthly_call_limit=0,
        mark_key_tested=True,
    )
    limit_req = ModelInferenceRequest(
        employee_id="emp-01",
        role="ENGINEER",
        purpose=TaskPurpose.CODE_AUTHORING,
        system_prompt="System prompt.",
        user_prompt="Write add().",
        preferred_provider=ProviderKind.OPENAI,
        allow_ollama_fallback=False,
    )
    with pytest.raises(BudgetExhaustedError, match="reached monthly limit"):
        limit_registry.execute(limit_req)

    # 3. Monthly call-limit exhaustion with fallback enabled routes to Ollama
    fallback_req = limit_req.model_copy(update={"allow_ollama_fallback": True})
    decision = limit_registry.route_request(fallback_req)
    assert decision.chosen_provider == ProviderKind.OLLAMA
    assert decision.fallback_applied is True
    assert decision.fallback_reason is not None
    assert "reached monthly limit" in decision.fallback_reason
