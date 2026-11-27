import pytest

from app.config import Settings


@pytest.fixture
def settings() -> Settings:
    return Settings(
        google_client_id="client-id",
        google_client_secret="client-secret",
        session_secret="s" * 40,
        family_calendar_id="family-cal-id",
        family_emails=("mom@gmail.com", "dad@gmail.com"),
        app_base_url="http://localhost:8000",
    )


# ---------- session / app helpers (Task 5) ----------
import base64
import json

from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner

from app.security import TokenBox

SESSION_COOKIE = "family_session"
GOOD_TOKENS = {"access_token": "ya29.ACCESS-SECRET", "refresh_token": "1//REFRESH-SECRET"}


def session_cookie(settings, email, name="Test User", csrf="csrf-token", tokens=None, **extra) -> str:
    """Build a valid Starlette session cookie value (same encoding SessionMiddleware uses)."""
    data = {
        "email": email,
        "name": name,
        "csrf": csrf,
        "tokens": TokenBox(settings.session_secret).seal(tokens or GOOD_TOKENS),
        **extra,
    }
    payload = base64.b64encode(json.dumps(data).encode())
    return TimestampSigner(settings.session_secret).sign(payload).decode()


def decode_session_cookie(value: str) -> dict:
    payload = value.split(".")[0]
    return json.loads(base64.b64decode(payload + "=" * (-len(payload) % 4)))


@pytest.fixture
def app_client(settings):
    from app.main import create_app

    app = create_app(settings, calendar_factory=lambda s, t: None)
    return TestClient(app, base_url=settings.app_base_url, follow_redirects=False)


def sign_in(client, settings, email="mom@gmail.com", **kw):
    set_session(client, session_cookie(settings, email, **kw))


def set_session(client, value):
    """Put a cookie in the jar scoped like the real one, so server deletions take effect."""
    from urllib.parse import urlsplit

    host = urlsplit(str(client.base_url)).hostname
    if "." not in host:  # http.cookiejar treats dotless hosts as "<host>.local"
        host += ".local"
    client.cookies.set(SESSION_COOKIE, value, domain=host, path="/")


# ---------- fake calendar (Task 6) ----------
class FakeCalendar:
    """Stands in for CalendarClient. Records every call and the calendar id it is bound to."""

    def __init__(self, calendar_id="family-cal-id"):
        self.calendar_id = calendar_id
        self.calls: list[tuple] = []
        self.events: list[dict] = []
        self.fail_with = None
        self._tokens = {"access_token": GOOD_TOKENS["access_token"], "refresh_token": GOOD_TOKENS["refresh_token"]}

    def set_tokens(self, tokens):
        self._tokens = tokens

    def tokens(self):
        return dict(self._tokens)

    def _record(self, *call):
        self.calls.append(call)
        if self.fail_with:
            raise self.fail_with

    def _event(self, event_id="evt1", title="Thing", created_by=None):
        return {
            "id": event_id, "title": title, "start": "2026-12-01T09:00:00-05:00",
            "end": "2026-12-01T10:00:00-05:00", "allDay": False, "location": "",
            "notes": "", "attendees": [], "createdBy": created_by,
        }

    def list_events(self, time_min, time_max):
        self._record("list", time_min, time_max)
        return self.events

    def create_event(self, event, created_by):
        self._record("create", event, created_by)
        return self._event("new1", event.title, created_by)

    def update_event(self, event_id, patch):
        self._record("update", event_id, patch)
        return self._event(event_id, patch.title or "Thing")

    def delete_event(self, event_id):
        self._record("delete", event_id)


@pytest.fixture
def calendar():
    return FakeCalendar()


@pytest.fixture
def api(settings, calendar):
    """Signed-in client (mom) whose app uses the FakeCalendar. Sends Origin + CSRF headers by default."""
    from app.main import create_app

    captured = {}

    def factory(s, tokens):
        captured["tokens"] = tokens
        captured["settings"] = s
        return calendar

    app = create_app(settings, calendar_factory=factory)
    client = TestClient(app, base_url=settings.app_base_url, follow_redirects=False)
    sign_in(client, settings, email="mom@gmail.com")
    client.captured = captured
    client.write_headers = {"Origin": settings.app_base_url, "X-CSRF-Token": "csrf-token"}
    return client
