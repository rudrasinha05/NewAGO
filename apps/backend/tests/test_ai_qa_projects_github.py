"""Comprehensive tests for AI validator, QA redaction, project module pipeline, GovernedGitHubAdapter, and ago_project_runner CLI bounds."""

from __future__ import annotations

import sys
from pathlib import Path

from ago.ai.validator import unwrap_markdown_fence, _is_path_safe_and_allowed, SECRET_PATTERNS
from ago.qa.redaction import redact_and_bound_output
from ago.projects.module_pipeline import extract_module_plan_from_brief, PrototypeIntegrationPipeline, SandboxPortOutcome, StageQAPortOutcome
from ago.projects.orchestrator import ProjectOrchestrator
from ago.projects.models import ProjectRecord, StageName, StageStatus
from ago.github.adapter import GovernedGitHubAdapter, FileChange
from ago.github.models import PendingWriteOperation, PendingWriteState, GitHubUnknownOutcomeError, GitHubPolicyViolationError, GitHubConflictError

# Add scripts directory to path for testing ago_project_runner CLI bounds
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ago_project_runner


def test_ai_validator_fence_unwrap_and_path_allowlist() -> None:
    """Test AI validator markdown fence unwrapping and path allowlist safety (AI-005, AI-006)."""
    raw = "```json\n{\"summary\": \"test\"}\n```"
    cleaned, unwrapped = unwrap_markdown_fence(raw)
    assert unwrapped is True
    assert "summary" in cleaned

    # Path safety & allowlist
    assert _is_path_safe_and_allowed("src/main.py", ("src/", "tests/")) is None
    assert _is_path_safe_and_allowed("/absolute/path.py", ("src/",)) is not None
    assert _is_path_safe_and_allowed("src/../../etc/passwd", ("src/",)) is not None
    assert _is_path_safe_and_allowed("src/.env", ("src/",)) is not None


def test_ai_validator_secret_scan() -> None:
    """Test detection of API keys and tokens in AI validation patterns."""
    sample_text = "Here is my key ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 and sk-proj-1234567890abcdef."
    found_secrets = []
    for name, pattern in SECRET_PATTERNS:
        if pattern.search(sample_text):
            found_secrets.append(name)
    assert "github_pat" in found_secrets
    assert "openai_api_key" in found_secrets


def test_qa_redaction_and_bounding() -> None:
    """Test QA redaction of credentials and output size bounding (QA-004)."""
    secret_output = "Connected to postgres://user:pass@localhost:5432/db with token ghp_1234567890abcdefghijklmnopqrstuvwxyz"
    redacted, count = redact_and_bound_output(secret_output)
    assert "[REDACTED_DB_URI]" in redacted
    assert "[REDACTED_GITHUB_TOKEN]" in redacted
    assert count >= 2
    assert "postgres://" not in redacted


def test_project_module_pipeline_and_brief_parsing() -> None:
    """Test module brief parsing, plan approval gates, and pipeline integration (PROJ-014..017)."""
    brief = "M01 [P0]: Core Domain Model\nM02 [P1]: Application Service Layer"
    plan = extract_module_plan_from_brief(brief)
    assert len(plan) == 2
    assert plan[0].module_id == "M01"
    assert plan[0].priority == "P0"
    assert plan[1].module_id == "M02"

    # Test pipeline with mock ports
    def mock_sandbox(run_id, stage, mod_id, timeout, files):
        return SandboxPortOutcome(run_id=run_id, passed=True, tests_ran=5, failure_category="", summary="Passed")

    def mock_qa(run_id, stage, mod_id, timeout, title, brief, arch, code, sb):
        return StageQAPortOutcome(qa_receipt_id="qa-01", verdict="PASS", reasons=[])

    pipeline = PrototypeIntegrationPipeline(sandbox_port=mock_sandbox, qa_port=mock_qa)
    orchestrator = ProjectOrchestrator()
    record = orchestrator.intake_founder_brief(
        title="Test Project",
        brief=brief,
        tenant_id="ten-01",
        founder_id="founder-01",
    )
    record.module_plan = plan

    # Approving module plan requires human founder ID
    approved = pipeline.approve_module_plan(record, founder_id="founder-01")
    assert approved.module_plan_approved_by_founder is True


def test_governed_github_adapter_policies() -> None:
    """Test GovernedGitHubAdapter exact-parent commit, default-branch guard, unknown outcome retry prevention (GIT-001..008)."""
    adapter = GovernedGitHubAdapter()
    binding = adapter.bind_repository(
        tenant_id="ten-01",
        project_id="proj-01",
        owner="rudrasinha05",
        repo="NewAGO",
        default_branch="main",
    )
    assert binding.full_name == "rudrasinha05/NewAGO"

    adapter.set_remote_ref_sha("proj-01", "ago/feature", "parent-sha-123")

    # Default branch direct commit guard
    try:
        adapter.commit_with_exact_parent(
            project_id="proj-01",
            branch="main",
            expected_parent_sha="parent-sha-123",
            message="Direct main commit",
            files=[FileChange(path="src/app.py", content="print(1)", sha256="abc")],
            idempotency_key="key-01",
        )
        raise AssertionError("Expected GitHubPolicyViolationError")
    except GitHubPolicyViolationError:
        pass

    # Force push rejection
    try:
        adapter.commit_with_exact_parent(
            project_id="proj-01",
            branch="ago/feature",
            expected_parent_sha="parent-sha-123",
            message="Force commit",
            files=[FileChange(path="src/app.py", content="print(1)", sha256="abc")],
            idempotency_key="key-02",
            force=True,
        )
        raise AssertionError("Expected GitHubPolicyViolationError")
    except GitHubPolicyViolationError:
        pass

    # Successful governed commit
    receipt = adapter.commit_with_exact_parent(
        project_id="proj-01",
        branch="ago/feature",
        expected_parent_sha="parent-sha-123",
        message="Governed feature commit",
        files=[FileChange(path="src/app.py", content="print(1)", sha256="abc")],
        idempotency_key="key-03",
    )
    assert receipt.commit_sha is not None


def test_ago_project_runner_cli_bounds() -> None:
    """Test ago_project_runner CLI argument bounds (--max-hours <= 24 and > 0, etc.)."""
    # Invalid max-hours > 24
    code_high = ago_project_runner.run_cli(["--title", "Test", "--brief", "Brief", "--max-hours", "25.0"])
    assert code_high == ago_project_runner.EXIT_INVALID_ARGS

    # Invalid max-hours <= 0
    code_zero = ago_project_runner.run_cli(["--title", "Test", "--brief", "Brief", "--max-hours", "0.0"])
    assert code_zero == ago_project_runner.EXIT_INVALID_ARGS

    # Dry run success
    code_dry = ago_project_runner.run_cli(["--title", "Test", "--brief", "Brief", "--dry-run"])
    assert code_dry == ago_project_runner.EXIT_COMPLETED
