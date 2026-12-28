"""AGO Backend Package (Sections 01-34).

Layered clean architecture:
- Presentation: ago.routers_core, ago.routers_exec, ago.main
- Application:  ago.modules, ago.projects, ago.ai, ago.qa, ago.github
- Domain:       ago.domain (pure DDD bounded contexts, invariants, Corporate Constitution)
- Infrastructure: ago.db (PostgreSQL pool, checksum-verified migrations, storage, doctor)
- Shared:       ago.config
"""

from __future__ import annotations

__version__ = "0.2.0"
__all__ = ["__version__"]
