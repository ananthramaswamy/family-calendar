"""Local UI preview: runs the real app against an in-memory calendar. NOT part of the deployed app.

    .venv/bin/python scripts/dev_preview.py
    open http://127.0.0.1:8765/dev-login          (or /dev-login?as=dad@gmail.com)

The /dev-login route below exists only in this script and never in app/.
"""
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn  # noqa: E402
from fastapi import Query, Request  # noqa: E402
from fastapi.responses import RedirectResponse  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.security import TokenBox, new_csrf_token  # noqa: E402

PORT = 8765
SETTINGS = Settings(
    google_client_id="preview",
    google_client_secret="preview",
    session_secret="preview-secret-" + "x" * 30,
    family_calendar_id="preview-calendar",
    family_emails=("mom@gmail.com", "dad@gmail.com", "kid@gmail.com"),
    app_base_url=f"http://127.0.0.1:{PORT}",
)


class MemoryCalendar:
    def __init__(self):
        self.events: dict[str, dict] = {}
        now = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0)
        today = now.date()
        self._add("Dentist", now + timedelta(hours=2), now + timedelta(hours=3), "mom@gmail.com", location="Main St")
        self._add("Soccer practice", now + timedelta(days=1, hours=3), now + timedelta(days=1, hours=4, minutes=30), "dad@gmail.com", attendees=["kid@gmail.com"])
        self._add_all_day("Grandma visits", today + timedelta(days=2), today + timedelta(days=5), "mom@gmail.com")
        self._add_all_day("<b>bold</b> & <script>alert(1)</script>", today + timedelta(days=1), today + timedelta(days=2), "kid@gmail.com")
        self._add("(made in Google app)", now + timedelta(days=3), now + timedelta(days=3, hours=1), None)

    def _add(self, title, start, end, by, location="", attendees=()):
        i = uuid.uuid4().hex
        self.events[i] = dict(id=i, title=title, start=start.isoformat(), end=end.isoformat(), allDay=False,
                              location=location, notes="", attendees=list(attendees), createdBy=by)

    def _add_all_day(self, title, start, end, by):
        i = uuid.uuid4().hex
        self.events[i] = dict(id=i, title=title, start=start.isoformat(), end=end.isoformat(), allDay=True,
                              location="", notes="", attendees=[], createdBy=by)

    def tokens(self):
        return {"access_token": "preview", "refresh_token": "preview"}

    def list_events(self, time_min, time_max):
        return list(self.events.values())

    def create_event(self, e, created_by):
        i = uuid.uuid4().hex
        self.events[i] = dict(id=i, title=e.title, start=e.start, end=e.end, allDay=e.all_day, location=e.location,
                              notes=e.notes, attendees=e.attendees, createdBy=created_by)
        return self.events[i]

    def update_event(self, event_id, p):
        ev = self.events[event_id]
        for key, value in (("title", p.title), ("location", p.location), ("notes", p.notes), ("attendees", p.attendees)):
            if value is not None:
                ev[key] = value
        if p.start is not None:
            ev.update(start=p.start, end=p.end, allDay=p.all_day)
        return ev

    def delete_event(self, event_id):
        self.events.pop(event_id, None)


calendar = MemoryCalendar()
app = create_app(SETTINGS, calendar_factory=lambda s, t: calendar)


@app.get("/dev-login")
def dev_login(request: Request, as_: str = Query("mom@gmail.com", alias="as")):
    request.session.clear()
    request.session.update(
        email=as_, name=as_.split("@")[0].title(), csrf=new_csrf_token(),
        tokens=TokenBox(SETTINGS.session_secret).seal({"access_token": "preview", "refresh_token": "preview"}),
    )
    return RedirectResponse("/", status_code=303)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT)
