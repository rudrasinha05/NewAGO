"""Contract test ensuring apps/web/src/lib/api-client.ts matches FastAPI OpenAPI routes."""

from __future__ import annotations

import re
from pathlib import Path

from ago.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[3]
API_CLIENT_PATH = REPO_ROOT / "apps" / "web" / "src" / "lib" / "api-client.ts"
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def _extract_request_json_calls(source: str) -> list[tuple[int, str, str]]:
    """Extract (line_no, http_method, raw_path) for every requestJson(...) call."""
    calls: list[tuple[int, str, str]] = []
    pos = 0
    while True:
        idx = source.find("requestJson", pos)
        if idx == -1:
            break
        pos = idx + len("requestJson")

        # Skip the method definition itself: `async requestJson<T>(...)`
        prefix = source[max(0, idx - 8) : idx].strip()
        if prefix.endswith("async"):
            continue

        i = pos
        while i < len(source) and source[i].isspace():
            i += 1

        # Skip optional TypeScript generic type parameter `<...>` (handling nesting).
        if i < len(source) and source[i] == "<":
            depth = 0
            while i < len(source):
                if source[i] == "<":
                    depth += 1
                elif source[i] == ">":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1

        while i < len(source) and source[i].isspace():
            i += 1

        if i >= len(source) or source[i] != "(":
            continue
        i += 1
        while i < len(source) and source[i].isspace():
            i += 1

        if i >= len(source) or source[i] not in ("'", '"', "`"):
            continue

        quote = source[i]
        end = source.find(quote, i + 1)
        if end == -1:
            continue
        raw_path = source[i + 1 : end]

        # Inspect nearby options object for an explicit HTTP method.
        snippet = source[end : end + 120]
        method_match = re.search(r"method:\s*['\"]([A-Z]+)['\"]", snippet)
        method = method_match.group(1) if method_match else "GET"

        line_no = source.count("\n", 0, idx) + 1
        calls.append((line_no, method, raw_path))

    return calls


def _normalize_client_path(raw_path: str) -> str:
    """Strip query strings and replace TS `${...}` placeholders with `{PARAM}`."""
    path = re.sub(r"\$\{query\}.*$", "", raw_path)
    path = path.split("?", 1)[0]
    return re.sub(r"\$\{[^}]+\}", "{PARAM}", path)


def _openapi_path_regex(openapi_path: str) -> re.Pattern[str]:
    """Compile an OpenAPI path template into a regex matching normalized client paths."""
    escaped = re.escape(openapi_path)
    escaped = re.sub(r"\\\{[^}]+\\\}", r"\\{PARAM\\}", escaped)
    return re.compile(f"^{escaped}$")


def test_api_client_routes_match_fastapi_openapi() -> None:
    assert API_CLIENT_PATH.exists(), f"Missing {API_CLIENT_PATH}"

    app = create_app()
    openapi_paths = app.openapi()["paths"]
    compiled_paths = [(path, _openapi_path_regex(path)) for path in openapi_paths]

    source = API_CLIENT_PATH.read_text(encoding="utf-8")
    calls = _extract_request_json_calls(source)
    assert len(calls) > 0, "Expected at least one requestJson(...) call in api-client.ts"

    path_mismatches: list[str] = []
    method_mismatches: list[str] = []

    for line_no, method, raw_path in calls:
        normalized = _normalize_client_path(raw_path)
        matched_openapi = next(
            (openapi_path for openapi_path, pattern in compiled_paths if pattern.match(normalized)),
            None,
        )
        if matched_openapi is None:
            path_mismatches.append(f"L{line_no}: {method} {raw_path} (normalized: {normalized})")
            continue

        allowed_methods = {
            m.upper()
            for m in openapi_paths[matched_openapi].keys()
            if m.lower() in HTTP_METHODS
        }
        if method not in allowed_methods:
            method_mismatches.append(
                f"L{line_no}: {method} {raw_path} -> {matched_openapi} allows {sorted(allowed_methods)}"
            )

    assert not path_mismatches, (
        f"Found {len(path_mismatches)} path mismatches in api-client.ts:\n"
        + "\n".join(path_mismatches)
    )
    assert not method_mismatches, (
        f"Found {len(method_mismatches)} HTTP method mismatches in api-client.ts:\n"
        + "\n".join(method_mismatches)
    )
