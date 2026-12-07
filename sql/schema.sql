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

CREATE TABLE competitions (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    title VARCHAR(500) NOT NULL,
    slug VARCHAR(255) NOT NULL,
    category VARCHAR(40),
    description MEDIUMTEXT,
    organiser VARCHAR(255),
    official_url VARCHAR(2048),
    registration_url VARCHAR(2048),
    location VARCHAR(255),
    format VARCHAR(32) NOT NULL DEFAULT 'unknown',
    registration_open_date DATE,
    registration_deadline DATE,
    event_start_date DATE,
    event_end_date DATE,
    status VARCHAR(32) NOT NULL DEFAULT 'unknown',
    confidence_score NUMERIC(5, 4),
    relevance_score NUMERIC(5, 4),
    first_seen_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT pk_competitions PRIMARY KEY (id),
    CONSTRAINT ck_competitions_confidence_score_range CHECK (confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)),
    CONSTRAINT ck_competitions_relevance_score_range CHECK (relevance_score IS NULL OR (relevance_score >= 0 AND relevance_score <= 1)),
    CONSTRAINT ck_competitions_event_dates_order CHECK (event_end_date IS NULL OR event_start_date IS NULL OR event_end_date >= event_start_date),
    CONSTRAINT uq_competitions_slug UNIQUE (slug)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_competitions_category_status ON competitions (category, status);

CREATE INDEX ix_competitions_last_seen_at ON competitions (last_seen_at);

CREATE INDEX ix_competitions_status_registration_deadline ON competitions (status, registration_deadline);

CREATE TABLE sources (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    name VARCHAR(255) NOT NULL,
    base_url VARCHAR(512) NOT NULL,
    source_type VARCHAR(32) NOT NULL,
    region VARCHAR(100),
    trust_level VARCHAR(32) NOT NULL DEFAULT 'unverified',
    is_active BOOL NOT NULL DEFAULT 1,
    crawl_frequency_hours SMALLINT UNSIGNED NOT NULL DEFAULT 24,
    notes TEXT,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT pk_sources PRIMARY KEY (id),
    CONSTRAINT ck_sources_crawl_frequency_range CHECK (crawl_frequency_hours BETWEEN 1 AND 8760),
    CONSTRAINT uq_sources_base_url UNIQUE (base_url)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_sources_is_active_source_type ON sources (is_active, source_type);

CREATE TABLE competition_evidence (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    competition_id BIGINT UNSIGNED NOT NULL,
    source_id BIGINT UNSIGNED,
    page_url VARCHAR(2048) NOT NULL,
    evidence_type VARCHAR(32) NOT NULL,
    extracted_text MEDIUMTEXT,
    content_hash CHAR(64) NOT NULL,
    observed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_competition_evidence PRIMARY KEY (id),
    CONSTRAINT uq_competition_evidence_competition_id_content_hash UNIQUE (competition_id, content_hash),
    CONSTRAINT fk_competition_evidence_competition_id_competitions FOREIGN KEY(competition_id) REFERENCES competitions (id) ON DELETE CASCADE,
    CONSTRAINT fk_competition_evidence_source_id_sources FOREIGN KEY(source_id) REFERENCES sources (id) ON DELETE SET NULL
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_competition_evidence_source_id_observed_at ON competition_evidence (source_id, observed_at);

CREATE TABLE crawl_runs (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    source_id BIGINT UNSIGNED,
    run_type VARCHAR(32) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'running',
    pages_fetched INTEGER UNSIGNED NOT NULL DEFAULT 0,
    candidates_found INTEGER UNSIGNED NOT NULL DEFAULT 0,
    error_message TEXT,
    started_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at DATETIME,
    CONSTRAINT pk_crawl_runs PRIMARY KEY (id),
    CONSTRAINT fk_crawl_runs_source_id_sources FOREIGN KEY(source_id) REFERENCES sources (id) ON DELETE SET NULL
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_crawl_runs_source_id_started_at ON crawl_runs (source_id, started_at);

CREATE INDEX ix_crawl_runs_status_started_at ON crawl_runs (status, started_at);
