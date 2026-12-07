"""Enumerations shared by models, schemas and services.

Stored in the database as VARCHAR values (see ``app.db.base.enum_column``).
"""

from enum import StrEnum


class SourceType(StrEnum):
    OFFICIAL_WEBSITE = "official_website"
    UNIVERSITY = "university"
    GOVERNMENT = "government"
    STARTUP_ECOSYSTEM = "startup_ecosystem"
    AGGREGATOR = "aggregator"
    TECH_COMMUNITY = "tech_community"
    NEWS_MEDIA = "news_media"
    OTHER = "other"


class TrustLevel(StrEnum):
    """How much a source's claims can be relied upon without corroboration."""

    HIGH = "high"  # official organisers, government, universities
    MEDIUM = "medium"  # established ecosystem organisations / aggregators
    LOW = "low"  # community posts, unmoderated listings
    UNVERIFIED = "unverified"  # not yet reviewed by an operator


class CompetitionCategory(StrEnum):
    HACKATHON = "hackathon"
    AI_TECHNOLOGY = "ai_technology"
    STARTUP_ENTREPRENEURSHIP = "startup_entrepreneurship"
    INNOVATION_CHALLENGE = "innovation_challenge"
    BUSINESS_IDEA = "business_idea"
    DESIGN_CREATIVE = "design_creative"
    SOCIAL_IMPACT_SUSTAINABILITY = "social_impact_sustainability"


class CompetitionStatus(StrEnum):
    UNKNOWN = "unknown"
    UPCOMING = "upcoming"  # announced, registration not yet open
    REGISTRATION_OPEN = "registration_open"
    REGISTRATION_CLOSED = "registration_closed"
    ONGOING = "ongoing"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class CompetitionFormat(StrEnum):
    UNKNOWN = "unknown"
    ONLINE = "online"
    IN_PERSON = "in_person"
    HYBRID = "hybrid"


class EvidenceType(StrEnum):
    HTML_PAGE = "html_page"
    RSS_ENTRY = "rss_entry"
    STRUCTURED_DATA = "structured_data"  # e.g. JSON-LD / schema.org Event
    MANUAL = "manual"  # entered or confirmed by an operator


class CrawlRunType(StrEnum):
    SCHEDULED = "scheduled"
    MANUAL = "manual"
    TEST = "test"


class CrawlRunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"  # finished, but some fetches failed
    FAILED = "failed"
