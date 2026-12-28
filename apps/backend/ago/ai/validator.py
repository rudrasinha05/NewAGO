"""Markdown fence unwrapping, JSON-schema code definition, and static code validator (AI-005, AI-006)."""

from __future__ import annotations

import ast
import hashlib
import json
import posixpath
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .models import (
    CandidateFile,
    CodeCandidateBundle,
    SelfModificationForbiddenError,
    StaticValidationReport,
    ValidationIssue,
    enforce_no_self_modification,
    sha256_text,
)

CODE_CANDIDATE_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "entry_module", "test_command", "files"],
    "properties": {
        "summary": {"type": "string", "minLength": 3},
        "entry_module": {"type": "string", "minLength": 1},
        "test_command": {"type": "string", "minLength": 5},
        "files": {
            "type": "array",
            "minItems": 2,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["path", "content", "kind"],
                "properties": {
                    "path": {"type": "string", "minLength": 3},
                    "content": {"type": "string", "minLength": 1},
                    "kind": {"type": "string", "enum": ["source", "test", "doc"]},
                },
            },
        },
    },
}

DEFAULT_ALLOWED_PREFIXES: Tuple[str, ...] = ("src/", "app/", "tests/", "docs/", "README.md")
DISALLOWED_EXTENSIONS: Tuple[str, ...] = (
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".bin",
    ".pyc",
    ".pyo",
    ".class",
    ".jar",
    ".whl",
    ".tar",
    ".gz",
    ".zip",
)

SECRET_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github_fine_grained_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("openai_api_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("anthropic_api_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("groq_api_key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_pem", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
)

_SINGLE_FENCE_RE = re.compile(
    r"^\s*```(?:json|JSON|python|py|javascript|ts)?\s*\r?\n(.*?)\r?\n```\s*$",
    re.DOTALL,
)


def unwrap_markdown_fence(raw_text: str) -> Tuple[str, bool]:
    """Unwrap at most ONE outer markdown code fence before JSON parsing (AI-005).

    Preserves inner code fences inside JSON string literals untouched.
    Returns `(unwrapped_text, was_unwrapped)`.
    """
    if not raw_text:
        return "", False
    match = _SINGLE_FENCE_RE.match(raw_text)
    if match:
        return match.group(1).strip(), True
    return raw_text.strip(), False


def parse_code_candidate_json(raw_text: str) -> Tuple[Optional[CodeCandidateBundle], bool, Optional[str]]:
    """Unwrap outer markdown fence if present and parse candidate JSON into `CodeCandidateBundle`."""
    cleaned, was_unwrapped = unwrap_markdown_fence(raw_text)
    if not cleaned:
        return None, was_unwrapped, "Empty model response."
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return None, was_unwrapped, f"Invalid JSON response: {exc}"

    if not isinstance(payload, dict):
        return None, was_unwrapped, "Top-level JSON payload must be an object."

    try:
        bundle = CodeCandidateBundle.model_validate(payload)
    except Exception as exc:  # noqa: BLE001
        return None, was_unwrapped, f"Candidate JSON schema validation failed: {exc}"
    return bundle, was_unwrapped, None


def _compute_group_digest(pairs: Sequence[Tuple[str, str]]) -> str:
    """Compute a deterministic tree SHA-256 over sorted `(path, file_sha256)` pairs."""
    hasher = hashlib.sha256()
    for path, digest in sorted(pairs, key=lambda item: item[0]):
        hasher.update(f"{path}:{digest}\n".encode("utf-8"))
    return hasher.hexdigest()


def _is_path_safe_and_allowed(
    raw_path: str,
    allowed_prefixes: Sequence[str],
) -> Optional[str]:
    """Validate relative POSIX path safety and allowlist compliance (AI-006)."""
    if not raw_path or raw_path.strip() != raw_path:
        return "Path must be non-empty without leading/trailing whitespace."
    if "\\" in raw_path:
        return "Backslashes are forbidden; use relative POSIX paths."
    if raw_path.startswith("/") or raw_path.startswith("~") or ":" in raw_path:
        return "Absolute or drive-qualified paths are forbidden."
    if "\x00" in raw_path:
        return "Null byte in path is forbidden."

    parts = raw_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return "Path traversal ('..'), empty segments, or '.' segments are forbidden."
    if any(part.startswith(".git") or part == ".env" or part.startswith(".env.") for part in parts):
        return "Writing to .git or .env files is forbidden."

    normalized = posixpath.normpath(raw_path)
    lowered = normalized.lower()
    for ext in DISALLOWED_EXTENSIONS:
        if lowered.endswith(ext):
            return f"Binary or compiled file extension '{ext}' is forbidden."

    if not any(
        normalized == prefix.rstrip("/") or normalized.startswith(prefix)
        for prefix in allowed_prefixes
    ):
        return f"Path '{raw_path}' is outside allowed prefixes {list(allowed_prefixes)}."
    return None


def _inspect_python_ast(
    file_obj: CandidateFile,
    required_symbols: Optional[Dict[str, Sequence[str]]] = None,
) -> Tuple[List[ValidationIssue], int]:
    """Parse Python syntax, count real `test_*` functions/methods, and check required API shape."""
    issues: List[ValidationIssue] = []
    test_fn_count = 0
    try:
        tree = ast.parse(file_obj.content, filename=file_obj.path)
    except SyntaxError as exc:
        issues.append(
            ValidationIssue(
                code="syntax_error",
                path=file_obj.path,
                message=f"Python SyntaxError at line {exc.lineno}: {exc.msg}",
            )
        )
        return issues, 0

    defined_names: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined_names.add(node.name)
            if node.name.startswith("test_"):
                test_fn_count += 1
        elif isinstance(node, ast.ClassDef):
            defined_names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    defined_names.add(target.id)

    if required_symbols and file_obj.path in required_symbols:
        for sym in required_symbols[file_obj.path]:
            if sym not in defined_names:
                issues.append(
                    ValidationIssue(
                        code="api_shape_mismatch",
                        path=file_obj.path,
                        message=f"Required exported symbol '{sym}' missing from '{file_obj.path}'.",
                    )
                )
    return issues, test_fn_count


def scan_text_for_secrets(text: str) -> List[str]:
    """Scan candidate text for hardcoded credentials or private keys (AI-006, ACC-10)."""
    hits: List[str] = []
    for label, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            hits.append(label)
    return hits


def validate_code_candidate(
    bundle: CodeCandidateBundle,
    *,
    allowed_prefixes: Sequence[str] = DEFAULT_ALLOWED_PREFIXES,
    forbid_touching_paths: Sequence[str] = (),
    locked_test_digests: Optional[Dict[str, str]] = None,
    required_api_symbols: Optional[Dict[str, Sequence[str]]] = None,
    require_docs: bool = True,
    max_files: int = 32,
    max_file_bytes: int = 131072,
    max_total_bytes: int = 524288,
) -> StaticValidationReport:
    """Validate path allowlists, content limits, syntax, secrets, hashes, and API shape before staging (AI-006).

    Also supports:
    - `forbid_touching_paths`: PROJ-016 rule preventing new modules from overwriting integrated files.
    - `locked_test_digests`: QA-005 / ACC-97 rule preventing source-only repairs from modifying original tests.
    """
    issues: List[ValidationIssue] = []

    try:
        enforce_no_self_modification(paths=[f.path for f in bundle.files])
    except SelfModificationForbiddenError as exc:
        issues.append(ValidationIssue(code="self_modification_forbidden", message=str(exc)))

    if not bundle.files:
        issues.append(ValidationIssue(code="empty_bundle", message="Candidate contains zero files."))
        return StaticValidationReport(valid=False, issues=issues)

    if len(bundle.files) > max_files:
        issues.append(
            ValidationIssue(
                code="too_many_files",
                message=f"Candidate file count {len(bundle.files)} exceeds limit {max_files}.",
            )
        )

    forbidden_set = {p.strip() for p in forbid_touching_paths if p.strip()}
    seen_paths: Set[str] = set()
    file_digests: Dict[str, str] = {}
    source_pairs: List[Tuple[str, str]] = []
    test_pairs: List[Tuple[str, str]] = []
    all_pairs: List[Tuple[str, str]] = []

    source_count = 0
    test_count = 0
    doc_count = 0
    discovered_tests = 0
    total_bytes = 0

    for item in bundle.files:
        if item.path in seen_paths:
            issues.append(
                ValidationIssue(
                    code="duplicate_path",
                    path=item.path,
                    message=f"Duplicate file path '{item.path}' in candidate bundle.",
                )
            )
            continue
        seen_paths.add(item.path)

        path_err = _is_path_safe_and_allowed(item.path, allowed_prefixes)
        if path_err:
            issues.append(ValidationIssue(code="path_not_allowed", path=item.path, message=path_err))

        if item.path in forbidden_set:
            issues.append(
                ValidationIssue(
                    code="protected_path_overwrite",
                    path=item.path,
                    message=f"Path '{item.path}' is already integrated/protected and cannot be rewritten.",
                )
            )

        if "\x00" in item.content:
            issues.append(
                ValidationIssue(
                    code="binary_content_forbidden",
                    path=item.path,
                    message="Null bytes detected in text file content.",
                )
            )

        encoded_len = len(item.content.encode("utf-8"))
        total_bytes += encoded_len
        if encoded_len == 0:
            issues.append(
                ValidationIssue(code="empty_file", path=item.path, message="File content must not be empty.")
            )
        elif encoded_len > max_file_bytes:
            issues.append(
                ValidationIssue(
                    code="file_size_exceeded",
                    path=item.path,
                    message=f"File size {encoded_len} bytes exceeds max {max_file_bytes} bytes.",
                )
            )

        secret_hits = scan_text_for_secrets(item.content)
        if secret_hits:
            issues.append(
                ValidationIssue(
                    code="secret_detected",
                    path=item.path,
                    message=f"Potential hardcoded secret(s) detected: {', '.join(secret_hits)}.",
                )
            )

        digest = sha256_text(item.content)
        file_digests[item.path] = digest
        all_pairs.append((item.path, digest))

        is_test_path = item.kind == "test" or item.path.startswith("tests/")
        is_doc_path = item.kind == "doc" or item.path.startswith("docs/") or item.path.endswith(".md")

        if is_test_path:
            test_count += 1
            test_pairs.append((item.path, digest))
        elif is_doc_path:
            doc_count += 1
        else:
            source_count += 1
            source_pairs.append((item.path, digest))

        if item.path.endswith(".py"):
            ast_issues, fn_count = _inspect_python_ast(item, required_api_symbols)
            issues.extend(ast_issues)
            if is_test_path:
                discovered_tests += fn_count
        elif item.path.endswith(".json"):
            try:
                json.loads(item.content)
            except json.JSONDecodeError as exc:
                issues.append(
                    ValidationIssue(
                        code="json_syntax_error",
                        path=item.path,
                        message=f"Invalid JSON syntax: {exc}",
                    )
                )

    if total_bytes > max_total_bytes:
        issues.append(
            ValidationIssue(
                code="bundle_size_exceeded",
                message=f"Total bundle size {total_bytes} bytes exceeds limit {max_total_bytes} bytes.",
            )
        )

    if source_count == 0:
        issues.append(
            ValidationIssue(
                code="missing_source_files",
                message="Candidate must include at least one source file (AI-005).",
            )
        )
    if test_count == 0:
        issues.append(
            ValidationIssue(
                code="missing_test_files",
                message="Candidate must include at least one test file (AI-005, QA-003).",
            )
        )
    elif discovered_tests == 0:
        issues.append(
            ValidationIssue(
                code="zero_test_cases",
                message="Test files define zero 'test_*' functions; zero-test candidates cannot pass (QA-003).",
            )
        )

    if require_docs and doc_count == 0:
        issues.append(
            ValidationIssue(
                code="missing_docs",
                message="Candidate must include at least one documentation file (.md or kind='doc') (AI-005).",
            )
        )

    if required_api_symbols:
        for req_path in required_api_symbols:
            if req_path not in file_digests:
                issues.append(
                    ValidationIssue(
                        code="missing_required_file",
                        path=req_path,
                        message=f"Required API module '{req_path}' was not produced.",
                    )
                )

    if locked_test_digests is not None:
        for orig_path, orig_digest in locked_test_digests.items():
            current_digest = file_digests.get(orig_path)
            if current_digest != orig_digest:
                issues.append(
                    ValidationIssue(
                        code="test_rewrite_forbidden",
                        path=orig_path,
                        message=(
                            f"QA-005 / ACC-97 violation: Repair modified or removed locked test file '{orig_path}'."
                        ),
                    )
                )
        extra_tests = [p for p, _ in test_pairs if p not in locked_test_digests]
        if extra_tests:
            issues.append(
                ValidationIssue(
                    code="test_rewrite_forbidden",
                    path=extra_tests[0],
                    message=(
                        f"QA-005 / ACC-97 violation: Source-only repair cannot add replacement test files {extra_tests}."
                    ),
                )
            )

    return StaticValidationReport(
        valid=len(issues) == 0,
        issues=issues,
        source_file_count=source_count,
        test_file_count=test_count,
        doc_file_count=doc_count,
        discovered_test_functions=discovered_tests,
        total_bytes=total_bytes,
        file_digests=file_digests,
        source_digest=_compute_group_digest(source_pairs),
        test_digest=_compute_group_digest(test_pairs),
        bundle_digest=_compute_group_digest(all_pairs),
    )
