import pytest

from app.calendar_client import CalendarError
from tests.conftest import SESSION_COOKIE, decode_session_cookie, session_cookie, set_session, sign_in

TIMED = {
    "title": "Dentist",
    "start": "2026-12-01T09:00:00-05:00",
    "end": "2026-12-01T10:00:00-05:00",
    "time_zone": "America/New_York",
}
RANGE = {"from": "2026-11-29T00:00:00-05:00", "to": "2027-01-10T00:00:00-05:00"}


# ---------- auth ----------

def test_api_requires_login_401_json(app_client):
    r = app_client.get("/api/events", params=RANGE)
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/json")


def test_removed_user_403(api, settings):
    set_session(api, session_cookie(settings, "exmember@gmail.com"))
    r = api.get("/api/events", params=RANGE)
    assert r.status_code == 403


def test_removed_user_cannot_write(api, settings, calendar):
    set_session(api, session_cookie(settings, "exmember@gmail.com"))
    r = api.post("/api/events", json=TIMED, headers=api.write_headers)
    assert r.status_code == 403 and calendar.calls == []


# ---------- list ----------

def test_list_returns_events(api, calendar):
    calendar.events = [calendar._event("a", "Soccer")]
    r = api.get("/api/events", params=RANGE)
    assert r.status_code == 200
    assert r.json() == {"events": [calendar.events[0]]}
    kind, tmin, tmax = calendar.calls[0]
    assert kind == "list" and tmin.startswith("2026-11-29") and tmax.startswith("2027-01-10")


def test_list_builds_client_from_session_tokens(api, calendar):
    api.get("/api/events", params=RANGE)
    assert api.captured["tokens"] == {"access_token": "ya29.ACCESS-SECRET", "refresh_token": "1//REFRESH-SECRET"}


@pytest.mark.parametrize(
    "params",
    [
        {"from": "2026-12-01T00:00:00", "to": "2026-12-08T00:00:00"},  # naive
        {"from": "2026-12-08T00:00:00Z", "to": "2026-12-01T00:00:00Z"},  # to before from
        {"from": "2026-12-01T00:00:00Z", "to": "2026-12-01T00:00:00Z"},  # empty
        {"from": "2026-01-01T00:00:00Z", "to": "2027-06-01T00:00:00Z"},  # > 366 days
        {"from": "nonsense", "to": "2026-12-01T00:00:00Z"},
        {"to": "2026-12-01T00:00:00Z"},  # missing from
    ],
)
def test_list_range_validation(api, calendar, params):
    assert api.get("/api/events", params=params).status_code == 422
    assert calendar.calls == []


def test_list_ignores_calendar_id_query_param(api, calendar):
    api.get("/api/events", params={**RANGE, "calendarId": "someone-elses@gmail.com"})
    assert calendar.calendar_id == "family-cal-id"
    assert api.captured["settings"].family_calendar_id == "family-cal-id"
    assert all("someone-elses" not in str(c) for c in calendar.calls)


# ---------- create / calendar lock ----------

def test_create_returns_201_and_marks_creator(api, calendar):
    r = api.post("/api/events", json=TIMED, headers=api.write_headers)
    assert r.status_code == 201
    assert r.json()["id"] == "new1"
    kind, event, created_by = calendar.calls[0]
    assert kind == "create" and event.title == "Dentist" and created_by == "mom@gmail.com"


def test_create_uses_configured_calendar_only(api, calendar):
    api.post("/api/events", json=TIMED, headers=api.write_headers)
    assert calendar.calendar_id == "family-cal-id"
    assert api.captured["settings"].family_calendar_id == "family-cal-id"


def test_body_with_calendar_id_rejected_422(api, calendar):
    r = api.post("/api/events", json={**TIMED, "calendarId": "evil"}, headers=api.write_headers)
    assert r.status_code == 422 and calendar.calls == []
    r = api.patch("/api/events/e1", json={"calendarId": "evil"}, headers=api.write_headers)
    assert r.status_code == 422 and calendar.calls == []


def test_create_attendee_outside_allowlist_422(api, calendar):
    r = api.post("/api/events", json={**TIMED, "attendees": ["stranger@gmail.com"]}, headers=api.write_headers)
    assert r.status_code == 422 and calendar.calls == []


def test_create_attendee_inside_allowlist_ok_case_insensitive(api, calendar):
    r = api.post("/api/events", json={**TIMED, "attendees": ["DAD@gmail.com"]}, headers=api.write_headers)
    assert r.status_code == 201
    assert calendar.calls[0][1].attendees == ["dad@gmail.com"]


def test_create_invalid_payload_422(api, calendar):
    for bad in ({}, {**TIMED, "title": "  "}, {**TIMED, "end": TIMED["start"]}, {**TIMED, "title": "x" * 201}):
        assert api.post("/api/events", json=bad, headers=api.write_headers).status_code == 422
    assert calendar.calls == []


def test_hostile_title_passed_through_literally(api, calendar):
    api.post("/api/events", json={**TIMED, "title": "<img src=x onerror=alert(1)>"}, headers=api.write_headers)
    assert calendar.calls[0][1].title == "<img src=x onerror=alert(1)>"


# ---------- patch / delete ----------

def test_patch_updates(api, calendar):
    r = api.patch("/api/events/e1", json={"title": "New"}, headers=api.write_headers)
    assert r.status_code == 200 and r.json()["title"] == "New"
    kind, event_id, patch = calendar.calls[0]
    assert (kind, event_id, patch.title) == ("update", "e1", "New")


def test_patch_attendee_outside_allowlist_422(api, calendar):
    r = api.patch("/api/events/e1", json={"attendees": ["stranger@gmail.com"]}, headers=api.write_headers)
    assert r.status_code == 422 and calendar.calls == []


def test_delete_204(api, calendar):
    r = api.delete("/api/events/e1", headers=api.write_headers)
    assert r.status_code == 204 and r.content == b""
    assert calendar.calls == [("delete", "e1")]


# ---------- CSRF (Review Focus 4) ----------

def send(api, method, headers):
    kwargs = {"headers": headers}
    if method == "POST":
        return api.post("/api/events", json=TIMED, **kwargs)
    if method == "PATCH":
        return api.patch("/api/events/e1", json={"title": "x"}, **kwargs)
    return api.delete("/api/events/e1", **kwargs)


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://localhost:8000"},  # no CSRF token
        {"Origin": "http://localhost:8000", "X-CSRF-Token": "wrong"},
        {"X-CSRF-Token": "csrf-token"},  # no Origin
        {"Origin": "https://evil.com", "X-CSRF-Token": "csrf-token"},
        {"Origin": "http://localhost:8000.evil.com", "X-CSRF-Token": "csrf-token"},
    ],
    ids=["no-token", "wrong-token", "no-origin", "foreign-origin", "lookalike-origin"],
)
def test_forged_writes_rejected(api, calendar, method, headers):
    assert send(api, method, headers).status_code == 403
    assert calendar.calls == []


def test_csrf_not_required_for_reads(api):
    assert api.get("/api/events", params=RANGE).status_code == 200


# ---------- errors (Review Focus 1) ----------

def test_calendar_401_clears_session(api, calendar):
    calendar.fail_with = CalendarError(401, "Your Google sign-in expired. Please sign in again.")
    r = api.get("/api/events", params=RANGE)
    assert r.status_code == 401 and r.headers["content-type"].startswith("application/json")
    assert "expired" in r.json()["detail"]
    calendar.fail_with = None
    assert api.get("/api/events", params=RANGE).status_code == 401  # session gone


def test_expired_google_token_on_write_is_401_json(api, calendar):
    calendar.fail_with = CalendarError(401, "expired")
    r = api.post("/api/events", json=TIMED, headers=api.write_headers)
    assert r.status_code == 401


@pytest.mark.parametrize("status", [403, 404, 422])
def test_calendar_errors_passed_through(api, calendar, status):
    calendar.fail_with = CalendarError(status, "nope")
    r = api.delete("/api/events/e1", headers=api.write_headers)
    assert r.status_code == status and r.json()["detail"] == "nope"


def test_upstream_error_502(api, calendar):
    calendar.fail_with = CalendarError(502, "down")
    assert api.get("/api/events", params=RANGE).status_code == 502


def test_session_without_tokens_is_401(api, settings, calendar):
    # corrupt the sealed tokens
    value = session_cookie(settings, "mom@gmail.com")
    import base64, json
    from itsdangerous import TimestampSigner

    data = json.loads(base64.b64decode(value.split(".")[0] + "=="))
    data["tokens"] = "garbage"
    forged = TimestampSigner(settings.session_secret).sign(base64.b64encode(json.dumps(data).encode())).decode()
    set_session(api, forged)
    r = api.get("/api/events", params=RANGE)
    assert r.status_code == 401 and calendar.calls == []


def test_refreshed_tokens_persisted_to_session(api, calendar):
    calendar.set_tokens({"access_token": "ya29.NEW-ACCESS", "refresh_token": "1//REFRESH-SECRET"})
    r = api.get("/api/events", params=RANGE)
    header = r.headers["set-cookie"]
    value = header.split(f"{SESSION_COOKIE}=")[1].split(";")[0]
    assert "NEW-ACCESS" not in value  # still encrypted
    api.get("/api/events", params=RANGE)
    assert api.captured["tokens"]["access_token"] == "ya29.NEW-ACCESS"


def test_unchanged_tokens_do_not_rewrite_cookie(api):
    r = api.get("/api/events", params=RANGE)
    assert r.status_code == 200 and "set-cookie" not in r.headers


# ---------- rate limit ----------

def test_write_rate_limit_429_after_30(api, calendar):
    codes = [api.delete(f"/api/events/e{i}", headers=api.write_headers).status_code for i in range(31)]
    assert codes[:30] == [204] * 30
    assert codes[30] == 429
