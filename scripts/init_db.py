"""Create any missing tables in the configured database.

    python -m scripts.init_db

Idempotent: existing tables are left untouched (it does not migrate them).
Equivalent to applying ``sql/schema.sql`` manually.
"""

from __future__ import annotations

import logging
import sys

from app.core.config import ConfigurationError, get_settings
from app.core.logging import configure_logging
from app.db.session import check_database_connection, get_engine
from app.models import Base

logger = logging.getLogger("scripts.init_db")


def main() -> int:
    try:
        settings = get_settings()
    except ConfigurationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    configure_logging(settings)
    if not settings.database_configured:
        logger.error("DATABASE_URL is not configured")
        return 2

    engine = get_engine()
    health = check_database_connection(engine)
    if not health.ok:
        logger.error("cannot connect to database", extra={"error": health.error})
        return 1

    Base.metadata.create_all(engine, checkfirst=True)
    logger.info(
        "database schema ensured",
        extra={"event": "db.schema_ensured", "tables": sorted(Base.metadata.tables)},
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
