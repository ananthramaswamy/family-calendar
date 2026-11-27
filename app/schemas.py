"""Request validation for events.

Contract: all-day start/end are YYYY-MM-DD with an *exclusive* end (same as Google
and FullCalendar). Timed start/end are ISO 8601 datetimes with a UTC offset, plus an
IANA time_zone.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+$")
MAX_ATTENDEES = 20


def _parse_date(value: str) -> date:
    if len(value) != 10:
        raise ValueError("expected a YYYY-MM-DD date")
    return date.fromisoformat(value)


def _parse_datetime(value: str) -> datetime:
    if len(value) <= 10:
        raise ValueError("expected an ISO 8601 datetime with UTC offset")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("datetime must include a UTC offset")
    return parsed


def _check_time_group(all_day: bool, start: str, end: str, time_zone: str | None) -> None:
    try:
        if all_day:
            s, e = _parse_date(start), _parse_date(end)
        else:
            if not time_zone:
                raise ValueError("time_zone is required for timed events")
            s, e = _parse_datetime(start), _parse_datetime(end)
    except ValueError as exc:
        raise ValueError(str(exc)) from None
    if e <= s:
        raise ValueError("end must be after start")


def _check_time_zone(value: str | None) -> str | None:
    if value is None:
        return value
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError("unknown time zone") from None
    return value


def _clean_title(value: str | None) -> str | None:
    if value is None:
        return value
    value = value.strip()
    if not value:
        raise ValueError("title must not be empty")
    return value


def _clean_attendees(value: list[str] | None) -> list[str] | None:
    if value is None:
        return value
    seen: list[str] = []
    for item in value:
        email = item.strip().lower()
        if not EMAIL_RE.match(email):
            raise ValueError("attendees must be email addresses")
        if email not in seen:
            seen.append(email)
    return seen


class EventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(max_length=300)  # pre-strip guard; real limit below
    all_day: bool = False
    start: str
    end: str
    time_zone: str | None = None
    location: str = Field(default="", max_length=300)
    notes: str = Field(default="", max_length=5000)
    attendees: list[str] = Field(default_factory=list, max_length=MAX_ATTENDEES)

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = _clean_title(v)
        if len(v) > 200:
            raise ValueError("title must be at most 200 characters")
        return v

    @field_validator("time_zone")
    @classmethod
    def _tz(cls, v):
        return _check_time_zone(v)

    @field_validator("attendees")
    @classmethod
    def _attendees(cls, v):
        return _clean_attendees(v)

    @model_validator(mode="after")
    def _times(self):
        _check_time_group(self.all_day, self.start, self.end, self.time_zone)
        return self


class EventPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=300)
    all_day: bool | None = None
    start: str | None = None
    end: str | None = None
    time_zone: str | None = None
    location: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=5000)
    attendees: list[str] | None = Field(default=None, max_length=MAX_ATTENDEES)

    @field_validator("title")
    @classmethod
    def _title(cls, v):
        v = _clean_title(v)
        if v is not None and len(v) > 200:
            raise ValueError("title must be at most 200 characters")
        return v

    @field_validator("time_zone")
    @classmethod
    def _tz(cls, v):
        return _check_time_zone(v)

    @field_validator("attendees")
    @classmethod
    def _attendees(cls, v):
        return _clean_attendees(v)

    @model_validator(mode="after")
    def _times(self):
        group = (self.all_day, self.start, self.end)
        if all(g is None for g in group):
            return self
        if any(g is None for g in group):
            raise ValueError("all_day, start and end must be provided together")
        _check_time_group(self.all_day, self.start, self.end, self.time_zone)
        return self
