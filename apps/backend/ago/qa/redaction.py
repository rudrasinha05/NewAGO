"""Bounded private-output redaction for sandbox logs and QA evidence (QA-004, ACC-156)."""

from __future__ import annotations

import re
from typing import Sequence, Tuple

_REDACTION_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("[REDACTED_GITHUB_TOKEN]", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,}\b")),
    ("[REDACTED_GITHUB_PAT]", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b")),
    ("[REDACTED_OPENAI_KEY]", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{16,}\b")),
    ("[REDACTED_ANTHROPIC_KEY]", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}\b")),
    ("[REDACTED_GOOGLE_KEY]", re.compile(r"\bAIza[0-9A-Za-z_-]{25,}\b")),
    ("[REDACTED_GROQ_KEY]", re.compile(r"\bgsk_[A-Za-z0-9]{16,}\b")),
    ("[REDACTED_AWS_KEY]", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    (
        "[REDACTED_PRIVATE_KEY]",
        re.compile(
            r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----.*?-----END (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
            re.DOTALL,
        ),
    ),
    ("[REDACTED_BEARER]", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}\b")),
    ("[REDACTED_DB_URI]", re.compile(r"\bpostgres(?:ql)?://[^\s\"']+")),
)


def redact_and_bound_output(
    raw_text: str,
    *,
    private_host_paths: Sequence[str] = (),
    extra_sensitive_literals: Sequence[str] = (),
    max_bytes: int = 16384,
) -> Tuple[str, int]:
    """Redact credentials, private host paths, and sensitive literals, then bound output size (QA-004, ACC-156).

    Returns `(redacted_text, redactions_count)`.
    """
    if not raw_text:
        return "", 0

    text = raw_text
    redactions = 0

    for host_path in private_host_paths:
        cleaned = host_path.strip()
        if cleaned and cleaned in text:
            occurrences = text.count(cleaned)
            text = text.replace(cleaned, "/workspace")
            redactions += occurrences

    for literal in extra_sensitive_literals:
        cleaned = literal.strip()
        if len(cleaned) >= 6 and cleaned in text:
            occurrences = text.count(cleaned)
            text = text.replace(cleaned, "[REDACTED_CONFIDENTIAL]")
            redactions += occurrences

    for placeholder, pattern in _REDACTION_PATTERNS:
        text, sub_count = pattern.subn(placeholder, text)
        redactions += sub_count

    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) > max_bytes:
        truncated = encoded[:max_bytes].decode("utf-8", errors="ignore")
        text = f"{truncated}\n...[TRUNCATED_TO_{max_bytes}_BYTES]"

    return text, redactions
