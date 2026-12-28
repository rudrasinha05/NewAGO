"""Separate candidate staging area and isolated non-root Docker sandbox runner (QA-001..004)."""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple
from uuid import uuid4

from .models import (
    QAVerdict,
    SandboxExecutionReceipt,
    SandboxFailureCategory,
    SandboxSecurityProfile,
    StagedCandidateManifest,
    StagedFileSpec,
    sha256_str,
)
from .redaction import redact_and_bound_output


@dataclass
class CommandResult:
    """Result from executing a subprocess command."""

    returncode: Optional[int]
    stdout: str
    stderr: str
    timed_out: bool = False


CommandExecutorCallable = Callable[[Sequence[str], float], CommandResult]


def default_command_executor(argv: Sequence[str], timeout_seconds: float) -> CommandResult:
    """Execute a command argv without a shell (`shell=False`) and enforce a hard wall-clock timeout."""
    try:
        completed = subprocess.run(  # noqa: S603
            list(argv),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        return CommandResult(
            returncode=completed.returncode,
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
            timed_out=False,
        )
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return CommandResult(returncode=None, stdout=out, stderr=err, timed_out=True)
    except FileNotFoundError as exc:
        return CommandResult(returncode=127, stdout="", stderr=f"Executable not found: {exc}", timed_out=False)
    except OSError as exc:
        return CommandResult(returncode=126, stdout="", stderr=f"OS execution error: {exc}", timed_out=False)


def _group_digest(digests: Dict[str, str]) -> str:
    hasher = hashlib.sha256()
    for path in sorted(digests):
        hasher.update(f"{path}:{digests[path]}\n".encode("utf-8"))
    return hasher.hexdigest()


class CandidateStagingArea:
    """Stage candidate code in an isolated ephemeral directory without touching trusted source (QA-001)."""

    def __init__(self, base_staging_dir: Optional[str] = None) -> None:
        root = base_staging_dir or os.path.join(tempfile.gettempdir(), "ago_qa_staging")
        self._base_dir = Path(root).resolve()
        self._base_dir.mkdir(parents=True, exist_ok=True)

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    def stage_files(self, files: Sequence[StagedFileSpec]) -> StagedCandidateManifest:
        """Write candidate files into a fresh isolated directory readable by container UID 65534."""
        if not files:
            raise ValueError("Cannot stage an empty candidate file set.")

        staging_id = str(uuid4())
        stage_root = (self._base_dir / f"stage_{staging_id}").resolve()
        stage_root.mkdir(parents=True, exist_ok=False)
        os.chmod(stage_root, 0o755)

        file_digests: Dict[str, str] = {}
        source_digests: Dict[str, str] = {}
        test_digests: Dict[str, str] = {}

        try:
            for spec in files:
                raw = spec.path.strip()
                if not raw or "\\" in raw or raw.startswith("/") or ":" in raw:
                    raise ValueError(f"Unsafe staging path '{spec.path}'.")
                parts = raw.split("/")
                if any(part in ("", ".", "..") for part in parts):
                    raise ValueError(f"Path traversal forbidden in staging path '{spec.path}'.")

                norm_rel = posixpath.normpath(raw)
                dest = (stage_root / norm_rel).resolve()
                if stage_root not in dest.parents:
                    raise ValueError(f"Staging path '{spec.path}' escapes staging root.")

                dest.parent.mkdir(parents=True, exist_ok=True)
                curr_parent = dest.parent
                while curr_parent != stage_root and stage_root in curr_parent.parents:
                    os.chmod(curr_parent, 0o755)
                    curr_parent = curr_parent.parent

                dest.write_text(spec.content, encoding="utf-8")
                os.chmod(dest, 0o644)

                digest = sha256_str(spec.content)
                file_digests[norm_rel] = digest
                if spec.kind == "test" or norm_rel.startswith("tests/"):
                    test_digests[norm_rel] = digest
                elif spec.kind == "source":
                    source_digests[norm_rel] = digest
        except Exception:
            shutil.rmtree(stage_root, ignore_errors=True)
            raise

        return StagedCandidateManifest(
            staging_id=staging_id,
            staging_dir=str(stage_root),
            file_digests=file_digests,
            source_file_digests=source_digests,
            test_file_digests=test_digests,
            source_digest=_group_digest(source_digests),
            test_digest=_group_digest(test_digests),
            bundle_digest=_group_digest(file_digests),
        )

    def cleanup(self, manifest: StagedCandidateManifest) -> None:
        """Remove an ephemeral candidate staging directory after test execution."""
        target = Path(manifest.staging_dir).resolve()
        if self._base_dir in target.parents and target.exists():
            shutil.rmtree(target, ignore_errors=True)


_UNITTEST_RAN_RE = re.compile(r"Ran\s+(\d+)\s+tests?\s+in\s+[0-9.]+s")
_UNITTEST_FAIL_DETAIL_RE = re.compile(r"FAILED\s*\(([^)]+)\)")
_PYTEST_SUMMARY_RE = re.compile(r"(\d+)\s+(passed|failed|error|errors)")


def _parse_test_counts(combined_output: str) -> Tuple[int, int, int, int]:
    """Extract `(tests_ran, tests_passed, tests_failed, tests_errored)` from unittest or pytest output."""
    unittest_match = _UNITTEST_RAN_RE.search(combined_output)
    if unittest_match:
        ran = int(unittest_match.group(1))
        failed = 0
        errored = 0
        fail_detail = _UNITTEST_FAIL_DETAIL_RE.search(combined_output)
        if fail_detail:
            for token in fail_detail.group(1).split(","):
                tok = token.strip()
                if tok.startswith("failures="):
                    failed = int(tok.split("=", 1)[1])
                elif tok.startswith("errors="):
                    errored = int(tok.split("=", 1)[1])
        passed = max(0, ran - failed - errored)
        return ran, passed, failed, errored

    pytest_hits = _PYTEST_SUMMARY_RE.findall(combined_output)
    if pytest_hits:
        passed = sum(int(n) for n, kind in pytest_hits if kind == "passed")
        failed = sum(int(n) for n, kind in pytest_hits if kind == "failed")
        errored = sum(int(n) for n, kind in pytest_hits if kind in ("error", "errors"))
        return passed + failed + errored, passed, failed, errored

    return 0, 0, 0, 0


def _classify_failure_output(combined_output: str) -> SandboxFailureCategory:
    if "SyntaxError" in combined_output or "IndentationError" in combined_output:
        return SandboxFailureCategory.SYNTAX_ERROR
    if "ModuleNotFoundError" in combined_output or "ImportError" in combined_output:
        return SandboxFailureCategory.IMPORT_ERROR
    if (
        "Read-only file system" in combined_output
        or "Network is unreachable" in combined_output
        or "Temporary failure in name resolution" in combined_output
        or "PermissionError" in combined_output
    ):
        return SandboxFailureCategory.NETWORK_OR_FS_BLOCKED
    if "AssertionError" in combined_output or "FAILED (failures=" in combined_output:
        return SandboxFailureCategory.ASSERTION_FAILURE
    return SandboxFailureCategory.RUNTIME_ERROR


class DockerSandboxRunner:
    """Isolated non-root, no-network, read-only, resource-capped Docker test runner (QA-002..004)."""

    def __init__(
        self,
        *,
        staging_area: Optional[CandidateStagingArea] = None,
        profile: Optional[SandboxSecurityProfile] = None,
        executor: Optional[CommandExecutorCallable] = None,
    ) -> None:
        self._staging = staging_area or CandidateStagingArea()
        self._profile = profile or SandboxSecurityProfile()
        self._executor: CommandExecutorCallable = executor or default_command_executor
        self._history: List[SandboxExecutionReceipt] = []

    @property
    def profile(self) -> SandboxSecurityProfile:
        return self._profile

    def list_runs(self, project_id: Optional[str] = None) -> List[SandboxExecutionReceipt]:
        if project_id is None:
            return list(self._history)
        return [r for r in self._history if r.project_id == project_id]

    def get_run(self, run_id: str) -> Optional[SandboxExecutionReceipt]:
        for run in self._history:
            if run.run_id == run_id:
                return run
        return None

    def check_docker_available(self) -> Tuple[bool, str]:
        """Inspect whether Docker CLI and daemon are genuinely reachable."""
        res = self._executor(["docker", "info", "--format", "{{.ServerVersion}}"], 5.0)
        if res.timed_out:
            return False, "Docker daemon info probe timed out."
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip()[:240]
            return False, detail or "Docker daemon unavailable."
        return True, f"Docker daemon active (server {res.stdout.strip()})."

    def build_docker_command(
        self,
        container_name: str,
        staging_dir: str,
        profile: SandboxSecurityProfile,
        test_argv: Optional[Sequence[str]] = None,
    ) -> List[str]:
        """Build the hardened `docker run` argv satisfying QA-002."""
        inner_cmd = list(
            test_argv
            or ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test*.py", "-v"]
        )
        return [
            "docker",
            "run",
            "--rm",
            "--name",
            container_name,
            "--network",
            profile.network_mode,
            "--read-only",
            "--user",
            f"{profile.non_root_uid}:{profile.non_root_gid}",
            "--memory",
            profile.memory_limit,
            "--memory-swap",
            profile.memory_limit,
            "--cpus",
            profile.cpu_limit,
            "--pids-limit",
            str(profile.pids_limit),
            "--security-opt",
            "no-new-privileges",
            "--cap-drop",
            "ALL",
            "--tmpfs",
            f"/tmp:rw,noexec,nosuid,size={profile.tmpfs_size}",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "HOME=/tmp",
            "-e",
            "PYTHONPATH=/workspace:/workspace/src",
            "-v",
            f"{staging_dir}:/workspace:ro",
            "-w",
            "/workspace",
            profile.docker_image,
            *inner_cmd,
        ]

    def run_candidate_tests(
        self,
        *,
        project_id: str,
        files: Sequence[StagedFileSpec],
        tenant_id: str = "default-tenant",
        stage_name: str = "implementation",
        module_id: Optional[str] = None,
        attempt_number: int = 1,
        profile_override: Optional[SandboxSecurityProfile] = None,
        test_argv: Optional[Sequence[str]] = None,
        sensitive_literals: Sequence[str] = (),
        cleanup_staging: bool = True,
    ) -> SandboxExecutionReceipt:
        """Stage candidate separately and execute tests inside the hardened Docker sandbox.

        Enforces QA-003: zero tests, timeouts, interrupted runs, or missing Docker NEVER count as passed.
        """
        active_profile = profile_override or self._profile
        run_id = str(uuid4())
        container_name = f"ago-qa-{run_id[:12]}"

        try:
            manifest = self._staging.stage_files(files)
        except Exception as exc:  # noqa: BLE001
            red_err, red_cnt = redact_and_bound_output(
                str(exc), extra_sensitive_literals=sensitive_literals
            )
            receipt = SandboxExecutionReceipt(
                run_id=run_id,
                tenant_id=tenant_id,
                project_id=project_id,
                stage_name=stage_name,
                module_id=module_id,
                attempt_number=attempt_number,
                passed=False,
                verdict=QAVerdict.FAIL,
                failure_category=SandboxFailureCategory.STAGING_ERROR,
                security_profile=active_profile,
                source_digest="",
                test_digest="",
                bundle_digest="",
                redacted_stderr=red_err,
                redactions_applied=red_cnt,
            )
            self._history.append(receipt)
            return receipt

        try:
            docker_ok, docker_msg = self.check_docker_available()
            cmd = self.build_docker_command(container_name, manifest.staging_dir, active_profile, test_argv)
            display_cmd = [
                arg.replace(manifest.staging_dir, "<STAGED_DIR>") for arg in cmd
            ]

            if not docker_ok:
                red_err, red_cnt = redact_and_bound_output(
                    docker_msg,
                    private_host_paths=[manifest.staging_dir],
                    extra_sensitive_literals=sensitive_literals,
                )
                receipt = SandboxExecutionReceipt(
                    run_id=run_id,
                    tenant_id=tenant_id,
                    project_id=project_id,
                    stage_name=stage_name,
                    module_id=module_id,
                    attempt_number=attempt_number,
                    passed=False,
                    verdict=QAVerdict.FAIL,
                    failure_category=SandboxFailureCategory.DOCKER_UNAVAILABLE,
                    docker_command=display_cmd,
                    security_profile=active_profile,
                    source_digest=manifest.source_digest,
                    test_digest=manifest.test_digest,
                    bundle_digest=manifest.bundle_digest,
                    redacted_stderr=red_err,
                    redactions_applied=red_cnt,
                )
                self._history.append(receipt)
                return receipt

            started = time.perf_counter()
            result = self._executor(cmd, active_profile.timeout_seconds)
            duration_ms = round((time.perf_counter() - started) * 1000.0, 3)

            if result.timed_out:
                self._executor(["docker", "kill", container_name], 5.0)

            red_out, cnt_out = redact_and_bound_output(
                result.stdout,
                private_host_paths=[manifest.staging_dir],
                extra_sensitive_literals=sensitive_literals,
            )
            red_err, cnt_err = redact_and_bound_output(
                result.stderr,
                private_host_paths=[manifest.staging_dir],
                extra_sensitive_literals=sensitive_literals,
            )
            combined = f"{red_out}\n{red_err}"
            ran, passed_cnt, failed_cnt, err_cnt = _parse_test_counts(combined)

            if result.timed_out:
                passed = False
                category = SandboxFailureCategory.TIMEOUT
            elif result.returncode is None or result.returncode < 0 or result.returncode in (130, 137, 143):
                passed = False
                category = SandboxFailureCategory.INTERRUPTED
            elif ran <= 0:
                passed = False
                category = SandboxFailureCategory.ZERO_TESTS
            elif result.returncode != 0 or failed_cnt > 0 or err_cnt > 0:
                passed = False
                category = _classify_failure_output(combined)
            else:
                passed = True
                category = SandboxFailureCategory.NONE

            receipt = SandboxExecutionReceipt(
                run_id=run_id,
                tenant_id=tenant_id,
                project_id=project_id,
                stage_name=stage_name,
                module_id=module_id,
                attempt_number=attempt_number,
                passed=passed,
                verdict=QAVerdict.PASS if passed else QAVerdict.FAIL,
                failure_category=category,
                tests_ran=ran,
                tests_passed=passed_cnt if not passed else ran,
                tests_failed=failed_cnt,
                tests_errored=err_cnt,
                exit_code=result.returncode,
                timed_out=result.timed_out,
                duration_ms=duration_ms,
                docker_command=display_cmd,
                security_profile=active_profile,
                source_digest=manifest.source_digest,
                test_digest=manifest.test_digest,
                bundle_digest=manifest.bundle_digest,
                redacted_stdout=red_out,
                redacted_stderr=red_err,
                redactions_applied=cnt_out + cnt_err,
            )
            self._history.append(receipt)
            return receipt
        finally:
            if cleanup_staging:
                self._staging.cleanup(manifest)
