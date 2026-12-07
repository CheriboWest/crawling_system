"""Manage the source registry from the command line.

    python -m scripts.manage_sources list [--active-only]
    python -m scripts.manage_sources add --name NAME --url URL --type TYPE \
        [--trust LEVEL] [--region REGION] [--frequency HOURS] [--notes TEXT] [--inactive]
    python -m scripts.manage_sources enable ID
    python -m scripts.manage_sources disable ID

Only register sources you have reviewed: check the site's terms of use and
robots.txt, and that it actually publishes competitions.
"""

from __future__ import annotations

import argparse
import sys

from pydantic import ValidationError

from app.core.config import ConfigurationError, get_settings
from app.core.logging import configure_logging
from app.db.session import get_session_factory
from app.models.enums import SourceType, TrustLevel
from app.schemas.source import SourceCreate
from app.services.source_registry import (
    SourceAlreadyExistsError,
    SourceNotFoundError,
    SourceRegistry,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_cmd = sub.add_parser("list", help="list registered sources")
    list_cmd.add_argument("--active-only", action="store_true")

    add = sub.add_parser("add", help="register a new source")
    add.add_argument("--name", required=True)
    add.add_argument("--url", required=True, help="base URL of the site or feed")
    add.add_argument("--type", required=True, choices=[t.value for t in SourceType])
    add.add_argument(
        "--trust", default=TrustLevel.UNVERIFIED.value, choices=[t.value for t in TrustLevel]
    )
    add.add_argument("--region")
    add.add_argument("--frequency", type=int, default=24, help="crawl frequency in hours")
    add.add_argument("--notes")
    add.add_argument("--inactive", action="store_true", help="register disabled")

    for name in ("enable", "disable"):
        cmd = sub.add_parser(name, help=f"{name} a source")
        cmd.add_argument("id", type=int)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = get_settings()
    except ConfigurationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    configure_logging(settings)

    with get_session_factory()() as session:
        registry = SourceRegistry(session)
        try:
            if args.command == "list":
                for s in registry.list(active_only=args.active_only):
                    state = "active" if s.is_active else "disabled"
                    print(
                        f"{s.id:>5}  {state:<8}  {s.trust_level.value:<10}  "
                        f"{s.source_type.value:<18}  every {s.crawl_frequency_hours}h  "
                        f"{s.name}  <{s.base_url}>"
                    )
            elif args.command == "add":
                data = SourceCreate(
                    name=args.name,
                    base_url=args.url,
                    source_type=SourceType(args.type),
                    trust_level=TrustLevel(args.trust),
                    region=args.region,
                    crawl_frequency_hours=args.frequency,
                    notes=args.notes,
                    is_active=not args.inactive,
                )
                source = registry.register(data)
                print(f"registered source {source.id}: {source.name} <{source.base_url}>")
            else:
                source = registry.set_active(args.id, args.command == "enable")
                print(f"source {source.id} is now {'active' if source.is_active else 'disabled'}")
        except ValidationError as exc:
            for err in exc.errors(include_input=False, include_url=False):
                print(f"error: {'.'.join(map(str, err['loc']))}: {err['msg']}", file=sys.stderr)
            return 2
        except (SourceAlreadyExistsError, SourceNotFoundError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
