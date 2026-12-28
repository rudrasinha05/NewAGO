"""Routers core package exporting routers list."""

from ago.routers_core.auth_rbac import router as auth_rbac_router
from ago.routers_core.org_os import router as org_os_router
from ago.routers_core.brain import router as brain_router
from ago.routers_core.skills import router as skills_router
from ago.routers_core.workforce_manager import router as workforce_manager_router
from ago.routers_core.planning import router as planning_router
from ago.routers_core.economics import router as economics_router
from ago.routers_core.marketplace import router as marketplace_router
from ago.routers_core.evolution import router as evolution_router
from ago.routers_core.digital_twin import router as digital_twin_router
from ago.routers_core.calendar import router as calendar_router
from ago.routers_core.knowledge_graph import router as knowledge_graph_router
from ago.routers_core.memory import router as memory_router
from ago.routers_core.psychology import router as psychology_router
from ago.routers_core.analytics import router as analytics_router
from ago.routers_core.outbox import router as outbox_router
from ago.routers_core.api_platform import router as api_platform_router

routers = [
    auth_rbac_router,
    org_os_router,
    brain_router,
    skills_router,
    workforce_manager_router,
    planning_router,
    economics_router,
    marketplace_router,
    evolution_router,
    digital_twin_router,
    calendar_router,
    knowledge_graph_router,
    memory_router,
    psychology_router,
    analytics_router,
    outbox_router,
    api_platform_router,
]
