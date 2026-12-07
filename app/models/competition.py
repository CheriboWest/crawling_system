from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import BIGINT, MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import MYSQL_TABLE_ARGS, UTC_DATETIME, Base, TimestampMixin, enum_column
from app.models.enums import (
    CompetitionCategory,
    CompetitionFormat,
    CompetitionStatus,
    EvidenceType,
)

if TYPE_CHECKING:
    from app.models.source import Source


class Competition(TimestampMixin, Base):
    """A competition, deduplicated across sources by ``slug``."""

    __tablename__ = "competitions"
    __table_args__ = (
        CheckConstraint(
            "confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)",
            name="confidence_score_range",
        ),
        CheckConstraint(
            "relevance_score IS NULL OR (relevance_score >= 0 AND relevance_score <= 1)",
            name="relevance_score_range",
        ),
        CheckConstraint(
            "event_end_date IS NULL OR event_start_date IS NULL "
            "OR event_end_date >= event_start_date",
            name="event_dates_order",
        ),
        Index(None, "status", "registration_deadline"),
        Index(None, "category", "status"),
        Index(None, "last_seen_at"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    # Stable, URL-safe identity used to merge sightings of the same competition.
    slug: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    # Nullable until classified (classification is a later phase).
    category: Mapped[CompetitionCategory | None] = mapped_column(
        enum_column(CompetitionCategory, length=40), nullable=True
    )
    description: Mapped[str | None] = mapped_column(MEDIUMTEXT, nullable=True)
    organiser: Mapped[str | None] = mapped_column(String(255), nullable=True)
    official_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    registration_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    format: Mapped[CompetitionFormat] = mapped_column(
        enum_column(CompetitionFormat),
        nullable=False,
        default=CompetitionFormat.UNKNOWN,
        server_default=CompetitionFormat.UNKNOWN.value,
    )
    registration_open_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    registration_deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    event_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    event_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[CompetitionStatus] = mapped_column(
        enum_column(CompetitionStatus),
        nullable=False,
        default=CompetitionStatus.UNKNOWN,
        server_default=CompetitionStatus.UNKNOWN.value,
    )
    # Scores are fractions in [0, 1]; NULL means "not yet scored".
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    relevance_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )

    evidence: Mapped[list[CompetitionEvidence]] = relationship(
        back_populates="competition",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="CompetitionEvidence.observed_at",
    )

    def __repr__(self) -> str:
        return f"Competition(id={self.id!r}, slug={self.slug!r})"


class CompetitionEvidence(Base):
    """A snapshot of source content that supports a competition's data.

    Rows are immutable observations, so there is no ``updated_at``.
    """

    __tablename__ = "competition_evidence"
    __table_args__ = (
        # The same content observed again for the same competition is not re-stored.
        UniqueConstraint("competition_id", "content_hash"),
        Index(None, "source_id", "observed_at"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    competition_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("competitions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Nullable: manual evidence has no source; deleting a source keeps its evidence.
    source_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    page_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    evidence_type: Mapped[EvidenceType] = mapped_column(enum_column(EvidenceType), nullable=False)
    extracted_text: Mapped[str | None] = mapped_column(MEDIUMTEXT, nullable=True)
    # Hex SHA-256 of the normalised content.
    content_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )

    competition: Mapped[Competition] = relationship(back_populates="evidence")
    source: Mapped[Source | None] = relationship(back_populates="evidence")

    def __repr__(self) -> str:
        return (
            f"CompetitionEvidence(id={self.id!r}, competition_id={self.competition_id!r}, "
            f"content_hash={self.content_hash!r})"
        )
