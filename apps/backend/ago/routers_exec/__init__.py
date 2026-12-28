"""Execution routers package exporting `routers` list for FastAPI composition root."""

from .ai import router as ai_router
from .github import router as github_router
from .projects import router as projects_router
from .qa import router as qa_router

routers = [
    ai_router,
    qa_router,
    projects_router,
    github_router,
]

__all__ = [
    "ai_router",
    "github_router",
    "projects_router",
    "qa_router",
    "routers",
]
