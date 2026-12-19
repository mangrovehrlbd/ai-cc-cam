from datetime import datetime
from typing import Annotated, Generic, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.utils.time import ensure_utc

T = TypeVar("T")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
    pages: int


class Message(BaseModel):
    message: str


class PageParams(BaseModel):
    page: int = Field(1, ge=1)
    page_size: int = Field(25, ge=1, le=200)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def _require_tz(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("timestamp must include a timezone offset (e.g. 2026-01-01T09:00:00+06:00)")
    return ensure_utc(value)


# Timestamps from clients must be timezone-aware; they are normalised to UTC.
AwareDatetime = Annotated[datetime, AfterValidator(_require_tz)]

NonEmptyStr = Annotated[str, Field(min_length=1, max_length=255)]
