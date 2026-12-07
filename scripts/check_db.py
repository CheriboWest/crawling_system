"""Check connectivity to the configured database. Exit code 0 when reachable.

python -m scripts.check_db
"""

from __future__ import annotations

import sys

from app.core.config import ConfigurationError, get_settings
from app.core.logging import configure_logging
from app.db.session import check_configured_database


def main() -> int:
    try:
        settings = get_settings()
    except ConfigurationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    configure_logging(settings)
    if not settings.database_configured:
        print("error: DATABASE_URL is not configured", file=sys.stderr)
        return 2
    result = check_configured_database()
    if result.ok:
        print(
            f"ok: connected to {settings.safe_database_url()} "
            f"(MySQL {result.server_version}, {result.latency_ms} ms)"
        )
        return 0
    print(f"error: {result.error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
