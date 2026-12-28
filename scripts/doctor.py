"""AGO Read-Only Preflight Doctor Wrapper (A11.L02)."""

from __future__ import annotations

import sys
from ago.db.doctor import cli_main


if __name__ == "__main__":
    sys.exit(cli_main())
