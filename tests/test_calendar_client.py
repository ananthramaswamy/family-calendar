import inspect
from unittest.mock import MagicMock

import httplib2
import pytest
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError

from app.calendar_client import CalendarClient, CalendarError
from app.schemas import EventIn, EventPatch

CAL = "family-cal-id"
TIMED = dict(
    title="Dentist",
    start="2026-12-01T09:00:00-05:00",
    end="2026-12-01T10:00:00-05:00",
    time_zone="America/New_York",
)


FAMILY = ("mom@gmail.com", "dad@gmail.com")


def make_client():
    service = MagicMock()
    service.events.return_value.get.return_value.execute.return_value = {}
    return CalendarClient(service, CAL, family_emails=FAMILY), service


def events_api(service):
    return service.events.return_value


def http_error(status):
    return HttpError(httplib2.Response({"status": status}), b'{"error": {"message": "boom"}}')


# ---------- list ----------

def test_list_uses_configured_calendar_and_params():
    client, service = make_client()
    events_api(service).list.return_value.execute.return_value = {"items": []}
    client.list_events("2026-12-01T00:00:00Z", "2026-12-08T00:00:00Z")
    kwargs = events_api(service).list.call_args.kwargs
    assert kwargs["calendarId"] == CAL
    assert kwargs["timeMin"] == "2026-12-01T00:00:00Z"
    assert kwargs["timeMax"] == "2026-12-08T00:00:00Z"
    assert kwargs["singleEvents"] is True
    assert kwargs["orderBy"] == "startTime"
    assert kwargs["maxResults"] == 250


def test_list_follows_pagination():
    client, service = make_client()
    page1 = {"items": [{"id": "a", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}], "nextPageToken": "T2"}
    page2 = {"items": [{"id": "b", "start": {"date": "2026-12-03"}, "end": {"date": "2026-12-04"}}]}
    events_api(service).list.return_value.execute.side_effect = [page1, page2]
    result = client.list_events("a", "b")
    assert [e["id"] for e in result] == ["a", "b"]
    assert events_api(service).list.call_args_list[1].kwargs["pageToken"] == "T2"


def test_list_normalizes_timed_and_all_day():
    client, service = make_client()
    events_api(service).list.return_value.execute.return_value = {
        "items": [
            {
                "id": "t1",
                "summary": "Dentist",
                "location": "Main St",
                "description": "bring card",
                "start": {"dateTime": "2026-12-01T09:00:00-05:00"},
                "end": {"dateTime": "2026-12-01T10:00:00-05:00"},
                "attendees": [{"email": "mom@gmail.com"}, {"email": "dad@gmail.com"}],
                "extendedProperties": {"shared": {"created_by": "mom@gmail.com"}},
            },
            {"id": "d1", "summary": "Birthday", "start": {"date": "2026-12-05"}, "end": {"date": "2026-12-06"}},
        ]
    }
    timed, allday = client.list_events("a", "b")
    assert timed == {
        "id": "t1",
        "title": "Dentist",
        "start": "2026-12-01T09:00:00-05:00",
        "end": "2026-12-01T10:00:00-05:00",
        "allDay": False,
        "location": "Main St",
        "notes": "bring card",
        "attendees": ["mom@gmail.com", "dad@gmail.com"],
        "createdBy": "mom@gmail.com",
    }
    assert allday["allDay"] is True
    assert allday["start"] == "2026-12-05" and allday["end"] == "2026-12-06"
    assert allday["location"] == "" and allday["notes"] == "" and allday["attendees"] == []


def test_list_event_without_title_or_extended_props():
    client, service = make_client()
    events_api(service).list.return_value.execute.return_value = {
        "items": [{"id": "x", "start": {"dateTime": "2026-12-01T09:00:00Z"}, "end": {"dateTime": "2026-12-01T10:00:00Z"}}]
    }
    (ev,) = client.list_events("a", "b")
    assert ev["title"] == "(No title)"
    assert ev["createdBy"] is None


def test_list_skips_cancelled_instances():
    client, service = make_client()
    events_api(service).list.return_value.execute.return_value = {
        "items": [
            {"id": "gone", "status": "cancelled"},
            {"id": "ok", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}},
        ]
    }
    assert [e["id"] for e in client.list_events("a", "b")] == ["ok"]


def test_list_recurring_instance_included():
    client, service = make_client()
    events_api(service).list.return_value.execute.return_value = {
        "items": [
            {
                "id": "series_20261201T140000Z",
                "recurringEventId": "series",
                "summary": "Soccer",
                "start": {"dateTime": "2026-12-01T09:00:00-05:00", "timeZone": "America/New_York"},
                "end": {"dateTime": "2026-12-01T10:00:00-05:00"},
            }
        ]
    }
    (ev,) = client.list_events("a", "b")
    assert ev["id"] == "series_20261201T140000Z" and ev["title"] == "Soccer"


# ---------- create ----------

def test_create_body_and_calendar_id():
    client, service = make_client()
    events_api(service).insert.return_value.execute.return_value = {
        "id": "new", "summary": "Dentist",
        "start": {"dateTime": TIMED["start"]}, "end": {"dateTime": TIMED["end"]},
    }
    event = EventIn(**TIMED, location="Main St", notes="bring card", attendees=["dad@gmail.com"])
    result = client.create_event(event, created_by="mom@gmail.com")
    kwargs = events_api(service).insert.call_args.kwargs
    assert kwargs["calendarId"] == CAL
    body = kwargs["body"]
    assert body["summary"] == "Dentist"
    assert body["location"] == "Main St"
    assert body["description"] == "bring card"
    assert body["start"] == {"dateTime": TIMED["start"], "timeZone": "America/New_York"}
    assert body["end"] == {"dateTime": TIMED["end"], "timeZone": "America/New_York"}
    assert body["attendees"] == [{"email": "dad@gmail.com"}]
    assert result["id"] == "new"


def test_create_all_day_uses_date():
    client, service = make_client()
    events_api(service).insert.return_value.execute.return_value = {"id": "n", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}
    client.create_event(EventIn(title="B", all_day=True, start="2026-12-01", end="2026-12-02"), "mom@gmail.com")
    body = events_api(service).insert.call_args.kwargs["body"]
    assert body["start"] == {"date": "2026-12-01"}
    assert body["end"] == {"date": "2026-12-02"}


def test_create_marks_creator():
    client, service = make_client()
    events_api(service).insert.return_value.execute.return_value = {"id": "n", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}
    client.create_event(EventIn(**TIMED), "mom@gmail.com")
    body = events_api(service).insert.call_args.kwargs["body"]
    assert body["extendedProperties"] == {"shared": {"created_by": "mom@gmail.com"}}


def test_create_sends_invites_to_attendees():
    # New events notify the people tagged under "who's going" (Google emails them an invitation).
    client, service = make_client()
    events_api(service).insert.return_value.execute.return_value = {"id": "n", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}
    client.create_event(EventIn(**TIMED, attendees=["dad@gmail.com"]), "mom@gmail.com")
    assert events_api(service).insert.call_args.kwargs["sendUpdates"] == "all"


# ---------- update ----------

def patch_call(service):
    return events_api(service).patch.call_args.kwargs


def test_update_sends_only_provided_fields():
    client, service = make_client()
    events_api(service).patch.return_value.execute.return_value = {"id": "e1", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}
    client.update_event("e1", EventPatch(title="New"))
    kwargs = patch_call(service)
    assert kwargs["calendarId"] == CAL and kwargs["eventId"] == "e1"
    assert kwargs["body"] == {"summary": "New"}
    assert kwargs["sendUpdates"] == "all"  # invited family members get the change notice


def test_update_never_touches_created_by():
    client, service = make_client()
    events_api(service).patch.return_value.execute.return_value = {"id": "e1", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}
    client.update_event("e1", EventPatch(title="x", notes="y", location="z", attendees=["a@b.com"]))
    assert "extendedProperties" not in patch_call(service)["body"]


def test_update_clearing_fields_sends_empty_values():
    client, service = make_client()
    events_api(service).patch.return_value.execute.return_value = {"id": "e1", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}
    client.update_event("e1", EventPatch(location="", attendees=[]))
    assert patch_call(service)["body"] == {"location": "", "attendees": []}


def test_update_time_group():
    client, service = make_client()
    events_api(service).patch.return_value.execute.return_value = {"id": "e1", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}
    client.update_event("e1", EventPatch(all_day=True, start="2026-12-01", end="2026-12-02"))
    # explicit nulls so switching a timed event to all-day clears dateTime/timeZone
    assert patch_call(service)["body"] == {
        "start": {"date": "2026-12-01", "dateTime": None, "timeZone": None},
        "end": {"date": "2026-12-02", "dateTime": None, "timeZone": None},
    }


def test_update_to_timed_clears_date():
    client, service = make_client()
    events_api(service).patch.return_value.execute.return_value = {"id": "e1", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}
    client.update_event("e1", EventPatch(all_day=False, time_zone="America/New_York", start=TIMED["start"], end=TIMED["end"]))
    assert patch_call(service)["body"] == {
        "start": {"dateTime": TIMED["start"], "timeZone": "America/New_York", "date": None},
        "end": {"dateTime": TIMED["end"], "timeZone": "America/New_York", "date": None},
    }


# ---------- delete ----------

def test_delete_calls_delete_with_calendar_id():
    client, service = make_client()
    assert client.delete_event("e1") is None
    kwargs = events_api(service).delete.call_args.kwargs
    assert kwargs["calendarId"] == CAL and kwargs["eventId"] == "e1"
    assert kwargs["sendUpdates"] == "all"  # invited family members get the cancellation


# ---------- errors ----------

@pytest.mark.parametrize("google,ours", [(401, 401), (403, 403), (404, 404), (410, 404), (400, 422), (500, 502), (429, 502)])
def test_http_errors_mapped(google, ours):
    client, service = make_client()
    events_api(service).list.return_value.execute.side_effect = http_error(google)
    with pytest.raises(CalendarError) as exc:
        client.list_events("a", "b")
    assert exc.value.status == ours


def test_refresh_error_is_401():
    client, service = make_client()
    events_api(service).delete.return_value.execute.side_effect = RefreshError("invalid_grant")
    with pytest.raises(CalendarError) as exc:
        client.delete_event("e1")
    assert exc.value.status == 401


def test_error_message_does_not_leak_google_body():
    client, service = make_client()
    events_api(service).list.return_value.execute.side_effect = http_error(500)
    with pytest.raises(CalendarError) as exc:
        client.list_events("a", "b")
    assert "boom" not in exc.value.message


# ---------- lock / tokens ----------

def test_no_method_accepts_calendar_id():
    for name in ("list_events", "create_event", "update_event", "delete_event"):
        params = inspect.signature(getattr(CalendarClient, name)).parameters
        assert not [p for p in params if "calendar" in p.lower()], name


def test_tokens_from_credentials():
    creds = MagicMock(token="acc", refresh_token="ref")
    client = CalendarClient(MagicMock(), CAL, credentials=creds)
    assert client.tokens() == {"access_token": "acc", "refresh_token": "ref"}
    creds.token = "acc2"
    assert client.tokens()["access_token"] == "acc2"


def test_build_calendar_client_wires_credentials(settings, monkeypatch):
    from app import calendar_client as cc

    captured = {}

    def fake_build(api, version, credentials=None, cache_discovery=None):
        captured.update(api=api, version=version, credentials=credentials, cache_discovery=cache_discovery)
        return MagicMock()

    monkeypatch.setattr(cc, "build", fake_build)
    client = cc.build_calendar_client(settings, {"access_token": "acc", "refresh_token": "ref"})
    creds = captured["credentials"]
    assert (captured["api"], captured["version"], captured["cache_discovery"]) == ("calendar", "v3", False)
    assert creds.token == "acc" and creds.refresh_token == "ref"
    assert creds.client_id == "client-id" and creds.client_secret == "client-secret"
    assert creds.token_uri == "https://oauth2.googleapis.com/token"
    assert list(creds.scopes) == ["https://www.googleapis.com/auth/calendar.events"]
    assert client.tokens() == {"access_token": "acc", "refresh_token": "ref"}


# ---------- review fixes: attendees merge, lower-casing, network errors ----------

def stored(service, attendees):
    events_api(service).get.return_value.execute.return_value = {"id": "e1", "attendees": attendees}
    events_api(service).patch.return_value.execute.return_value = {"id": "e1", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}


def test_normalize_lowercases_attendee_emails():
    client, service = make_client()
    events_api(service).list.return_value.execute.return_value = {
        "items": [{"id": "x", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}, "attendees": [{"email": "Mom@Gmail.com"}]}]
    }
    assert client.list_events("a", "b")[0]["attendees"] == ["mom@gmail.com"]


def test_update_attendees_preserves_outside_guests_and_responses():
    client, service = make_client()
    coach = {"email": "coach@club.org", "responseStatus": "accepted"}
    dad = {"email": "dad@gmail.com", "responseStatus": "accepted"}
    stored(service, [coach, dad])
    client.update_event("e1", EventPatch(attendees=["mom@gmail.com", "dad@gmail.com"]))
    assert patch_call(service)["body"]["attendees"] == [coach, {"email": "mom@gmail.com"}, dad]  # outsiders, then family in requested order
    get_kwargs = events_api(service).get.call_args.kwargs
    assert get_kwargs["calendarId"] == CAL and get_kwargs["eventId"] == "e1"


def test_update_attendees_matches_stored_emails_case_insensitively():
    client, service = make_client()
    mom = {"email": "Mom@Gmail.com", "responseStatus": "tentative"}
    stored(service, [mom])
    client.update_event("e1", EventPatch(attendees=["mom@gmail.com"]))
    assert patch_call(service)["body"]["attendees"] == [mom]


def test_update_removing_family_attendees_keeps_outsiders():
    client, service = make_client()
    coach = {"email": "coach@club.org"}
    stored(service, [coach, {"email": "dad@gmail.com"}])
    client.update_event("e1", EventPatch(attendees=[]))
    assert patch_call(service)["body"]["attendees"] == [coach]


def test_update_without_attendees_does_not_fetch_the_event():
    client, service = make_client()
    stored(service, [])
    client.update_event("e1", EventPatch(title="x"))
    events_api(service).get.assert_not_called()


def test_update_fetch_errors_are_mapped():
    client, service = make_client()
    events_api(service).get.return_value.execute.side_effect = http_error(404)
    with pytest.raises(CalendarError) as exc:
        client.update_event("e1", EventPatch(attendees=[]))
    assert exc.value.status == 404


def test_build_calendar_client_passes_family_emails(settings, monkeypatch):
    from app import calendar_client as cc

    monkeypatch.setattr(cc, "build", lambda *a, **k: MagicMock())
    client = cc.build_calendar_client(settings, {"access_token": "a", "refresh_token": "r"})
    assert client._family_emails == settings.family_emails


@pytest.mark.parametrize(
    "exc",
    [
        TransportError("token endpoint unreachable SECRET-DETAIL"),
        httplib2.ServerNotFoundError("dns SECRET-DETAIL"),
        TimeoutError("SECRET-DETAIL"),
        ConnectionResetError("SECRET-DETAIL"),
    ],
    ids=["transport", "httplib2", "timeout", "reset"],
)
def test_network_errors_are_502_not_500(exc):
    client, service = make_client()
    events_api(service).list.return_value.execute.side_effect = exc
    with pytest.raises(CalendarError) as err:
        client.list_events("a", "b")
    assert err.value.status == 502 and "SECRET-DETAIL" not in err.value.message
