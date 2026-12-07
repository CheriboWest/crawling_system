"""Render the MySQL DDL for all ORM models.

    python -m scripts.generate_schema_sql > sql/schema.sql

``sql/schema.sql`` is generated from the models so the two cannot drift;
``tests/unit/test_models.py`` fails if it is out of date.
"""

from __future__ import annotations

import sys

from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.models import Base

HEADER = """\
-- Competition Discovery Agent: MySQL 8+ schema.
-- GENERATED FILE - do not edit by hand.
-- Regenerate with: python -m scripts.generate_schema_sql > sql/schema.sql
--
-- Apply to an EMPTY database, e.g.:
--   mysql --default-character-set=utf8mb4 -h HOST -u USER -p DBNAME < sql/schema.sql
-- For idempotent creation of missing tables use: python -m scripts.init_db
--
-- All DATETIME columns hold UTC; the application sets time_zone = '+00:00'
-- on every connection.

SET NAMES utf8mb4;
"""


def render_schema() -> str:
    dialect = mysql.dialect()
    statements: list[str] = [HEADER]
    for table in Base.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=dialect)).strip()
        statements.append(ddl + ";\n")
        for index in sorted(table.indexes, key=lambda ix: ix.name or ""):
            statements.append(str(CreateIndex(index).compile(dialect=dialect)).strip() + ";\n")
    # Normalise whitespace emitted by the compiler (trailing spaces, tabs).
    lines = [line.rstrip().replace("\t", "    ") for line in "\n".join(statements).splitlines()]
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    sys.stdout.write(render_schema())
