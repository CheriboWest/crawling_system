from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateTable

from app.models import Base, Competition, CompetitionEvidence, CrawlRun, Source
from app.models.enums import CompetitionCategory, CompetitionStatus, TrustLevel
from scripts.generate_schema_sql import render_schema

SCHEMA_FILE = Path(__file__).resolve().parents[2] / "sql" / "schema.sql"


def test_all_tables_registered():
    assert set(Base.metadata.tables) == {
        "sources",
        "competitions",
        "competition_evidence",
        "crawl_runs",
    }


def test_required_columns_present():
    expected = {
        "sources": {
            "id",
            "name",
            "base_url",
            "source_type",
            "region",
            "trust_level",
            "is_active",
            "crawl_frequency_hours",
            "notes",
            "created_at",
            "updated_at",
        },
        "competitions": {
            "id",
            "title",
            "slug",
            "category",
            "description",
            "organiser",
            "official_url",
            "registration_url",
            "location",
            "format",
            "registration_open_date",
            "registration_deadline",
            "event_start_date",
            "event_end_date",
            "status",
            "confidence_score",
            "relevance_score",
            "first_seen_at",
            "last_seen_at",
            "created_at",
            "updated_at",
        },
        "competition_evidence": {
            "id",
            "competition_id",
            "source_id",
            "page_url",
            "evidence_type",
            "extracted_text",
            "content_hash",
            "observed_at",
        },
        "crawl_runs": {
            "id",
            "source_id",
            "run_type",
            "status",
            "pages_fetched",
            "candidates_found",
            "error_message",
            "started_at",
            "finished_at",
        },
    }
    for table, columns in expected.items():
        assert set(Base.metadata.tables[table].columns.keys()) == columns, table


def test_foreign_keys_and_delete_rules():
    def fks(table: str) -> dict[str, tuple[str, str | None]]:
        return {
            fk.parent.name: (fk.column.table.name, fk.ondelete)
            for fk in Base.metadata.tables[table].foreign_keys
        }

    assert fks("competition_evidence") == {
        "competition_id": ("competitions", "CASCADE"),
        "source_id": ("sources", "SET NULL"),
    }
    assert fks("crawl_runs") == {"source_id": ("sources", "SET NULL")}


def test_uniqueness_constraints_prevent_duplicates():
    def unique_sets(table: str) -> set[tuple[str, ...]]:
        t = Base.metadata.tables[table]
        sets = {
            tuple(c.name for c in con.columns)
            for con in t.constraints
            if con.__class__.__name__ == "UniqueConstraint"
        }
        sets |= {tuple(c.name for c in ix.columns) for ix in t.indexes if ix.unique}
        sets |= {(c.name,) for c in t.columns if c.unique}
        return sets

    assert ("base_url",) in unique_sets("sources")
    assert ("slug",) in unique_sets("competitions")
    assert ("competition_id", "content_hash") in unique_sets("competition_evidence")


def test_lookup_indexes_exist():
    def indexed(table: str) -> set[tuple[str, ...]]:
        return {tuple(c.name for c in ix.columns) for ix in Base.metadata.tables[table].indexes}

    assert ("status", "registration_deadline") in indexed("competitions")
    assert ("category", "status") in indexed("competitions")
    assert ("source_id", "started_at") in indexed("crawl_runs")
    assert ("is_active", "source_type") in indexed("sources")


def test_relationships():
    assert set(inspect(Source).relationships.keys()) == {"crawl_runs", "evidence"}
    assert set(inspect(Competition).relationships.keys()) == {"evidence"}
    assert inspect(Competition).relationships["evidence"].cascade.delete_orphan
    assert inspect(CompetitionEvidence).relationships["competition"].mapper.class_ is Competition
    assert inspect(CrawlRun).relationships["source"].mapper.class_ is Source


def test_in_memory_relationship_wiring():
    competition = Competition(title="AI Challenge", slug="ai-challenge")
    evidence = CompetitionEvidence(
        page_url="https://x.test", evidence_type="manual", content_hash="0" * 64
    )
    competition.evidence.append(evidence)
    assert evidence.competition is competition


def test_mysql_ddl_uses_utf8mb4_innodb():
    for table in Base.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=mysql.dialect()))
        assert "ENGINE=InnoDB" in ddl
        assert "CHARSET=utf8mb4" in ddl


def test_enums_stored_as_values():
    column = Base.metadata.tables["competitions"].c.status
    assert column.type.enums == [s.value for s in CompetitionStatus]
    assert (
        Base.metadata.tables["sources"].c.trust_level.server_default.arg
        == TrustLevel.UNVERIFIED.value
    )
    assert len(CompetitionCategory) == 7


def test_schema_sql_matches_models():
    assert SCHEMA_FILE.read_text() == render_schema(), (
        "sql/schema.sql is stale; run: python -m scripts.generate_schema_sql > sql/schema.sql"
    )
