"""Execution router wiring governed GitHub adapter, reconciliation, releases, and bug tracking (GIT-001..009)."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.github import (
    BugStatus,
    FileChange,
    GitHubBindingError,
    GitHubConflictError,
    GitHubError,
    GitHubPolicyViolationError,
    GitHubUnknownOutcomeError,
    GovernedGitHubAdapter,
    ReleaseAndBugTracker,
)

router = APIRouter(prefix="/github", tags=["github"])

_MODULE = "github"
_DEFAULT_TENANT = "default-tenant"
_adapter = GovernedGitHubAdapter()
_tracker = ReleaseAndBugTracker()


def _tenant_for_project(project_id: str | None) -> str:
    if project_id:
        for row in pg_store.list_all_tenant_records(_MODULE, "binding"):
            if str(row.get("project_id") or "") == project_id:
                return str(row.get("tenant_id") or _DEFAULT_TENANT)
    return _DEFAULT_TENANT


def _map_github_error(exc: GitHubError) -> HTTPException:
    if isinstance(exc, GitHubBindingError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, GitHubPolicyViolationError):
        return HTTPException(status_code=403, detail=exc.message)
    if isinstance(exc, (GitHubConflictError, GitHubUnknownOutcomeError)):
        return HTTPException(status_code=409, detail=exc.message)
    return HTTPException(status_code=400, detail=exc.message)


class BindRepoRequest(BaseModel):
    tenant_id: str = "default-tenant"
    project_id: str
    owner: str
    repo: str
    default_branch: str = "main"
    allowed_branch_prefixes: list[str] = Field(default_factory=lambda: ["ago/", "feat/", "fix/"])
    bound_by: str = "founder-01"


class CommitRequest(BaseModel):
    project_id: str
    branch: str
    expected_parent_sha: str
    message: str
    files: list[FileChange]
    idempotency_key: str
    force: bool = False
    author_login: Optional[str] = None


class ReconcileRequest(BaseModel):
    idempotency_key: str
    observed_remote_sha: Optional[str] = None


class VerifyCIRequest(BaseModel):
    project_id: str
    commit_sha: str
    observed_check: Optional[dict[str, Any]] = None


class CreateDraftPRRequest(BaseModel):
    project_id: str
    head_branch: str
    head_sha: str
    title: str
    body: str
    base_branch: Optional[str] = None
    draft: bool = True


class ClassifyPushRequest(BaseModel):
    project_id: str
    branch: str
    commit_sha: str
    author_login: str
    commit_message: str = ""
    parent_sha: Optional[str] = None


class ProposeReleaseRequest(BaseModel):
    project_id: str
    repo_full_name: str
    tag: str
    commit_sha: str
    pr_number: Optional[int] = None
    rollback_target_sha: Optional[str] = None
    notes: str = ""


class ApproveReleaseRequest(BaseModel):
    approved_by: str = "founder-01"


class RollbackReleaseRequest(BaseModel):
    target_sha: Optional[str] = None
    reason: str


class ReportBugRequest(BaseModel):
    project_id: str
    title: str
    severity: str = "medium"
    linked_commit_sha: Optional[str] = None
    linked_pr_number: Optional[int] = None
    diagnosis_summary: str = ""


class UpdateBugStatusRequest(BaseModel):
    status: BugStatus
    fixed_by_commit_sha: Optional[str] = None
    diagnosis_summary: Optional[str] = None


@router.get("/bindings")
def list_bindings(tenant_id: Optional[str] = None) -> list[dict[str, Any]]:
    if tenant_id:
        return pg_store.list_records(tenant_id, _MODULE, "binding")
    return pg_store.list_all_tenant_records(_MODULE, "binding")


@router.post("/bindings")
def bind_repository(req: BindRepoRequest) -> dict[str, Any]:
    try:
        data = _adapter.bind_repository(
            tenant_id=req.tenant_id,
            project_id=req.project_id,
            owner=req.owner,
            repo=req.repo,
            default_branch=req.default_branch,
            allowed_branch_prefixes=req.allowed_branch_prefixes,
            bound_by=req.bound_by,
        ).model_dump(mode="json")
        record_id = str(data.get("binding_id") or req.project_id)
        pg_store.upsert_record(req.tenant_id, _MODULE, "binding", record_id, data)
        return data
    except GitHubError as exc:
        raise _map_github_error(exc) from exc


@router.post("/commits")
def commit_with_exact_parent(req: CommitRequest) -> dict[str, Any]:
    try:
        data = _adapter.commit_with_exact_parent(
            project_id=req.project_id,
            branch=req.branch,
            expected_parent_sha=req.expected_parent_sha,
            message=req.message,
            files=req.files,
            idempotency_key=req.idempotency_key,
            force=req.force,
            author_login=req.author_login,
        ).model_dump(mode="json")
        tenant_id = _tenant_for_project(req.project_id)
        record_id = str(data.get("commit_sha") or req.idempotency_key)
        pg_store.upsert_record(tenant_id, _MODULE, "commit", record_id, data)
        return data
    except GitHubError as exc:
        if isinstance(exc, GitHubUnknownOutcomeError):
            tenant_id = _tenant_for_project(req.project_id)
            for op in _adapter.list_pending_operations(project_id=req.project_id):
                op_data = op.model_dump(mode="json")
                op_id = str(op_data.get("idempotency_key") or op_data.get("operation_id") or req.idempotency_key)
                pg_store.upsert_record(tenant_id, _MODULE, "pending_op", op_id, op_data)
        raise _map_github_error(exc) from exc


@router.get("/commits")
def list_commits(project_id: Optional[str] = None) -> list[dict[str, Any]]:
    rows = pg_store.list_all_tenant_records(_MODULE, "commit")
    if project_id:
        return [r for r in rows if str(r.get("project_id") or "") == project_id]
    return rows


@router.post("/reconcile")
def reconcile_unknown_write(req: ReconcileRequest) -> dict[str, Any]:
    try:
        data = _adapter.reconcile_unknown_write(
            req.idempotency_key,
            observed_remote_sha=req.observed_remote_sha,
        ).model_dump(mode="json")
        tenant_id = _tenant_for_project(str(data.get("project_id") or ""))
        pg_store.upsert_record(tenant_id, _MODULE, "pending_op", req.idempotency_key, data)
        return data
    except GitHubError as exc:
        raise _map_github_error(exc) from exc


@router.get("/operations/pending")
def list_pending_operations(project_id: Optional[str] = None) -> list[dict[str, Any]]:
    rows = pg_store.list_all_tenant_records(_MODULE, "pending_op")
    if project_id:
        return [r for r in rows if str(r.get("project_id") or "") == project_id]
    return rows


@router.post("/ci/verify")
def verify_ci_for_sha(req: VerifyCIRequest) -> dict[str, Any]:
    try:
        data = _adapter.verify_ci_for_sha(
            project_id=req.project_id,
            commit_sha=req.commit_sha,
            observed_check=req.observed_check,
        ).model_dump(mode="json")
        tenant_id = _tenant_for_project(req.project_id)
        pg_store.upsert_record(tenant_id, _MODULE, "ci_check", f"{req.project_id}:{req.commit_sha}", data)
        return data
    except GitHubError as exc:
        raise _map_github_error(exc) from exc


@router.post("/prs/draft")
def create_draft_pr(req: CreateDraftPRRequest) -> dict[str, Any]:
    try:
        data = _adapter.create_draft_pr(
            project_id=req.project_id,
            head_branch=req.head_branch,
            head_sha=req.head_sha,
            title=req.title,
            body=req.body,
            base_branch=req.base_branch,
            draft=req.draft,
        ).model_dump(mode="json")
        tenant_id = _tenant_for_project(req.project_id)
        pr_id = str(data.get("pr_number") or data.get("id") or f"{req.project_id}:{req.head_sha}")
        pg_store.upsert_record(tenant_id, _MODULE, "pr", f"{req.project_id}:{pr_id}", data)
        return data
    except GitHubError as exc:
        raise _map_github_error(exc) from exc


@router.get("/prs")
def list_prs(project_id: Optional[str] = None) -> list[dict[str, Any]]:
    rows = pg_store.list_all_tenant_records(_MODULE, "pr")
    if project_id:
        return [r for r in rows if str(r.get("project_id") or "") == project_id]
    return rows


@router.post("/pushes/classify")
def classify_branch_push(req: ClassifyPushRequest) -> dict[str, Any]:
    try:
        data = _adapter.classify_branch_push(
            project_id=req.project_id,
            branch=req.branch,
            commit_sha=req.commit_sha,
            author_login=req.author_login,
            commit_message=req.commit_message,
            parent_sha=req.parent_sha,
        ).model_dump(mode="json")
        tenant_id = _tenant_for_project(req.project_id)
        pg_store.upsert_record(
            tenant_id, _MODULE, "push_classification", f"{req.project_id}:{req.commit_sha}", data
        )
        return data
    except GitHubError as exc:
        raise _map_github_error(exc) from exc


@router.get("/releases")
def list_releases(project_id: Optional[str] = None) -> list[dict[str, Any]]:
    rows = pg_store.list_all_tenant_records(_MODULE, "release")
    if project_id:
        return [r for r in rows if str(r.get("project_id") or "") == project_id]
    return rows


@router.post("/releases")
def propose_release(req: ProposeReleaseRequest) -> dict[str, Any]:
    try:
        data = _tracker.propose_release(
            project_id=req.project_id,
            repo_full_name=req.repo_full_name,
            tag=req.tag,
            commit_sha=req.commit_sha,
            pr_number=req.pr_number,
            rollback_target_sha=req.rollback_target_sha,
            notes=req.notes,
        ).model_dump(mode="json")
        tenant_id = _tenant_for_project(req.project_id)
        release_id = str(data.get("release_id") or f"{req.project_id}:{req.tag}")
        pg_store.upsert_record(tenant_id, _MODULE, "release", release_id, data)
        return data
    except GitHubError as exc:
        raise _map_github_error(exc) from exc


@router.post("/releases/{release_id}/approve")
def approve_release(release_id: str, req: ApproveReleaseRequest | None = None) -> dict[str, Any]:
    payload = req or ApproveReleaseRequest()
    try:
        data = _tracker.approve_release(release_id, approved_by=payload.approved_by).model_dump(mode="json")
        tenant_id = _tenant_for_project(str(data.get("project_id") or ""))
        pg_store.upsert_record(tenant_id, _MODULE, "release", release_id, data)
        return data
    except GitHubError as exc:
        raise _map_github_error(exc) from exc


@router.post("/releases/{release_id}/rollback")
def rollback_release(release_id: str, req: RollbackReleaseRequest) -> dict[str, Any]:
    try:
        data = _tracker.rollback_release(
            release_id,
            target_sha=req.target_sha,
            reason=req.reason,
        ).model_dump(mode="json")
        tenant_id = _tenant_for_project(str(data.get("project_id") or ""))
        pg_store.upsert_record(tenant_id, _MODULE, "release", release_id, data)
        return data
    except GitHubError as exc:
        raise _map_github_error(exc) from exc


@router.get("/bugs")
def list_bugs(project_id: Optional[str] = None) -> list[dict[str, Any]]:
    rows = pg_store.list_all_tenant_records(_MODULE, "bug")
    if project_id:
        return [r for r in rows if str(r.get("project_id") or "") == project_id]
    return rows


@router.post("/bugs")
def report_bug(req: ReportBugRequest) -> dict[str, Any]:
    try:
        data = _tracker.report_bug(
            project_id=req.project_id,
            title=req.title,
            severity=req.severity,
            linked_commit_sha=req.linked_commit_sha,
            linked_pr_number=req.linked_pr_number,
            diagnosis_summary=req.diagnosis_summary,
        ).model_dump(mode="json")
        tenant_id = _tenant_for_project(req.project_id)
        bug_id = str(data.get("bug_id") or f"{req.project_id}:{req.title}")
        pg_store.upsert_record(tenant_id, _MODULE, "bug", bug_id, data)
        return data
    except GitHubError as exc:
        raise _map_github_error(exc) from exc


@router.post("/bugs/{bug_id}/status")
def update_bug_status(bug_id: str, req: UpdateBugStatusRequest) -> dict[str, Any]:
    try:
        data = _tracker.update_bug_status(
            bug_id,
            status=req.status,
            fixed_by_commit_sha=req.fixed_by_commit_sha,
            diagnosis_summary=req.diagnosis_summary,
        ).model_dump(mode="json")
        tenant_id = _tenant_for_project(str(data.get("project_id") or ""))
        pg_store.upsert_record(tenant_id, _MODULE, "bug", bug_id, data)
        return data
    except GitHubError as exc:
        raise _map_github_error(exc) from exc


__all__ = ["router"]
