"""AGO FastAPI Backend Entrypoint & Composition Root (S01, S05, A11.L01, A11.L02)."""

from __future__ import annotations

import importlib
import logging
import pkgutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ago import __version__
from ago.config import AgoSettings, ConfigSecurityError, get_settings
from ago.db import (
    GuardViolationError,
    close_db_pool,
    get_db_pool,
    init_db_pool,
    verify_migration_checksums,
)
from ago.domain import (
    BOUNDED_CONTEXTS,
    CONSTITUTIONAL_LAWS,
    END_TO_END_GOVERNED_FLOW,
    PLANNED_SERVICE_CONTRACTS,
    BusinessRuleViolation,
    ConstitutionalViolation,
    DomainException,
    TenantIsolationViolation,
)

logger = logging.getLogger("ago.main")

OPTIONAL_ROUTER_PACKAGES: tuple[str, ...] = (
    "ago.routers_core",
    "ago.routers_exec",
)


def _extract_routers_from_module(module: Any) -> list[tuple[APIRouter, str]]:
    """Extract APIRouter objects exported as `routers` (list) or `router` (single)."""
    extracted: list[tuple[APIRouter, str]] = []
    seen_ids: set[int] = set()

    routers_attr = getattr(module, "routers", None)
    if isinstance(routers_attr, (list, tuple)):
        for item in routers_attr:
            if isinstance(item, APIRouter) and id(item) not in seen_ids:
                seen_ids.add(id(item))
                extracted.append((item, ""))
            elif (
                isinstance(item, tuple)
                and len(item) == 2
                and isinstance(item[0], APIRouter)
                and isinstance(item[1], str)
                and id(item[0]) not in seen_ids
            ):
                seen_ids.add(id(item[0]))
                extracted.append((item[0], item[1]))

    single_router = getattr(module, "router", None)
    if isinstance(single_router, APIRouter) and id(single_router) not in seen_ids:
        seen_ids.add(id(single_router))
        extracted.append((single_router, ""))

    return extracted


def mount_optional_router_package(app: FastAPI, package_name: str) -> dict[str, Any]:
    """Gracefully discover and mount APIRouter instances from an optional router package."""
    report: dict[str, Any] = {
        "package": package_name,
        "present": False,
        "mounted_routers": 0,
        "errors": [],
    }
    try:
        spec = importlib.util.find_spec(package_name)
    except (ImportError, ValueError):
        spec = None

    if spec is None:
        return report

    report["present"] = True
    mounted_ids: set[int] = set()

    try:
        pkg = importlib.import_module(package_name)
        for router_obj, prefix in _extract_routers_from_module(pkg):
            if id(router_obj) not in mounted_ids:
                app.include_router(router_obj, prefix=prefix)
                mounted_ids.add(id(router_obj))

        # Fallback: if package __init__ did not aggregate `routers`, inspect submodules gracefully.
        if not mounted_ids and hasattr(pkg, "__path__"):
            for mod_info in pkgutil.iter_modules(pkg.__path__):
                if mod_info.name.startswith("_"):
                    continue
                sub_fqn = f"{package_name}.{mod_info.name}"
                try:
                    sub_mod = importlib.import_module(sub_fqn)
                    for router_obj, prefix in _extract_routers_from_module(sub_mod):
                        if id(router_obj) not in mounted_ids:
                            app.include_router(router_obj, prefix=prefix)
                            mounted_ids.add(id(router_obj))
                except Exception as sub_exc:
                    logger.warning("Failed to mount submodule %s: %s", sub_fqn, sub_exc)
                    report["errors"].append(f"{sub_fqn}: {sub_exc}")
    except Exception as pkg_exc:
        logger.warning("Optional router package %s failed during import: %s", package_name, pkg_exc)
        report["errors"].append(str(pkg_exc))

    report["mounted_routers"] = len(mounted_ids)
    return report


def _register_exception_handlers(app: FastAPI) -> None:
    """Uniform typed business & constitutional exception mapping (S05 A05.04)."""

    @app.exception_handler(ConstitutionalViolation)
    async def handle_constitutional_violation(_req: Request, exc: ConstitutionalViolation) -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content={"error": {"code": exc.code, "message": exc.message, "layer": "constitution"}},
        )

    @app.exception_handler(TenantIsolationViolation)
    async def handle_tenant_violation(_req: Request, exc: TenantIsolationViolation) -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content={"error": {"code": exc.code, "message": exc.message, "layer": "tenant_isolation"}},
        )

    @app.exception_handler(BusinessRuleViolation)
    async def handle_business_violation(_req: Request, exc: BusinessRuleViolation) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error": {"code": exc.code, "message": exc.message, "layer": "domain"}},
        )

    @app.exception_handler(DomainException)
    async def handle_domain_exception(_req: Request, exc: DomainException) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={"error": {"code": exc.code, "message": exc.message, "layer": "domain"}},
        )

    @app.exception_handler(GuardViolationError)
    async def handle_guard_violation(_req: Request, exc: GuardViolationError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"error": {"code": "database_guard_violation", "message": str(exc), "layer": "infrastructure"}},
        )


def create_app(settings: AgoSettings | None = None) -> FastAPI:
    """Construct the AGO FastAPI application with read-only startup preflight and modular routers."""
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(instance: FastAPI) -> AsyncIterator[None]:
        # A11.L01: Guarded startup check; strictly read-only, never runs automatic migrations.
        warnings = cfg.validate_fail_closed()
        instance.state.config_warnings = warnings
        instance.state.migration_preflight = verify_migration_checksums()
        await init_db_pool(cfg)
        try:
            yield
        finally:
            await close_db_pool()

    application = FastAPI(
        title="AGO — Autonomous Governed Organization OS API",
        version=__version__,
        description=(
            "Enterprise governed AI organization operating system implementing Sections 01-34 "
            "with Corporate Constitution enforcement, checksum-verified PostgreSQL schema, and "
            "isolated Docker QA execution."
        ),
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            f"http://127.0.0.1:{cfg.web_port}",
            f"http://localhost:{cfg.web_port}",
            "http://127.0.0.1:3000",
            "http://localhost:3000",
            "http://127.0.0.1:3100",
            "http://localhost:3100",
        ],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    _register_exception_handlers(application)

    mount_reports = [
        mount_optional_router_package(application, pkg_name)
        for pkg_name in OPTIONAL_ROUTER_PACKAGES
    ]
    application.state.router_mount_reports = mount_reports

    @application.get("/health/live", tags=["health"])
    async def health_live() -> dict[str, Any]:
        """Bounded liveness probe (A11.L02)."""
        return {
            "status": "alive",
            "service": "ago-backend",
            "version": __version__,
            "env": cfg.env,
            "loopback_bound": cfg.is_loopback_bound,
            "auto_migrate": cfg.auto_migrate,
            "timestamp": datetime.now(UTC).isoformat(),
        }

    @application.get("/health/ready", tags=["health"])
    async def health_ready(
        require_db: bool | None = Query(
            default=None,
            description="Override AGO_READY_REQUIRE_DB to enforce live PostgreSQL connectivity check.",
        ),
    ) -> JSONResponse:
        """Bounded readiness, migration checksum & read-only database latency probe (A11.L01, A11.L02)."""
        strict_db = cfg.ready_require_db if require_db is None else require_db
        try:
            config_warnings = cfg.validate_fail_closed()
        except ConfigSecurityError as exc:
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "reason": "config_fail_closed", "detail": str(exc)},
            )

        mig_report = verify_migration_checksums()
        pool = get_db_pool()
        db_probe = await pool.check_connectivity_readonly()

        is_ready = mig_report.checksums_valid and (db_probe.connected or not strict_db)
        status_label = (
            "ready"
            if (mig_report.checksums_valid and db_probe.connected)
            else ("ready_degraded_no_db" if is_ready else "not_ready")
        )

        payload: dict[str, Any] = {
            "status": status_label,
            "ready": is_ready,
            "service": "ago-backend",
            "version": __version__,
            "strict_db_required": strict_db,
            "auto_migrate": False,
            "config_warnings": config_warnings,
            "migrations": {
                "checksums_valid": mig_report.checksums_valid,
                "versions_count": len(mig_report.ordered_versions),
                "covered_tables_count": len(mig_report.covered_tables),
                "errors": mig_report.errors,
            },
            "database": {
                "driver": db_probe.driver,
                "connected": db_probe.connected,
                "readonly_verified": db_probe.readonly_verified,
                "latency_ms": db_probe.latency_ms,
                "applied_migration_count": db_probe.applied_migration_count,
                "error": db_probe.error,
            },
            "routers": application.state.router_mount_reports,
            "timestamp": datetime.now(UTC).isoformat(),
        }
        return JSONResponse(status_code=200 if is_ready else 503, content=payload)

    @application.get("/api/v1/architecture/summary", tags=["architecture"])
    async def architecture_summary() -> dict[str, Any]:
        """Expose S01-S05, S07, S14 & S29 architecture and Corporate Constitution invariants."""
        mig_report = verify_migration_checksums()
        return {
            "version": __version__,
            "layers": ["presentation", "application", "domain", "infrastructure", "shared"],
            "governed_end_to_end_flow": list(END_TO_END_GOVERNED_FLOW),
            "bounded_contexts": [
                {
                    "context_id": spec.context_id,
                    "title": spec.title,
                    "aggregates": list(spec.aggregates),
                    "allowed_upstream_contexts": list(spec.allowed_upstream_contexts),
                }
                for spec in BOUNDED_CONTEXTS.values()
            ],
            "constitutional_laws": [
                {
                    "law_id": law.law_id,
                    "title": law.title,
                    "immutable": law.immutable,
                    "tier": int(law.tier),
                }
                for law in CONSTITUTIONAL_LAWS
            ],
            "planned_service_contracts": [
                {
                    "service_slug": svc.service_slug,
                    "owning_bounded_context": svc.owning_bounded_context,
                    "sync_rest_prefix": svc.sync_rest_prefix,
                    "owns_tables": list(svc.owns_tables),
                }
                for svc in PLANNED_SERVICE_CONTRACTS
            ],
            "database_schema": {
                "checksums_valid": mig_report.checksums_valid,
                "migration_versions": mig_report.ordered_versions,
                "table_count": len(mig_report.covered_tables),
            },
            "mounted_router_packages": application.state.router_mount_reports,
        }

    return application


app = create_app()
