"""Release, non-destructive rollback, and commit-linked bug tracking (GIT-009, ACC-147, ACC-148)."""

from __future__ import annotations

import uuid
from typing import Optional

from .models import (
    BugRecord,
    BugStatus,
    GitHubBindingError,
    GitHubPolicyViolationError,
    ReleaseRecord,
    ReleaseState,
    utc_now_iso,
)


class ReleaseAndBugTracker:
    """Tracks governed releases, rollbacks, and bug-to-commit lifecycle links."""

    def __init__(self) -> None:
        self._releases: dict[str, ReleaseRecord] = {}
        self._bugs: dict[str, BugRecord] = {}

    def propose_release(
        self,
        *,
        project_id: str,
        repo_full_name: str,
        tag: str,
        commit_sha: str,
        pr_number: Optional[int] = None,
        rollback_target_sha: Optional[str] = None,
        notes: str = "",
    ) -> ReleaseRecord:
        """Create a proposed release awaiting explicit Founder/human approval."""
        clean_tag = tag.strip()
        if not clean_tag or not commit_sha.strip():
            raise GitHubPolicyViolationError("Release requires a non-empty tag and commit_sha.")
        rec = ReleaseRecord(
            release_id=f"rel-{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            repo_full_name=repo_full_name,
            tag=clean_tag,
            commit_sha=commit_sha.strip(),
            pr_number=pr_number,
            state=ReleaseState.PROPOSED,
            rollback_target_sha=rollback_target_sha,
            notes=notes,
        )
        self._releases[rec.release_id] = rec
        return rec

    def get_release(self, release_id: str) -> ReleaseRecord:
        rec = self._releases.get(release_id)
        if rec is None:
            raise GitHubBindingError(f"Release {release_id!r} not found.")
        return rec

    def approve_release(self, release_id: str, *, approved_by: str) -> ReleaseRecord:
        """Approve a proposed release with explicit human/Founder identity."""
        rec = self.get_release(release_id)
        if rec.state != ReleaseState.PROPOSED:
            raise GitHubPolicyViolationError(f"Cannot approve release in state {rec.state.value!r}.")
        if not approved_by.strip():
            raise GitHubPolicyViolationError("Release approval requires approved_by identity.")
        rec.state = ReleaseState.APPROVED
        rec.approved_by = approved_by.strip()
        return rec

    def mark_deployed(self, release_id: str) -> ReleaseRecord:
        """Mark an approved release as deployed."""
        rec = self.get_release(release_id)
        if rec.state != ReleaseState.APPROVED:
            raise GitHubPolicyViolationError("Only explicitly approved releases may be marked deployed.")
        rec.state = ReleaseState.DEPLOYED
        rec.deployed_at = utc_now_iso()
        return rec

    def rollback_release(
        self,
        release_id: str,
        *,
        target_sha: Optional[str] = None,
        reason: str,
    ) -> ReleaseRecord:
        """Record a non-destructive rollback to a prior verified commit SHA (ACC-147)."""
        rec = self.get_release(release_id)
        resolved_target = (target_sha or rec.rollback_target_sha or "").strip()
        if not resolved_target:
            raise GitHubPolicyViolationError("Rollback requires a target_sha or pre-configured rollback_target_sha.")
        rec.rollback_target_sha = resolved_target
        rec.state = ReleaseState.ROLLED_BACK
        rec.rolled_back_at = utc_now_iso()
        rec.rollback_reason = reason.strip()
        return rec

    def list_releases(self, project_id: Optional[str] = None) -> list[ReleaseRecord]:
        items = list(self._releases.values())
        if project_id is not None:
            items = [r for r in items if r.project_id == project_id]
        return items

    def report_bug(
        self,
        *,
        project_id: str,
        title: str,
        severity: str = "medium",
        linked_commit_sha: Optional[str] = None,
        linked_pr_number: Optional[int] = None,
        diagnosis_summary: str = "",
    ) -> BugRecord:
        """Register a tracked bug linked to a commit or PR (ACC-148)."""
        if not title.strip():
            raise GitHubPolicyViolationError("Bug report requires a non-empty title.")
        bug = BugRecord(
            bug_id=f"bug-{uuid.uuid4().hex[:12]}",
            project_id=project_id,
            title=title.strip(),
            severity=severity.strip().lower() or "medium",
            status=BugStatus.OPEN,
            linked_commit_sha=linked_commit_sha,
            linked_pr_number=linked_pr_number,
            diagnosis_summary=diagnosis_summary,
        )
        self._bugs[bug.bug_id] = bug
        return bug

    def get_bug(self, bug_id: str) -> BugRecord:
        bug = self._bugs.get(bug_id)
        if bug is None:
            raise GitHubBindingError(f"Bug {bug_id!r} not found.")
        return bug

    def update_bug_status(
        self,
        bug_id: str,
        *,
        status: BugStatus,
        fixed_by_commit_sha: Optional[str] = None,
        diagnosis_summary: Optional[str] = None,
    ) -> BugRecord:
        """Update bug lifecycle status and optionally link the verified fix commit SHA."""
        bug = self.get_bug(bug_id)
        bug.status = status
        if fixed_by_commit_sha is not None:
            bug.fixed_by_commit_sha = fixed_by_commit_sha.strip() or None
        if diagnosis_summary is not None:
            bug.diagnosis_summary = diagnosis_summary
        if status in {BugStatus.RESOLVED, BugStatus.CLOSED}:
            bug.resolved_at = utc_now_iso()
        return bug

    def list_bugs(self, project_id: Optional[str] = None) -> list[BugRecord]:
        items = list(self._bugs.values())
        if project_id is not None:
            items = [b for b in items if b.project_id == project_id]
        return items
