from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.models.enums import SourceType, TrustLevel


class SourceCreate(BaseModel):
    """Validated input for registering a source."""

    name: str = Field(min_length=1, max_length=255)
    base_url: HttpUrl
    source_type: SourceType
    region: str | None = Field(default=None, max_length=100)
    trust_level: TrustLevel = TrustLevel.UNVERIFIED
    is_active: bool = True
    crawl_frequency_hours: int = Field(default=24, ge=1, le=8760)
    notes: str | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value

    @field_validator("base_url")
    @classmethod
    def _limit_url_length(cls, value: HttpUrl) -> HttpUrl:
        if len(str(value)) > 512:
            raise ValueError("base_url must be at most 512 characters")
        return value

    def normalised_base_url(self) -> str:
        """Canonical form used for uniqueness: no fragment, no trailing slash."""
        url = str(self.base_url).split("#", 1)[0]
        return url.rstrip("/")


class SourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    base_url: str
    source_type: SourceType
    region: str | None
    trust_level: TrustLevel
    is_active: bool
    crawl_frequency_hours: int
    notes: str | None
    created_at: datetime
    updated_at: datetime
