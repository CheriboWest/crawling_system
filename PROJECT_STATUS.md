# Project Status — Competition Discovery Agent

_Last updated: 2026-12-07 · Phase 1 (Project Foundation)_

## 1. Initial state of the repository

- Repository `CheriboWest/crawling_system`, branch `claude/blissful-clarke-w0twry`.
- **Empty:** no commits locally, no branches or refs on the remote (GitHub
  reports size 0). There was no existing code, configuration or unrelated
  application to preserve or conflict with.
- Decision: the repository is dedicated to this project, so the project lives at
  the repository root rather than in a `competition-discovery-agent/`
  subdirectory.

## 2. Implementation plan (Phase 1) and outcome

| # | Module | Status |
|---|---|---|
| A | Modular project structure | Done |
| B | Pydantic Settings configuration + validation | Done |
| C | MySQL schema (4 tables) as SQLAlchemy 2.x models + `sql/schema.sql` | Done |
| D | Engine, pooling, session factory, FastAPI dependency, health check | Done |
| E | Crawler protocol, page types, HTTP fetcher (timeouts, retries, UA, robots.txt, politeness) | Done |
| F | Source registry service + CLI (no sources seeded) | Done |
| G | Structured logging with secret redaction | Done |
| H | FastAPI app: `/`, `/health`, `/health/database`, `/api/v1/sources` | Done |
| I | Dockerfile, `railway.json`, `python -m app` entrypoint, env docs | Done (not deployed) |

## 3. What was implemented

- **Configuration** (`app/core/config.py`): every required variable plus pool
  and crawl-policy tuning. `mysql://` URLs (Railway's format) are normalised to
  `mysql+pymysql://` with `charset=utf8mb4`. Secrets are `SecretStr`.
  Production requires `DATABASE_URL` and an identifying `CRAWL_USER_AGENT`.
  Railway's `PORT` overrides `API_PORT`. Validation errors are re-raised as a
  `ConfigurationError` that **omits input values**, because Pydantic's default
  message would echo the database password (verified, then fixed).
- **Database** (`app/db`, `app/models`): `sources`, `competitions`,
  `competition_evidence`, `crawl_runs` with FKs, unique constraints, CHECK
  constraints, lookup indexes, utf8mb4/InnoDB, UTC timestamps maintained by
  MySQL. Engine uses `pool_pre_ping`, `pool_recycle`, bounded pool and connect
  timeout; each connection sets `time_zone = '+00:00'`.
- **Crawling** (`app/crawling`): `Crawler` protocol; `CrawlTarget`,
  `CrawledPage`, `CrawlResult`, `FetchError`/`RobotsDisallowedError`;
  `HttpFetcher` with retry/backoff, `Retry-After`, per-host delay, global
  concurrency cap, response-size cap, robots.txt (+ Crawl-delay) enforcement;
  HTML and RSS parsing helpers. **No concrete collectors** — intentionally.
- **Services**: `SourceRegistry` (register, get, list with filters,
  enable/disable, `due_for_crawl`), `execute_crawl` (records `crawl_runs` as
  succeeded/partial/failed, captures crashes).
- **API**: liveness and real database readiness checks, read-only sources list,
  request-ID + request logging middleware, 500/503 handlers that never leak
  internals; `/docs` disabled in production.
- **Logging**: JSON (default) or text; structured `event` fields
  (`app.startup`, `db.connected`, `db.health_failed`, `crawl.started`,
  `crawl.finished`, `crawl.fetch_failed`, `http.request`,
  `http.unhandled_exception`, …); redaction of known secrets, URL credentials
  and `sk-ant-…` keys in messages, extras and tracebacks.
- **Scripts**: `init_db`, `check_db`, `manage_sources`, `generate_schema_sql`.

## 4. Files created

```text
.dockerignore  .env.example  .gitignore  Dockerfile  railway.json
pyproject.toml  requirements.txt  requirements-dev.txt
README.md  PROJECT_STATUS.md
app/__init__.py  app/__main__.py  app/main.py
app/api/router.py  app/api/routes/{root,health,sources}.py
app/core/{config,logging}.py
app/db/{base,session}.py
app/models/{__init__,enums,source,competition,crawl_run}.py
app/schemas/{health,source}.py
app/crawling/{base,types,http_client,robots,parsing}.py
app/services/{source_registry,crawl_runs}.py
scripts/{init_db,check_db,manage_sources,generate_schema_sql}.py
sql/schema.sql
tests/conftest.py
tests/unit/test_{config,logging,health,database,models,crawling}.py
tests/integration/{conftest,test_mysql}.py
(+ empty package __init__.py files)
```

No files were modified or deleted (the repository was empty).

## 5. Architecture decisions

1. **Repository root = project root** (repo was empty and dedicated).
2. **Enums as VARCHAR, not MySQL `ENUM`**: adding a category/status later needs
   no `ALTER TABLE`; the ORM validates values.
3. **`sql/schema.sql` is generated from the models** and a unit test fails if it
   drifts, so there is a single source of truth.
4. **UTC everywhere**: naive `DATETIME` + per-connection `time_zone='+00:00'`;
   `created_at`/`updated_at` via `CURRENT_TIMESTAMP [ON UPDATE]`.
5. **Competition dates are `DATE`**, since sources usually publish dates only;
   time-of-day precision can be added later if needed.
6. **`category` is nullable** until the classification phase exists.
7. **Scores are `DECIMAL(5,4)` in [0,1]**, NULL = not scored; CHECK-enforced.
8. **Dedup keys**: `sources.base_url` (normalised, unique), `competitions.slug`
   (unique), `(competition_id, content_hash)` for evidence.
9. **Delete semantics**: deleting a competition cascades to its evidence;
   deleting a source keeps history (`SET NULL` on evidence and crawl runs).
   Sources should normally be *disabled*, not deleted.
10. **Single policy-enforcing `HttpFetcher`** injected into collectors so
    robots.txt, rate limits and retries cannot be bypassed by one collector.
11. **Conservative robots.txt**: 401/403, 429, 5xx or network failure ⇒
    disallow (until cache TTL expires); 404/410 ⇒ allow.
12. **App keeps serving if MySQL is down at startup**: `/health` stays 200
    (Railway deploy check), `/health/database` reports 503, the pool reconnects
    automatically. Invalid *configuration*, by contrast, aborts startup.
13. **No write endpoints until API auth exists**; source management is CLI-only.
14. **No Alembic yet** (not requested; schema is new). Recommended before the
    first production schema change.
15. Crawler tests use httpx's built-in `MockTransport` instead of adding
    `respx`, keeping dev dependencies minimal.

## 6. Test results (actually executed, 2026-12-07)

| Check | Result |
|---|---|
| `python -m compileall app scripts tests` | **Passed** |
| Import of all 34 `app`/`scripts` modules | **Passed** |
| `ruff check .` | **Passed** (rules E,F,W,I,B,UP,S,SIM,RUF) |
| `ruff format --check .` | **Passed** |
| `sql/schema.sql` in sync with models | **Passed** |
| Unit tests, no MySQL (`pytest`) | **Passed** — 81 passed, 14 integration skipped |
| Unit + integration against MySQL 8.4.13 in Docker | **Passed** — 95 passed (Python 3.13) |
| Same full suite on Python 3.11.18 and 3.12.16 | **Passed** — 95 passed each |
| `sql/schema.sql` applied to empty MySQL 8.4; utf8mb4 (Vietnamese + emoji) round-trip; CHECK and FK enforcement | **Passed** (manual) |
| `scripts.init_db`, `scripts.check_db`, `scripts.manage_sources` (add, duplicate, invalid URL, disable, list, missing id) | **Passed** (manual) |
| `python -m app` in production mode: `/`, `/health`, `/health/database`, `/api/v1/sources`, `/docs` hidden | **Passed** (manual) |
| MySQL stopped while running: `/health` 200, `/health/database` 503, `/api/v1/sources` 503; password absent from logs | **Passed** (manual) |
| `docker build` + `docker run` (non-root, `$PORT`, `mysql://` URL) | **Passed** — see note |
| Missing `DATABASE_URL` in production container | **Passed** — aborts with clear message |
| Railway deployment | **Not run** — out of scope (no deploy requested) |
| Live crawling of real websites | **Not run** — no collectors exist yet by design |

Note on the Docker build: in this sandbox, Docker Hub returned HTTP 429 and
outbound HTTPS goes through a TLS-intercepting proxy. To verify the build, the
`python:3.12-slim` base was pulled from Google's Docker Hub mirror and given
the proxy CA **in a local, throwaway base image**. The project `Dockerfile` itself was
built unmodified. On Railway or a normal machine no such step is needed.

Unit tests cover: configuration loading/validation/secret hiding, logging
redaction, health endpoints (mocked and against a real unreachable port),
engine/pool configuration, model metadata/relationships/constraints, crawler
retries, timeouts, 4xx/5xx handling, `Retry-After`, size limits, per-host
delays, robots.txt allow/deny/Crawl-delay, protocol conformance and parsing.
Integration tests cover: registry CRUD + dedup, `due_for_crawl`,
`ON UPDATE` timestamps, evidence dedup + cascade, slug/score constraints,
`SET NULL` history retention, crawl-run recording (succeeded/partial/failed/
crash), and the API against real MySQL.

## 7. Known limitations

- No collectors, extraction, classification, verification, scoring, scheduler,
  or dashboard (later phases by design). `competitions`/`competition_evidence`
  are not yet written to by any code path.
- No migration tool (Alembic) yet.
- No API authentication; therefore no write endpoints.
- robots.txt is evaluated for the requested URL, not for each redirect hop.
- robots.txt cache and per-host delays are in-process; multiple concurrent
  worker processes would not share them.
- Starlette's `TestClient` emits a deprecation warning recommending the
  `httpx2` package; it is filtered in `pyproject.toml` because `httpx` is our
  runtime crawling client. Revisit when upgrading FastAPI/Starlette.

## 8. Outstanding tasks

- Commit is local only — **not pushed** (per instructions).
- Decide on and vet the initial list of real sources (operator task).
- Add Alembic and an initial migration matching `sql/schema.sql`.
- Configure the Railway project (MySQL service, variables, cron) when ready.

## 9. Recommended next phase

**Phase 2 — First collectors and candidate capture**

1. Introduce Alembic with a baseline migration.
2. Vet 3–5 real, high-trust Vietnamese sources (university innovation offices,
   public-sector innovation programmes, established startup-ecosystem
   organisations) and register them via `manage_sources`.
3. Implement generic collectors on the `Crawler` protocol: RSS/Atom feed
   collector and an HTML listing-page collector (configurable per source),
   plus schema.org `Event` JSON-LD detection.
4. Persist candidate pages as `competition_evidence`-ready snapshots with
   content hashes, so unchanged pages are skipped.
5. Add a `python -m app.jobs.crawl_due` entrypoint that runs
   `due_for_crawl()` → `execute_crawl()`; wire it to Railway Cron.
6. Then Phase 3: Claude-based extraction into `competitions` with evidence and
   confidence scores.
