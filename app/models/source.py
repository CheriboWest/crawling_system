from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Index, String, Text, text
from sqlalchemy.dialects.mysql import BIGINT, SMALLINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import MYSQL_TABLE_ARGS, Base, TimestampMixin, enum_column
from app.models.enums import SourceType, TrustLevel

if TYPE_CHECKING:
    from app.models.competition import CompetitionEvidence
    from app.models.crawl_run import CrawlRun


class Source(TimestampMixin, Base):
    """A website or feed that may announce competitions."""

    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint("crawl_frequency_hours BETWEEN 1 AND 8760", name="crawl_frequency_range"),
        Index(None, "is_active", "source_type"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Unique: one registry entry per site/feed root. 512 chars * 4 bytes fits InnoDB's
    # 3072-byte index limit.
    base_url: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    source_type: Mapped[SourceType] = mapped_column(enum_column(SourceType), nullable=False)
    region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    trust_level: Mapped[TrustLevel] = mapped_column(
        enum_column(TrustLevel),
        nullable=False,
        default=TrustLevel.UNVERIFIED,
        server_default=TrustLevel.UNVERIFIED.value,
    )
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True, server_default=text("1"))
    crawl_frequency_hours: Mapped[int] = mapped_column(
        SMALLINT(unsigned=True), nullable=False, default=24, server_default=text("24")
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    crawl_runs: Mapped[list[CrawlRun]] = relationship(back_populates="source", passive_deletes=True)
    evidence: Mapped[list[CompetitionEvidence]] = relationship(
        back_populates="source", passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"Source(id={self.id!r}, name={self.name!r}, base_url={self.base_url!r})"
