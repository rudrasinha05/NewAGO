"""Governed GitHub adapter enforcing exact-parent non-force commits, CI SHA checks, Draft PRs, and no-blind-retry reconciliation (GIT-001..008, ACC-92, ACC-98)."""

from __future__ import annotations

import uuid
from typing import Any, Optional, Sequence

from .models import (
    CIPipelineReceipt,
    CIStatus,
    CommitOrigin,
    CommitReceipt,
    DraftPRReceipt,
    ExternalPushClassification,
    FileChange,
    GitHubBindingError,
    GitHubConflictError,
    GitHubPolicyViolationError,
    GitHubTransportCallable,
    GitHubUnknownOutcomeError,
    PRState,
    PendingWriteOperation,
    PendingWriteState,
    RepoBinding,
    sha256_text,
    utc_now_iso,
)

AGO_COMMIT_TRAILER = "AGO-Origin: autonomous-governed-organization"


class GovernedGitHubAdapter:
    """Policy-enforcing GitHub repository adapter with offline-safe injectable transport."""

    def __init__(
        self,
        *,
        transport: Optional[GitHubTransportCallable] = None,
        ago_bot_login: str = "ago-bot",
    ) -> None:
        self._transport = transport
        self._ago_bot_login = ago_bot_login
        self._bindings: dict[str, RepoBinding] = {}
        self._remote_refs: dict[tuple[str, str], str] = {}
        self._commits: list[CommitReceipt] = []
        self._ago_commit_shas: dict[str, CommitReceipt] = {}
        self._prs: list[DraftPRReceipt] = []
        self._pending_ops: dict[str, PendingWriteOperation] = {}
        self._pr_counter: int = 1

    def set_transport(self, transport: Optional[GitHubTransportCallable]) -> None:
        """Install or clear the injectable GitHub API transport."""
        self._transport = transport

    def bind_repository(
        self,
        *,
        tenant_id: str,
        project_id: str,
        owner: str,
        repo: str,
        default_branch: str = "main",
        allowed_branch_prefixes: Sequence[str] = ("ago/", "feat/", "fix/"),
        bound_by: str = "founder-01",
    ) -> RepoBinding:
        """Bind a GitHub repository to a project with fail-closed governance flags (GIT-001)."""
        clean_owner = owner.strip()
        clean_repo = repo.strip()
        if not clean_owner or not clean_repo or "/" in clean_owner or "/" in clean_repo:
            raise GitHubBindingError("Repository binding requires valid non-empty owner and repo names.")
        if not project_id.strip() or not tenant_id.strip():
            raise GitHubBindingError("Repository binding requires tenant_id and project_id.")
        prefixes = tuple(p.strip() for p in allowed_branch_prefixes if p.strip())
        if not prefixes:
            raise GitHubBindingError("At least one allowed non-default branch prefix is required.")

        binding = RepoBinding(
            binding_id=f"ghbind-{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id.strip(),
            project_id=project_id.strip(),
            owner=clean_owner,
            repo=clean_repo,
            default_branch=default_branch.strip() or "main",
            allowed_branch_prefixes=prefixes,
            require_draft_pr=True,
            forbid_force_push=True,
            bound_by=bound_by.strip() or "founder-01",
        )
        self._bindings[binding.project_id] = binding
        return binding

    def get_binding(self, project_id: str) -> RepoBinding:
        """Retrieve a project's repository binding or fail closed."""
        binding = self._bindings.get(project_id)
        if binding is None:
            raise GitHubBindingError(f"No GitHub repository bound for project {project_id!r}.")
        return binding

    def list_bindings(self, tenant_id: Optional[str] = None) -> list[RepoBinding]:
        """List all repository bindings, optionally filtered by tenant."""
        items = list(self._bindings.values())
        if tenant_id is not None:
            items = [b for b in items if b.tenant_id == tenant_id]
        return items

    def set_remote_ref_sha(self, project_id: str, branch: str, commit_sha: str) -> None:
        """Seed or update the known remote ref SHA (used by local simulation / tests)."""
        binding = self.get_binding(project_id)
        self._remote_refs[(binding.full_name, branch)] = commit_sha

    def get_remote_ref_sha(self, project_id: str, branch: str) -> Optional[str]:
        """Read remote branch tip SHA via transport if configured, else from tracked refs."""
        binding = self.get_binding(project_id)
        if self._transport is not None:
            status, body = self._transport(
                "GET",
                f"/repos/{binding.full_name}/git/ref/heads/{branch}",
                None,
            )
            if status == 200:
                sha = (body.get("object") or {}).get("sha") or body.get("sha")
                if isinstance(sha, str) and sha:
                    self._remote_refs[(binding.full_name, branch)] = sha
                    return sha
            if status == 404:
                return None
        return self._remote_refs.get((binding.full_name, branch))

    def _validate_branch_policy(self, binding: RepoBinding, branch: str) -> None:
        clean_branch = branch.strip()
        if not clean_branch:
            raise GitHubPolicyViolationError("Target branch name must not be empty.")
        if clean_branch == binding.default_branch:
            raise GitHubPolicyViolationError(
                f"Direct commits to default branch {binding.default_branch!r} are forbidden; use a feature branch and Draft PR."
            )
        if not any(clean_branch.startswith(prefix) for prefix in binding.allowed_branch_prefixes):
            raise GitHubPolicyViolationError(
                f"Branch {clean_branch!r} does not match allowed prefixes {binding.allowed_branch_prefixes}."
            )

    def _compute_deterministic_commit_sha(
        self,
        *,
        repo_full_name: str,
        branch: str,
        parent_sha: str,
        message: str,
        files: Sequence[FileChange],
    ) -> str:
        parts = [repo_full_name, branch, parent_sha, message]
        for fc in sorted(files, key=lambda f: f.path):
            parts.append(f"{fc.path}:{fc.sha256}")
        return sha256_text("\n".join(parts))[:40]

    def commit_with_exact_parent(
        self,
        *,
        project_id: str,
        branch: str,
        expected_parent_sha: str,
        message: str,
        files: Sequence[FileChange],
        idempotency_key: str,
        force: bool = False,
        author_login: Optional[str] = None,
    ) -> CommitReceipt:
        """Execute a governed non-force commit verified against the exact remote parent SHA (GIT-002, GIT-003, ACC-92)."""
        binding = self.get_binding(project_id)

        if force:
            raise GitHubPolicyViolationError("Force-push is unconditionally forbidden by AGO governance policy (GIT-003).")

        self._validate_branch_policy(binding, branch)

        if not expected_parent_sha.strip():
            raise GitHubPolicyViolationError("expected_parent_sha is required for exact-parent commits.")
        if not idempotency_key.strip():
            raise GitHubPolicyViolationError("idempotency_key is required to prevent blind duplicate writes.")
        if not files:
            raise GitHubPolicyViolationError("At least one file change is required to create a commit.")

        existing_op = self._pending_ops.get(idempotency_key)
        if existing_op is not None:
            if existing_op.state == PendingWriteState.UNKNOWN_OUTCOME:
                raise GitHubUnknownOutcomeError(
                    f"Write operation {idempotency_key!r} has an UNKNOWN remote outcome. "
                    "Blind retries are forbidden; call reconcile_unknown_write() first (GIT-004, ACC-98)."
                )
            if existing_op.state in {PendingWriteState.APPLIED, PendingWriteState.RECONCILED_APPLIED}:
                for receipt in self._commits:
                    if receipt.idempotency_key == idempotency_key:
                        return receipt

        current_tip = self.get_remote_ref_sha(project_id, branch)
        if current_tip is not None and current_tip != expected_parent_sha:
            raise GitHubConflictError(
                f"Remote branch {binding.full_name}@{branch} tip {current_tip!r} does not match "
                f"expected parent {expected_parent_sha!r}. Non-force commit refused."
            )

        commit_msg = message.strip()
        if AGO_COMMIT_TRAILER not in commit_msg:
            commit_msg = f"{commit_msg}\n\n{AGO_COMMIT_TRAILER}"

        candidate_sha = self._compute_deterministic_commit_sha(
            repo_full_name=binding.full_name,
            branch=branch,
            parent_sha=expected_parent_sha,
            message=commit_msg,
            files=files,
        )

        op = PendingWriteOperation(
            idempotency_key=idempotency_key,
            operation_type="commit_exact_parent",
            project_id=project_id,
            repo_full_name=binding.full_name,
            branch=branch,
            expected_parent_sha=expected_parent_sha,
            target_commit_sha=candidate_sha,
            state=PendingWriteState.PENDING,
        )
        self._pending_ops[idempotency_key] = op

        final_sha = candidate_sha
        if self._transport is not None:
            try:
                status, body = self._transport(
                    "PATCH",
                    f"/repos/{binding.full_name}/git/refs/heads/{branch}",
                    {
                        "sha": candidate_sha,
                        "expected_parent_sha": expected_parent_sha,
                        "force": False,
                        "message": commit_msg,
                        "files": [{"path": f.path, "content": f.content, "sha256": f.sha256} for f in files],
                        "idempotency_key": idempotency_key,
                    },
                )
            except Exception as exc:
                op.state = PendingWriteState.UNKNOWN_OUTCOME
                op.error = f"Transport ambiguity: {exc}"
                raise GitHubUnknownOutcomeError(
                    f"Commit {idempotency_key!r} encountered ambiguous transport error ({exc}). "
                    "Reconcile remote state before retrying."
                ) from exc

            if status in {502, 503, 504} or status == 0:
                op.state = PendingWriteState.UNKNOWN_OUTCOME
                op.error = f"Ambiguous HTTP status {status}"
                raise GitHubUnknownOutcomeError(
                    f"Commit {idempotency_key!r} returned ambiguous HTTP status {status}. "
                    "Reconcile remote state before retrying."
                )
            if status == 409 or status == 422:
                op.state = PendingWriteState.RECONCILED_ABSENT
                op.error = str(body.get("message", "Conflict"))
                raise GitHubConflictError(f"Remote rejected non-force commit: {op.error}")
            if status not in {200, 201}:
                op.state = PendingWriteState.UNKNOWN_OUTCOME
                op.error = f"Unexpected HTTP status {status}: {body}"
                raise GitHubUnknownOutcomeError(f"Unexpected commit response status {status}.")

            if isinstance(body.get("sha"), str) and body["sha"]:
                final_sha = body["sha"]

        self._remote_refs[(binding.full_name, branch)] = final_sha
        op.target_commit_sha = final_sha
        op.remote_ref_sha = final_sha
        op.state = PendingWriteState.APPLIED

        receipt = CommitReceipt(
            commit_sha=final_sha,
            parent_sha=expected_parent_sha,
            repo_full_name=binding.full_name,
            project_id=project_id,
            branch=branch,
            message=commit_msg,
            origin=CommitOrigin.AGO_GENERATED,
            author_login=author_login or self._ago_bot_login,
            files_committed=tuple(f.path for f in files),
            idempotency_key=idempotency_key,
            non_force=True,
            verified_parent_match=True,
        )
        self._commits.append(receipt)
        self._ago_commit_shas[final_sha] = receipt
        return receipt

    def mark_operation_unknown(self, idempotency_key: str, reason: str) -> PendingWriteOperation:
        """Record an ambiguous write outcome so no blind retry can proceed (GIT-004, ACC-98)."""
        op = self._pending_ops.get(idempotency_key)
        if op is None:
            raise GitHubBindingError(f"Unknown idempotency key {idempotency_key!r}.")
        op.state = PendingWriteState.UNKNOWN_OUTCOME
        op.error = reason
        return op

    def reconcile_unknown_write(
        self,
        idempotency_key: str,
        *,
        observed_remote_sha: Optional[str] = None,
    ) -> PendingWriteOperation:
        """Reconcile an UNKNOWN_OUTCOME write by inspecting remote ref state instead of blindly retrying (GIT-004, ACC-98)."""
        op = self._pending_ops.get(idempotency_key)
        if op is None:
            raise GitHubBindingError(f"Unknown idempotency key {idempotency_key!r}.")

        remote_sha = (
            observed_remote_sha
            if observed_remote_sha is not None
            else self.get_remote_ref_sha(op.project_id, op.branch)
        )
        op.remote_ref_sha = remote_sha
        op.reconciled_at = utc_now_iso()

        if remote_sha and op.target_commit_sha and remote_sha == op.target_commit_sha:
            op.state = PendingWriteState.RECONCILED_APPLIED
            op.error = None
        else:
            op.state = PendingWriteState.RECONCILED_ABSENT
        return op

    def verify_ci_for_sha(
        self,
        *,
        project_id: str,
        commit_sha: str,
        observed_check: Optional[dict[str, Any]] = None,
    ) -> CIPipelineReceipt:
        """Verify CI status strictly bound to `commit_sha`; never claim pass for stale or missing SHA (GIT-005, GIT-007)."""
        binding = self.get_binding(project_id)
        expected = commit_sha.strip()
        data = observed_check

        if data is None and self._transport is not None:
            status_code, body = self._transport(
                "GET",
                f"/repos/{binding.full_name}/commits/{expected}/check-runs",
                None,
            )
            if status_code == 200:
                data = body

        if not data:
            return CIPipelineReceipt(
                repo_full_name=binding.full_name,
                project_id=project_id,
                expected_sha=expected,
                observed_sha=None,
                status=CIStatus.NOT_VERIFIED,
                sha_matched=False,
                honestly_unverified=True,
                detail="No CI verification data returned for commit SHA (honestly reported Not verified).",
            )

        observed_sha = str(data.get("head_sha") or data.get("commit_sha") or "").strip() or None
        if observed_sha is None or observed_sha != expected:
            return CIPipelineReceipt(
                run_id=data.get("run_id"),
                repo_full_name=binding.full_name,
                project_id=project_id,
                expected_sha=expected,
                observed_sha=observed_sha,
                status=CIStatus.STALE_SHA,
                sha_matched=False,
                honestly_unverified=True,
                url=data.get("url"),
                detail=(
                    f"CI result SHA {observed_sha!r} does not match expected commit SHA {expected!r}. "
                    "Refusing to report stale CI as passing."
                ),
            )

        raw_status = str(data.get("status", "")).lower()
        passed_count = int(data.get("checks_passed", 0))
        failed_count = int(data.get("checks_failed", 0))
        if raw_status == "success" and failed_count == 0 and passed_count > 0:
            ci_status = CIStatus.SUCCESS
            unverified = False
        elif raw_status in {"failure", "failed"} or failed_count > 0:
            ci_status = CIStatus.FAILURE
            unverified = False
        elif raw_status == "pending":
            ci_status = CIStatus.PENDING
            unverified = True
        elif raw_status == "error":
            ci_status = CIStatus.ERROR
            unverified = True
        else:
            ci_status = CIStatus.NOT_VERIFIED
            unverified = True

        return CIPipelineReceipt(
            run_id=data.get("run_id"),
            repo_full_name=binding.full_name,
            project_id=project_id,
            expected_sha=expected,
            observed_sha=observed_sha,
            status=ci_status,
            sha_matched=True,
            honestly_unverified=unverified,
            checks_passed=passed_count,
            checks_failed=failed_count,
            url=data.get("url"),
            detail=f"Verified CI status {ci_status.value!r} for exact SHA {expected[:10]}.",
        )

    def create_draft_pr(
        self,
        *,
        project_id: str,
        head_branch: str,
        head_sha: str,
        title: str,
        body: str,
        base_branch: Optional[str] = None,
        ci_receipt: Optional[CIPipelineReceipt] = None,
        draft: bool = True,
    ) -> DraftPRReceipt:
        """Create a governed Draft PR; AGO may never open a non-draft PR bypassing human review (GIT-006)."""
        binding = self.get_binding(project_id)
        if not draft and binding.require_draft_pr:
            raise GitHubPolicyViolationError(
                "AGO must create pull requests as Draft PRs awaiting Founder/human review (GIT-006)."
            )
        self._validate_branch_policy(binding, head_branch)
        target_base = (base_branch or binding.default_branch).strip()

        ci_status = ci_receipt.status if ci_receipt is not None else CIStatus.NOT_VERIFIED
        ci_sha_matched = (
            bool(ci_receipt.sha_matched and ci_receipt.expected_sha == head_sha)
            if ci_receipt is not None
            else False
        )

        pr_number = self._pr_counter
        pr_url = f"https://github.com/{binding.full_name}/pull/{pr_number}"

        if self._transport is not None:
            status_code, resp = self._transport(
                "POST",
                f"/repos/{binding.full_name}/pulls",
                {
                    "title": title,
                    "body": body,
                    "head": head_branch,
                    "base": target_base,
                    "draft": True,
                },
            )
            if status_code not in {200, 201}:
                raise GitHubConflictError(f"Failed to create Draft PR (HTTP {status_code}): {resp}")
            if isinstance(resp.get("number"), int):
                pr_number = resp["number"]
            if isinstance(resp.get("html_url"), str) and resp["html_url"]:
                pr_url = resp["html_url"]

        self._pr_counter = max(self._pr_counter + 1, pr_number + 1)

        receipt = DraftPRReceipt(
            pr_number=pr_number,
            repo_full_name=binding.full_name,
            project_id=project_id,
            head_branch=head_branch,
            base_branch=target_base,
            head_sha=head_sha,
            title=title.strip(),
            body=body,
            draft=True,
            state=PRState.DRAFT,
            ci_status=ci_status,
            ci_sha_matched=ci_sha_matched,
            url=pr_url,
            created_by=self._ago_bot_login,
        )
        self._prs.append(receipt)
        return receipt

    def classify_branch_push(
        self,
        *,
        project_id: str,
        branch: str,
        commit_sha: str,
        author_login: str,
        commit_message: str = "",
        parent_sha: Optional[str] = None,
    ) -> ExternalPushClassification:
        """Distinguish AGO-origin commits from human pushes so human edits are never overwritten (GIT-008)."""
        binding = self.get_binding(project_id)
        in_ago_ledger = commit_sha in self._ago_commit_shas
        has_trailer = AGO_COMMIT_TRAILER in commit_message
        is_bot_author = author_login.strip().lower() == self._ago_bot_login.lower()

        if in_ago_ledger or (has_trailer and is_bot_author):
            return ExternalPushClassification(
                repo_full_name=binding.full_name,
                branch=branch,
                commit_sha=commit_sha,
                author_login=author_login,
                origin=CommitOrigin.AGO_GENERATED,
                is_ago_origin=True,
                is_human_push=False,
                reason="Matched AGO commit ledger / signed AGO-Origin trailer.",
            )

        if author_login.strip().lower().endswith("[bot]") and not has_trailer:
            return ExternalPushClassification(
                repo_full_name=binding.full_name,
                branch=branch,
                commit_sha=commit_sha,
                author_login=author_login,
                origin=CommitOrigin.EXTERNAL_CI,
                is_ago_origin=False,
                is_human_push=False,
                supersedes_ago_sha=parent_sha if parent_sha in self._ago_commit_shas else None,
                reason="External bot/CI commit detected.",
            )

        return ExternalPushClassification(
            repo_full_name=binding.full_name,
            branch=branch,
            commit_sha=commit_sha,
            author_login=author_login,
            origin=CommitOrigin.HUMAN_PUSH,
            is_ago_origin=False,
            is_human_push=True,
            supersedes_ago_sha=parent_sha if parent_sha in self._ago_commit_shas else None,
            reason="Commit did not originate from AGO; preserved as human push.",
        )

    def list_commits(self, project_id: Optional[str] = None) -> list[CommitReceipt]:
        """List recorded governed commits."""
        if project_id is None:
            return list(self._commits)
        return [c for c in self._commits if c.project_id == project_id]

    def list_prs(self, project_id: Optional[str] = None) -> list[DraftPRReceipt]:
        """List created Draft PR receipts."""
        if project_id is None:
            return list(self._prs)
        return [p for p in self._prs if p.project_id == project_id]

    def list_pending_operations(self, project_id: Optional[str] = None) -> list[PendingWriteOperation]:
        """List tracked write operations including any UNKNOWN_OUTCOME requiring reconciliation."""
        items = list(self._pending_ops.values())
        if project_id is not None:
            items = [op for op in items if op.project_id == project_id]
        return items
