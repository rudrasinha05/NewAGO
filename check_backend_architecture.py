#!/usr/bin/env python3
"""AGO Automated Backend & Monorepo Architecture Gate (S01, S03, S04, S05, S07, S14, S29, ACC-14).

Enforces:
1. Layer dependency direction & forbidden external/cross-layer imports (`architecture_policy.json`).
2. Module-level & package-level circular dependency prohibition (`S14 A14.02`).
3. DDD bounded context DAG isolation & S29 Corporate Constitution supremacy runtime proofs (`A03.06`, `A29.08`).
4. Checksum-verified ordered SQL migrations 001..012, 31-table coverage & zero seed inserts (`S07 A07.02`, `LOC-003`).
5. Monorepo `/services` extraction contracts and `/packages` decoupling from `/apps` (`S04 A04.04..04.07`).
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
POLICY_PATH = REPO_ROOT / "architecture_policy.json"
BACKEND_ROOT = REPO_ROOT / "apps" / "backend"
AGO_PKG_ROOT = BACKEND_ROOT / "ago"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _module_name_for_path(py_path: Path) -> str:
    rel = py_path.relative_to(BACKEND_ROOT).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _top_ago_package(mod_name: str) -> str:
    parts = mod_name.split(".")
    if parts[0] != "ago":
        return parts[0]
    if len(parts) == 1:
        return "ago"
    return f"ago.{parts[1]}"


def _resolve_relative_import(current_mod: str, is_package_init: bool, level: int, target: str | None) -> str:
    parts = current_mod.split(".")
    base = parts if is_package_init else parts[:-1]
    ascend = max(0, level - 1)
    anchor = base[: len(base) - ascend] if ascend <= len(base) else []
    if target:
        return ".".join([*anchor, target])
    return ".".join(anchor)


def _extract_imports(py_path: Path, current_mod: str) -> list[tuple[int, str]]:
    is_pkg_init = py_path.name == "__init__.py"
    source = py_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_path))
    imports: list[tuple[int, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                base_mod = _resolve_relative_import(current_mod, is_pkg_init, node.level, node.module)
                if node.module is None:
                    for alias in node.names:
                        if alias.name != "*":
                            imports.append((node.lineno, f"{base_mod}.{alias.name}".strip(".")))
                else:
                    imports.append((node.lineno, base_mod))
            elif node.module:
                imports.append((node.lineno, node.module))
    return imports


def _find_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
    visited: set[str] = set()
    on_stack: set[str] = set()
    stack: list[str] = []
    cycles: list[list[str]] = []
    seen_cycle_keys: set[tuple[str, ...]] = set()

    def dfs(node: str) -> None:
        visited.add(node)
        on_stack.add(node)
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            if nxt == node:
                continue
            if nxt not in visited:
                dfs(nxt)
            elif nxt in on_stack:
                idx = stack.index(nxt)
                cyc = [*stack[idx:], nxt]
                canon = tuple(sorted(cyc[:-1]))
                if canon not in seen_cycle_keys:
                    seen_cycle_keys.add(canon)
                    cycles.append(cyc)
        stack.pop()
        on_stack.remove(node)

    for n in sorted(graph.keys()):
        if n not in visited:
            dfs(n)
    return cycles


def check_reviewed_exceptions(policy: dict[str, Any], violations: list[str]) -> set[tuple[str, str]]:
    today = dt.date.today().isoformat()
    exempt_edges: set[tuple[str, str]] = set()
    for exc in policy.get("reviewed_exceptions", []):
        exc_id = exc.get("id", "<missing-id>")
        for req_key in ("id", "from", "to", "approved_by", "rationale", "expires_on"):
            if not str(exc.get(req_key, "")).strip():
                violations.append(f"[S14 A14.06] Exception {exc_id} missing required field {req_key!r}.")
        expires_on = str(exc.get("expires_on", ""))
        if expires_on and expires_on < today:
            violations.append(f"[S14 A14.06] Exception {exc_id} expired on {expires_on}.")
        else:
            exempt_edges.add((str(exc.get("from")), str(exc.get("to"))))
    return exempt_edges


def check_backend_layers_and_cycles(
    policy: dict[str, Any],
    exempt_edges: set[tuple[str, str]],
    violations: list[str],
) -> dict[str, Any]:
    pkg_to_layer: dict[str, tuple[str, dict[str, Any]]] = {}
    for layer_name, spec in policy["layers"].items():
        for pkg in spec["packages"]:
            pkg_to_layer[pkg] = (layer_name, spec)

    forbidden_edges: dict[tuple[str, str], str] = {
        (rule["from"], rule["to"]): rule["reason"]
        for rule in policy.get("module_dependency_rules", {}).get("forbidden_edges", [])
    }

    py_files = sorted(AGO_PKG_ROOT.rglob("*.py"))
    known_modules = {_module_name_for_path(p) for p in py_files}
    pkg_graph: dict[str, set[str]] = defaultdict(set)
    mod_graph: dict[str, set[str]] = defaultdict(set)

    for py_file in py_files:
        mod_name = _module_name_for_path(py_file)
        src_pkg = _top_ago_package(mod_name)
        if src_pkg not in pkg_to_layer:
            violations.append(
                f"[S14 A14.01] Unclassified backend package {src_pkg!r} ({py_file.relative_to(REPO_ROOT)}) "
                "is not registered in architecture_policy.json."
            )
            continue

        layer_name, layer_spec = pkg_to_layer[src_pkg]
        allowed_ago = set(layer_spec["allowed_ago_dependencies"])
        forbidden_ext = tuple(layer_spec["forbidden_external_prefixes"])

        for lineno, imp in _extract_imports(py_file, mod_name):
            top_ext = imp.split(".")[0]
            if any(imp == pref or imp.startswith(f"{pref}.") or top_ext == pref for pref in forbidden_ext):
                violations.append(
                    f"[S01/S03] {py_file.relative_to(REPO_ROOT)}:{lineno} ({layer_name}) imports "
                    f"forbidden external dependency {imp!r}."
                )

            if imp == "ago" or imp.startswith("ago."):
                dst_pkg = _top_ago_package(imp)
                if dst_pkg != src_pkg:
                    pkg_graph[src_pkg].add(dst_pkg)
                if imp in known_modules and py_file.name != "__init__.py":
                    mod_graph[mod_name].add(imp)

                if (src_pkg, dst_pkg) in exempt_edges:
                    continue

                if (src_pkg, dst_pkg) in forbidden_edges:
                    violations.append(
                        f"[S14 A14.02] {py_file.relative_to(REPO_ROOT)}:{lineno} forbidden edge "
                        f"{src_pkg} -> {dst_pkg}: {forbidden_edges[(src_pkg, dst_pkg)]}"
                    )
                elif dst_pkg not in allowed_ago:
                    violations.append(
                        f"[S01/S14] {py_file.relative_to(REPO_ROOT)}:{lineno} layer violation: "
                        f"{src_pkg} ({layer_name}) may not import {dst_pkg} ({imp})."
                    )

    for cyc in _find_cycles(pkg_graph):
        violations.append(f"[S14 A14.02] Circular package dependency detected: {' -> '.join(cyc)}")

    for cyc in _find_cycles(mod_graph):
        violations.append(f"[S14 A14.02] Circular module dependency detected: {' -> '.join(cyc)}")

    return {"scanned_python_files": len(py_files), "classified_packages": sorted(pkg_to_layer.keys())}


def check_domain_and_constitution(policy: dict[str, Any], violations: list[str]) -> dict[str, Any]:
    from ago.domain import (
        BOUNDED_CONTEXTS,
        CONSTITUTIONAL_LAWS,
        PROTECTED_CONSTITUTIONAL_POLICIES,
        ActorAuthority,
        ConstitutionPolicyEngine,
        ConstitutionalViolation,
        QualityGateVerdict,
        TenantId,
        VirtualCreditLedger,
    )

    # S03 A03.06: Verify bounded context dependency graph is acyclic and closed.
    ctx_graph: dict[str, set[str]] = {}
    for ctx_id, spec in BOUNDED_CONTEXTS.items():
        ctx_graph[ctx_id] = set(spec.allowed_upstream_contexts)
        for upstream in spec.allowed_upstream_contexts:
            if upstream not in BOUNDED_CONTEXTS:
                violations.append(f"[S03] Bounded context {ctx_id!r} references unknown upstream {upstream!r}.")
    for cyc in _find_cycles(ctx_graph):
        violations.append(f"[S03 A03.06] Bounded context dependency cycle: {' -> '.join(cyc)}")

    # S29 A29.01..A29.08: Verify all required immutable constitutional laws exist and hold supremacy.
    present_laws = {law.law_id for law in CONSTITUTIONAL_LAWS if law.immutable}
    required_laws = set(policy["constitutional_guard_requirements"]["required_law_ids"])
    missing_laws = sorted(required_laws - present_laws)
    if missing_laws:
        violations.append(f"[S29 A29.02] Missing immutable constitutional laws: {missing_laws}")

    for protected_key, protected_val in PROTECTED_CONSTITUTIONAL_POLICIES.items():
        bad_val = (not protected_val) if isinstance(protected_val, bool) else "__illegal_override__"
        try:
            ConstitutionPolicyEngine.verify_dna_cannot_override_constitution({protected_key: bad_val})
            violations.append(
                f"[S29 A29.08] DNA override unexpectedly bypassed constitutional key {protected_key!r}."
            )
        except ConstitutionalViolation:
            pass

    # Verify self-approval fails closed (BDR-013, LAW-003).
    try:
        ConstitutionPolicyEngine.enforce_separation_of_powers(
            actor_id="emp-1",
            actor_authority=ActorAuthority.MANAGER,
            action="approve_task",
            authored_by_id="emp-1",
        )
        violations.append("[BDR-013] Self-approval failed to raise ConstitutionalViolation.")
    except ConstitutionalViolation:
        pass

    # Verify zero-test QA pass fails closed (QA-003, LAW-004).
    try:
        QualityGateVerdict(
            qa_run_id="qa-zero",
            reviewer_employee_id="qa-emp",
            author_employee_id="dev-emp",
            executed_test_count=0,
            failed_test_count=0,
            timed_out=False,
            network_disabled=True,
            non_root_uid=65534,
            passed=True,
            source_sha256="a" * 64,
        )
        violations.append("[QA-003] Zero-test QA pass failed to raise ConstitutionalViolation.")
    except ConstitutionalViolation:
        pass

    # Verify virtual credits cannot represent real currency (BUS-001, LAW-005).
    try:
        VirtualCreditLedger(
            id="led-1",
            tenant_id=TenantId("ten-1"),
            budget_credits=100,
            is_real_currency=True,
        )
        violations.append("[BUS-001] VirtualCreditLedger(is_real_currency=True) failed to raise ConstitutionalViolation.")
    except ConstitutionalViolation:
        pass

    return {"bounded_contexts": len(BOUNDED_CONTEXTS), "constitutional_laws": len(CONSTITUTIONAL_LAWS)}


def check_migrations_and_data_protection(policy: dict[str, Any], violations: list[str]) -> dict[str, Any]:
    from ago.db.migrations import discover_migrations, verify_migration_checksums

    rep = verify_migration_checksums()
    if not rep.checksums_valid:
        for err in rep.errors:
            violations.append(f"[S07 A07.02] {err}")

    min_count = int(policy["constitutional_guard_requirements"]["minimum_migration_count"])
    if len(rep.ordered_versions) < min_count:
        violations.append(
            f"[S07] Expected >= {min_count} ordered SQL migrations, found {len(rep.ordered_versions)}."
        )

    if policy["constitutional_guard_requirements"].get("forbid_seed_inserts_in_migrations", True):
        seed_insert_re = re.compile(r"\bINSERT\s+INTO\b", re.IGNORECASE)
        for rec in discover_migrations():
            if seed_insert_re.search(rec.sql_content):
                violations.append(
                    f"[LOC-003] Migration {rec.filename} contains INSERT INTO row seeding into Founder schema."
                )

    return {
        "migrations_verified": len(rep.ordered_versions),
        "tables_covered": len(rep.covered_tables),
    }


def check_monorepo_boundaries(policy: dict[str, Any], violations: list[str]) -> dict[str, Any]:
    from ago.domain import BOUNDED_CONTEXTS

    req_services = policy["monorepo_boundaries"]["required_services"]
    for svc in req_services:
        contract_file = REPO_ROOT / "services" / svc / "contract.json"
        if not contract_file.is_file():
            violations.append(f"[S04 A04.04] Missing service extraction contract: services/{svc}/contract.json")
            continue
        data = json.loads(contract_file.read_text(encoding="utf-8"))
        ctx = data.get("owning_bounded_context")
        if ctx not in BOUNDED_CONTEXTS:
            violations.append(
                f"[S14 A14.05] services/{svc}/contract.json references unknown bounded context {ctx!r}."
            )

    forbidden_tokens = tuple(policy["monorepo_boundaries"]["shared_packages_forbidden_app_imports"])
    packages_dir = REPO_ROOT / "packages"
    checked_pkg_files = 0
    if packages_dir.is_dir():
        for src_file in sorted(packages_dir.rglob("*")):
            if src_file.suffix not in {".ts", ".tsx", ".js", ".mjs"} or "node_modules" in src_file.parts:
                continue
            checked_pkg_files += 1
            text = src_file.read_text(encoding="utf-8")
            for line_no, line in enumerate(text.splitlines(), start=1):
                if "import" in line or "from" in line:
                    for bad in forbidden_tokens:
                        if bad in line:
                            violations.append(
                                f"[S04 A04.07] Shared package file {src_file.relative_to(REPO_ROOT)}:{line_no} "
                                f"couples upward to application package ({bad})."
                            )

    return {"services_verified": len(req_services), "shared_package_files_checked": checked_pkg_files}


def main() -> int:
    if not POLICY_PATH.is_file():
        print(f"ERROR: Missing architecture policy at {POLICY_PATH}", file=sys.stderr)
        return 1

    policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    violations: list[str] = []

    exempt_edges = check_reviewed_exceptions(policy, violations)
    layer_stats = check_backend_layers_and_cycles(policy, exempt_edges, violations)
    domain_stats = check_domain_and_constitution(policy, violations)
    db_stats = check_migrations_and_data_protection(policy, violations)
    mono_stats = check_monorepo_boundaries(policy, violations)

    summary = {
        "policy_version": policy.get("policy_version"),
        "passed": len(violations) == 0,
        "stats": {
            **layer_stats,
            **domain_stats,
            **db_stats,
            **mono_stats,
        },
        "violation_count": len(violations),
        "violations": violations,
    }

    print(json.dumps(summary, indent=2))
    return 0 if not violations else 1


if __name__ == "__main__":
    sys.exit(main())
