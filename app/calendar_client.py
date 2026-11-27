"""The only module that talks to Google Calendar.

The client is bound to one calendar id at construction; no method accepts a
calendar id, so request data can never choose which calendar is touched.
"""
from __future__ import annotations

from typing import Callable, TypeVar

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.config import Settings
from app.schemas import EventIn, EventPatch

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
TOKEN_URI = "https://oauth2.googleapis.com/token"
NO_TITLE = "(No title)"

T = TypeVar("T")


class CalendarError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


_MESSAGES = {
    401: "Your Google sign-in expired. Please sign in again.",
    403: "Google says you don't have permission to change this calendar.",
    404: "That event no longer exists.",
    422: "Google rejected the event details.",
    502: "Google Calendar is unavailable right now. Please try again.",
}


def _error(status: int) -> CalendarError:
    return CalendarError(status, _MESSAGES[status])


def _call(fn: Callable[[], T]) -> T:
    try:
        return fn()
    except RefreshError:
        raise _error(401) from None
    except HttpError as exc:
        code = getattr(exc.resp, "status", 500)
        mapped = {401: 401, 403: 403, 404: 404, 410: 404, 400: 422}.get(code, 502)
        raise _error(mapped) from None
    except (TransportError, httplib2.HttpLib2Error, OSError):
        # Google unreachable / timed out: not an auth problem, so keep the session and ask for a retry
        raise _error(502) from None


def _normalize(raw: dict) -> dict:
    start = raw.get("start") or {}
    end = raw.get("end") or {}
    shared = (raw.get("extendedProperties") or {}).get("shared") or {}
    return {
        "id": raw["id"],
        "title": raw.get("summary") or NO_TITLE,
        "start": start.get("dateTime") or start.get("date"),
        "end": end.get("dateTime") or end.get("date"),
        "allDay": "date" in start and "dateTime" not in start,
        "location": raw.get("location") or "",
        "notes": raw.get("description") or "",
        "attendees": [a["email"].lower() for a in raw.get("attendees") or [] if a.get("email")],
        "createdBy": shared.get("created_by"),
    }


def _time_body(all_day: bool, start: str, end: str, time_zone: str | None, *, clear_other: bool) -> dict:
    if all_day:
        s: dict = {"date": start}
        e: dict = {"date": end}
        if clear_other:
            s.update(dateTime=None, timeZone=None)
            e.update(dateTime=None, timeZone=None)
    else:
        s = {"dateTime": start, "timeZone": time_zone}
        e = {"dateTime": end, "timeZone": time_zone}
        if clear_other:
            s["date"] = None
            e["date"] = None
    return {"start": s, "end": e}


class CalendarClient:
    def __init__(self, service, calendar_id: str, credentials=None, family_emails: tuple[str, ...] = ()):
        self._service = service
        self._calendar_id = calendar_id
        self._credentials = credentials
        self._family_emails = tuple(family_emails)

    def list_events(self, time_min: str, time_max: str) -> list[dict]:
        events: list[dict] = []
        page_token = None
        while True:
            params = dict(
                calendarId=self._calendar_id,
                timeMin=time_min,
                timeMax=time_max,
                singleEvents=True,
                orderBy="startTime",
                maxResults=250,
            )
            if page_token:
                params["pageToken"] = page_token
            response = _call(lambda: self._service.events().list(**params).execute())
            for raw in response.get("items", []):
                if raw.get("status") == "cancelled" or not raw.get("start"):
                    continue
                events.append(_normalize(raw))
            page_token = response.get("nextPageToken")
            if not page_token:
                return events

    def create_event(self, event: EventIn, created_by: str) -> dict:
        body = {
            "summary": event.title,
            "location": event.location,
            "description": event.notes,
            "attendees": [{"email": e} for e in event.attendees],
            "extendedProperties": {"shared": {"created_by": created_by}},
            **_time_body(event.all_day, event.start, event.end, event.time_zone, clear_other=False),
        }
        raw = _call(
            lambda: self._service.events()
            .insert(calendarId=self._calendar_id, body=body, sendUpdates="all")  # emails invited family members
            .execute()
        )
        return _normalize(raw)

    def update_event(self, event_id: str, patch: EventPatch) -> dict:
        body: dict = {}
        if patch.title is not None:
            body["summary"] = patch.title
        if patch.location is not None:
            body["location"] = patch.location
        if patch.notes is not None:
            body["description"] = patch.notes
        if patch.attendees is not None:
            body["attendees"] = self._merge_attendees(event_id, patch.attendees)
        if patch.start is not None:
            body.update(_time_body(patch.all_day, patch.start, patch.end, patch.time_zone, clear_other=True))
        raw = _call(
            lambda: self._service.events()
            .patch(calendarId=self._calendar_id, eventId=event_id, body=body, sendUpdates="all")
            .execute()
        )
        return _normalize(raw)

    def _merge_attendees(self, event_id: str, wanted: list[str]) -> list[dict]:
        """Replace only the family part of the guest list; outside guests (and everyone's RSVP) are kept."""
        existing = _call(
            lambda: self._service.events().get(calendarId=self._calendar_id, eventId=event_id).execute()
        ).get("attendees") or []
        family = set(self._family_emails)
        by_email = {a["email"].lower(): a for a in existing if a.get("email")}
        outsiders = [a for a in existing if (a.get("email") or "").lower() not in family]
        return outsiders + [by_email.get(e) or {"email": e} for e in wanted]

    def delete_event(self, event_id: str) -> None:
        _call(
            lambda: self._service.events()
            .delete(calendarId=self._calendar_id, eventId=event_id, sendUpdates="all")
            .execute()
        )

    def tokens(self) -> dict:
        creds = self._credentials
        return {
            "access_token": getattr(creds, "token", None),
            "refresh_token": getattr(creds, "refresh_token", None),
        }


def build_calendar_client(settings: Settings, tokens: dict) -> CalendarClient:
    credentials = Credentials(
        token=tokens.get("access_token"),
        refresh_token=tokens.get("refresh_token"),
        token_uri=TOKEN_URI,
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        scopes=[CALENDAR_SCOPE],
    )
    service = build("calendar", "v3", credentials=credentials, cache_discovery=False)
    return CalendarClient(service, settings.family_calendar_id, credentials, settings.family_emails)
