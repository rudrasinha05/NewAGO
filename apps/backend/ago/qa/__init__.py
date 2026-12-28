"""AGO Isolated Docker Sandbox Runner, Source-Only Repair, and Independent AI QA (QA-001..009, ACC-97)."""

from .models import (
    AIStageQAReceipt,
    AcceptanceDimensionCheck,
    BugDiagnosis,
    ProductAcceptanceReceipt,
    QAGateKind,
    QAIndependenceViolationError,
    QAVerdict,
    RepairAttemptReceipt,
    SandboxExecutionReceipt,
    SandboxFailureCategory,
    SandboxSecurityProfile,
    StagedCandidateManifest,
    StagedFileSpec,
    TestRewriteForbiddenError,
)
from .redaction import redact_and_bound_output
from .repair import BugDiagnosisEngine, RepairGeneratorCallable, SourceOnlyRepairCoordinator, verify_source_only_repair
from .reviewer import (
    IndependentAIQAReviewer,
    ProductAcceptanceEvaluator,
    QAModelVerdictOutput,
    QAReviewInferenceCallable,
    REQUIRED_ACCEPTANCE_DIMENSIONS,
)
from .sandbox import CandidateStagingArea, CommandExecutorCallable, CommandResult, DockerSandboxRunner

__all__ = [
    "AIStageQAReceipt",
    "AcceptanceDimensionCheck",
    "BugDiagnosis",
    "BugDiagnosisEngine",
    "CandidateStagingArea",
    "CommandExecutorCallable",
    "CommandResult",
    "DockerSandboxRunner",
    "IndependentAIQAReviewer",
    "ProductAcceptanceEvaluator",
    "ProductAcceptanceReceipt",
    "QAGateKind",
    "QAIndependenceViolationError",
    "QAModelVerdictOutput",
    "QAReviewInferenceCallable",
    "QAVerdict",
    "REQUIRED_ACCEPTANCE_DIMENSIONS",
    "RepairAttemptReceipt",
    "RepairGeneratorCallable",
    "SandboxExecutionReceipt",
    "SandboxFailureCategory",
    "SandboxSecurityProfile",
    "SourceOnlyRepairCoordinator",
    "StagedCandidateManifest",
    "StagedFileSpec",
    "TestRewriteForbiddenError",
    "redact_and_bound_output",
    "verify_source_only_repair",
]
