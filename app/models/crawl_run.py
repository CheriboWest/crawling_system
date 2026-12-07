from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Text, text
from sqlalchemy.dialects.mysql import BIGINT, INTEGER
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import MYSQL_TABLE_ARGS, UTC_DATETIME, Base, enum_column
from app.models.enums import CrawlRunStatus, CrawlRunType

if TYPE_CHECKING:
    from app.models.source import Source


class CrawlRun(Base):
    """One execution of a crawler against a source."""

    __tablename__ = "crawl_runs"
    __table_args__ = (
        Index(None, "source_id", "started_at"),
        Index(None, "status", "started_at"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    # Nullable so future source-independent runs (e.g. keyword search) fit the same table.
    source_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    run_type: Mapped[CrawlRunType] = mapped_column(enum_column(CrawlRunType), nullable=False)
    status: Mapped[CrawlRunStatus] = mapped_column(
        enum_column(CrawlRunStatus),
        nullable=False,
        default=CrawlRunStatus.RUNNING,
        server_default=CrawlRunStatus.RUNNING.value,
    )
    pages_fetched: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), nullable=False, default=0, server_default=text("0")
    )
    candidates_found: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), nullable=False, default=0, server_default=text("0")
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    finished_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME, nullable=True)

    source: Mapped[Source | None] = relationship(back_populates="crawl_runs")

    def __repr__(self) -> str:
        return f"CrawlRun(id={self.id!r}, source_id={self.source_id!r}, status={self.status!r})"
