# Competition Discovery Agent

A standalone service that will discover, extract, classify, verify, score and
monitor **competitions in Vietnam**: hackathons, AI & technology challenges,
startup & entrepreneurship competitions, innovation challenges, business idea
competitions, design & creative competitions, and social impact &
sustainability competitions.

> **Status: Phase 1 (foundation).** The configuration, database schema, crawling
> infrastructure, source registry, logging and health API are in place. The
> discovery engine itself (collectors, AI extraction, scoring, scheduling) is
> **not implemented yet**. See [Current limitations](#current-limitations).

This project is fully independent: its own codebase, MySQL database,
configuration, deployment, scheduler, logs and API. It does not import or share
anything with other applications.

---

## Architecture overview

```text
app/
├── main.py              FastAPI app factory, lifespan, request logging, error handlers
├── __main__.py          Production entrypoint (`python -m app`)
├── api/
│   ├── router.py        Mounts /, /health and the versioned /api/v1 routers
│   └── routes/          root.py, health.py, sources.py (read-only)
├── core/
│   ├── config.py        Pydantic Settings: env vars, validation, secret handling
│   └── logging.py       JSON/text structured logging with secret redaction
├── db/
│   ├── base.py          Declarative base, naming conventions, utf8mb4/InnoDB options
│   └── session.py       Engine + pool, session factory, get_db dependency, health check
├── models/              SQLAlchemy 2.x models: Source, Competition,
│                        CompetitionEvidence, CrawlRun (+ enums)
├── schemas/             Pydantic request/response models
├── crawling/
│   ├── base.py          `Crawler` protocol every collector implements
│   ├── types.py         CrawlTarget, CrawledPage, CrawlResult, FetchError
│   ├── http_client.py   HttpFetcher: timeouts, retries, politeness, size limits
│   ├── robots.py        robots.txt policy (incl. Crawl-delay), cached per origin
│   └── parsing.py       HTML (BeautifulSoup) and RSS/Atom (feedparser) helpers
└── services/
    ├── source_registry.py  Register / list / enable / disable sources; due-for-crawl
    └── crawl_runs.py       Execute a crawler and record the run in crawl_runs
sql/schema.sql           MySQL DDL, generated from the models
scripts/                 init_db, check_db, manage_sources, generate_schema_sql
tests/unit/              No external services required
tests/integration/       Real MySQL (opt-in via TEST_DATABASE_URL)
```

**Request flow.** `app.main:create_app()` loads settings, configures logging and
mounts the routers. Domain endpoints live under `/api/v1`; operational
endpoints (`/`, `/health`) are unversioned.

**Crawling flow (infrastructure only today).** A collector implementing the
`Crawler` protocol receives a `CrawlTarget` (built from a registry `Source`)
and a shared `HttpFetcher`. All HTTP goes through the fetcher, which enforces
the crawling policy:

- identifies itself with `CRAWL_USER_AGENT`;
- obeys `robots.txt` (and `Crawl-delay`); robots.txt that returns 401/403, 5xx or
  can't be reached is treated as "disallow all";
- waits at least `CRAWL_PER_HOST_DELAY_SECONDS` between requests to one host and
  caps global concurrency at `CRAWL_MAX_CONCURRENCY`;
- retries only transient failures (timeouts, connection errors, 429, 500/502/503/504)
  with exponential backoff, honouring `Retry-After` (capped at 60 s);
- rejects non-http(s) URLs and responses larger than `CRAWL_MAX_RESPONSE_BYTES`.

It never bypasses CAPTCHAs, logins or other access restrictions.
`services.crawl_runs.execute_crawl()` wraps a crawler run and records it in
`crawl_runs` as `succeeded`, `partial` or `failed`.

### Database design

| Table | Purpose | Key constraints |
|---|---|---|
| `sources` | Registry of sites/feeds that may announce competitions | `UNIQUE(base_url)`; `CHECK crawl_frequency_hours 1..8760`; index `(is_active, source_type)` |
| `competitions` | Deduplicated competitions | `UNIQUE(slug)`; scores `CHECK 0..1`; `CHECK event_end_date >= event_start_date`; indexes `(status, registration_deadline)`, `(category, status)`, `(last_seen_at)` |
| `competition_evidence` | Immutable snapshots of source content backing a competition | FK → competitions `ON DELETE CASCADE`; FK → sources `ON DELETE SET NULL`; `UNIQUE(competition_id, content_hash)` |
| `crawl_runs` | One row per crawler execution | FK → sources `ON DELETE SET NULL`; indexes `(source_id, started_at)`, `(status, started_at)` |

Conventions: InnoDB, `utf8mb4` / `utf8mb4_0900_ai_ci` (full Vietnamese and emoji
support), `BIGINT UNSIGNED` keys, deterministic constraint names. Enumerations
(category, status, format, source type, trust level, run status, …) are stored
as `VARCHAR` values so new values can be added without `ALTER TABLE`. All
`DATETIME` columns are UTC (each connection runs `SET time_zone = '+00:00'`);
`created_at`/`updated_at` are maintained by MySQL itself. Competition dates
(`registration_deadline`, etc.) are `DATE`s.

---

## Prerequisites

- Python **3.11+** (test suite verified on 3.11, 3.12 and 3.13; the Docker image uses 3.12)
- MySQL **8.0.16+** (CHECK constraints are enforced from 8.0.16; tested with 8.4)
- Docker (optional, for container builds or a local MySQL)

## Local setup

```bash
python3 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements-dev.txt
```

```bash
cp .env.example .env
```

Then edit `.env` and set `DATABASE_URL` (and anything else you need).

### Local MySQL with Docker (optional)

```bash
docker run -d --name cda-mysql -p 3306:3306 -e MYSQL_ROOT_PASSWORD=change-me-root -e MYSQL_DATABASE=competition_discovery -e MYSQL_USER=cda -e MYSQL_PASSWORD=change-me mysql:8.4 --character-set-server=utf8mb4 --collation-server=utf8mb4_0900_ai_ci
```

With this container, use
`DATABASE_URL=mysql+pymysql://cda:change-me@127.0.0.1:3306/competition_discovery`.

## Environment variables

| Variable | Default | Notes |
|---|---|---|
| `APP_NAME` | `Competition Discovery Agent` | |
| `APP_ENV` | `development` | `development`, `test`, `staging`, `production` |
| `LOG_LEVEL` | `INFO` | `DEBUG` … `CRITICAL` |
| `LOG_FORMAT` | `json` | `json` (Railway) or `text` |
| `API_HOST` | `0.0.0.0` | |
| `API_PORT` | `8000` | Overridden by `PORT` when set (Railway) |
| `DATABASE_URL` | – | **Required in production.** `mysql://` or `mysql+pymysql://`; `charset=utf8mb4` added automatically |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `5` / `5` | Connection pool size |
| `DB_POOL_TIMEOUT_SECONDS` | `10` | Wait for a pooled connection |
| `DB_POOL_RECYCLE_SECONDS` | `280` | Recycle connections before idle timeouts |
| `DB_CONNECT_TIMEOUT_SECONDS` | `5` | |
| `ANTHROPIC_API_KEY` | – | Future phase; not used yet |
| `CLAUDE_MODEL` | `claude-sonnet-5-5` | Future phase; not used yet |
| `CRAWL_REQUEST_TIMEOUT` | `20` | Seconds per request |
| `CRAWL_MAX_CONCURRENCY` | `4` | Global concurrent requests |
| `CRAWL_USER_AGENT` | placeholder | **Production requires** a value identifying the operator (contact URL/email) |
| `CRAWL_MAX_RETRIES` | `2` | Retries for transient errors |
| `CRAWL_RETRY_BACKOFF_SECONDS` | `1.0` | Base for exponential backoff |
| `CRAWL_PER_HOST_DELAY_SECONDS` | `2.0` | Minimum gap between requests to one host |
| `CRAWL_MAX_RESPONSE_BYTES` | `5000000` | Larger responses are rejected |
| `CRAWL_RESPECT_ROBOTS_TXT` | `true` | Leave enabled outside tests |
| `TEST_DATABASE_URL` | – | Integration tests only; DB name must contain `test` |

Secrets are held as `SecretStr` and never appear in `repr()` output, error
messages or logs. Invalid configuration aborts startup with a message that
names the variable but never echoes its value.

## Database setup

Create the tables (idempotent, creates only missing tables):

```bash
python -m scripts.init_db
```

Or apply the DDL manually to an **empty** database:

```bash
mysql --default-character-set=utf8mb4 -h 127.0.0.1 -u cda -p competition_discovery < sql/schema.sql
```

Check connectivity:

```bash
python -m scripts.check_db
```

`sql/schema.sql` is generated from the models; after changing a model run:

```bash
python -m scripts.generate_schema_sql > sql/schema.sql
```

### Registering sources

No sources are seeded. Register only sources you have reviewed (terms of use,
robots.txt, and that they really publish competitions):

```bash
python -m scripts.manage_sources add --name "Example University" --url https://example.edu.vn --type university --trust high --region "Hà Nội" --frequency 24
```

```bash
python -m scripts.manage_sources list
```

```bash
python -m scripts.manage_sources disable 1
```

Source types: `official_website`, `university`, `government`, `startup_ecosystem`,
`aggregator`, `tech_community`, `news_media`, `other`. Trust levels: `high`,
`medium`, `low`, `unverified` (default).

## Running the application

Development (auto-reload):

```bash
uvicorn app.main:app --reload
```

Production-style (same command as the container):

```bash
python -m app
```

### API endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/` | Service name, version, environment |
| GET | `/health` | Liveness; does not touch the database (always 200 while serving) |
| GET | `/health/database` | Runs `SELECT 1` against MySQL: `200` connected, `503` unavailable or not configured |
| GET | `/api/v1/sources` | Read-only source list; filters `active_only`, `source_type`, `min_trust` |
| GET | `/docs` | OpenAPI UI (disabled in production) |

Every response carries an `X-Request-ID` header; every request is logged as
`http.request` with method, path, status and duration.

## Running tests

Unit tests (no external services needed):

```bash
pytest
```

Integration tests against a real, **disposable** MySQL database (all tables in
it are dropped and recreated; the database name must contain `test`):

```bash
TEST_DATABASE_URL=mysql+pymysql://cda:change-me@127.0.0.1:3306/cda_test pytest
```

Lint and format checks:

```bash
ruff check .
```

```bash
ruff format --check .
```

## Deployment preparation (Railway)

Nothing is deployed by this repository automatically.

- `Dockerfile` builds a slim Python 3.12 image running as a non-root user,
  started with `python -m app` (binds to Railway's `$PORT`).
- `railway.json` selects the Dockerfile builder, sets the start command, uses
  `/health` as the deploy health check, and restarts on failure.
- In Railway: add a MySQL service, then set on this service
  `DATABASE_URL=${{MySQL.MYSQL_URL}}` (the `mysql://` scheme is accepted),
  `APP_ENV=production`, and a `CRAWL_USER_AGENT` that identifies you.
- Create the schema once with `python -m scripts.init_db` (e.g. via
  `railway run python -m scripts.init_db`).
- `/health` is used for the deploy check so a database blip does not cause
  restart loops; monitor `/health/database` for readiness.

## Current limitations

- **No discovery yet:** there are no concrete collectors, no competition
  extraction, classification, verification or scoring. `competitions` and
  `competition_evidence` are populated by nothing yet.
- **No scheduler:** `SourceRegistry.due_for_crawl()` exists, but no Railway Cron
  job invokes crawls yet.
- **No migrations tool:** schema is created with `create_all` / `sql/schema.sql`.
  Alembic should be introduced before the first schema change in production.
- **No API authentication:** only read-only endpoints are exposed; source
  management is CLI-only for that reason.
- robots.txt is checked for the requested URL, not for each redirect hop.
- The Claude API settings are validated but unused.

## Planned future phases

1. **Collectors** for vetted sources (HTML listing pages, RSS feeds, schema.org
   `Event` data), built on the `Crawler` protocol.
2. **AI extraction** with the Claude API: structured competition fields +
   evidence, confidence scores.
3. **Deduplication & verification:** slug/URL matching across sources,
   corroboration by trust level.
4. **Classification & relevance scoring** for the seven categories.
5. **Scheduling & monitoring:** Railway Cron entrypoint, deadline/status
   change tracking, alerting on failing sources.
6. **Read API & React dashboard**, with authentication for write operations.
