from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response
from starlette.middleware.sessions import SessionMiddleware
from starlette.staticfiles import StaticFiles

from app.auth import User, build_oauth, get_user, make_auth_router, require_user_api
from app.calendar_client import CalendarClient, CalendarError, build_calendar_client
from app.config import Settings, load_settings
from app.schemas import EventIn, EventPatch
from app.security import RateLimiter, SecurityHeadersMiddleware, TokenBox, client_ip, csrf_ok, same_origin
from app.templating import BASE_DIR, templates

SESSION_COOKIE = "family_session"
SESSION_MAX_AGE = 7 * 24 * 60 * 60

CalendarFactory = Callable[[Settings, dict], CalendarClient]
MEMBER_COLORS = ("#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#be185d", "#65a30d")
MAX_RANGE = timedelta(days=366)
EVENT_ID = Path(max_length=1024, pattern=r"^[\w.@-]+$")


def _parse_range_bound(value: str, name: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace(" ", "+"))  # a raw "+" offset arrives as a space
    except ValueError:
        raise HTTPException(422, f"'{name}' must be an ISO 8601 datetime with a UTC offset") from None
    if parsed.tzinfo is None:
        raise HTTPException(422, f"'{name}' must include a UTC offset")
    return parsed


def _check_attendees(settings: Settings, attendees: list[str] | None) -> None:
    outsiders = [a for a in attendees or [] if not settings.is_allowed(a)]
    if outsiders:
        raise HTTPException(422, "Attendees must be family members.")


def _run_calendar(request: Request, fn: Callable[[CalendarClient], object]):
    """Build a Google client from the session's encrypted tokens, run fn, persist refreshed tokens."""
    settings: Settings = request.app.state.settings
    box = TokenBox(settings.session_secret)
    tokens = box.open(request.session.get("tokens") or "")
    if not tokens or not tokens.get("refresh_token"):
        request.session.clear()
        raise HTTPException(401, "Your sign-in expired. Please sign in again.")
    client = request.app.state.calendar_factory(settings, tokens)
    error: CalendarError | None = None
    result = None
    try:
        result = fn(client)
    except CalendarError as exc:
        error = exc
    if error is not None and error.status == 401:
        request.session.clear()
    else:
        fresh = {k: v for k, v in client.tokens().items() if v}
        if fresh and {**tokens, **fresh} != tokens:
            request.session["tokens"] = box.seal({**tokens, **fresh})
    if error is not None:
        raise HTTPException(error.status, error.message)
    return result


def require_write(request: Request, user: User = Depends(require_user_api)) -> User:
    settings: Settings = request.app.state.settings
    if not same_origin(request, settings.app_base_url) or not csrf_ok(user.csrf, request.headers.get("x-csrf-token")):
        raise HTTPException(403, "Request blocked (security check failed). Reload the page and try again.")
    if not request.app.state.write_limiter.allow(f"write:{client_ip(request)}"):
        raise HTTPException(429, "Too many changes. Please wait a minute.")
    return user


def create_app(settings: Settings | None = None, calendar_factory: CalendarFactory | None = None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)  # public URL: no API docs
    app.state.settings = settings
    app.state.calendar_factory = calendar_factory or build_calendar_client
    app.state.oauth = build_oauth(settings)
    app.state.auth_limiter = RateLimiter(10, 60)
    app.state.write_limiter = RateLimiter(30, 60)

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie=SESSION_COOKIE,
        max_age=SESSION_MAX_AGE,
        same_site="lax",
        https_only=settings.secure_cookies,
    )
    app.add_middleware(SecurityHeadersMiddleware, secure=settings.secure_cookies)  # outermost

    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
    app.include_router(make_auth_router(settings, app.state.oauth, app.state.auth_limiter))

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/")
    def home(request: Request):
        user = get_user(request)
        if user is None:
            return templates.TemplateResponse(request, "login.html", {"error": None})
        members = [
            {"email": email, "color": MEMBER_COLORS[i % len(MEMBER_COLORS)]}
            for i, email in enumerate(settings.family_emails)
        ]
        return templates.TemplateResponse(
            request,
            "calendar.html",
            {"csrf": user.csrf, "email": user.email, "name": user.name, "members": members},
        )

    @app.get("/api/events")
    def list_events(
        request: Request,
        from_: str = Query(alias="from"),
        to: str = Query(),
        user: User = Depends(require_user_api),
    ):
        start, end = _parse_range_bound(from_, "from"), _parse_range_bound(to, "to")
        if end <= start or end - start > MAX_RANGE:
            raise HTTPException(422, "'to' must be after 'from' and the range at most 366 days.")
        events = _run_calendar(request, lambda c: c.list_events(start.isoformat(), end.isoformat()))
        return {"events": events}

    @app.post("/api/events", status_code=201)
    def create_event(request: Request, event: EventIn, user: User = Depends(require_write)):
        _check_attendees(settings, event.attendees)
        return _run_calendar(request, lambda c: c.create_event(event, user.email))

    @app.patch("/api/events/{event_id}")
    def update_event(request: Request, patch: EventPatch, event_id: str = EVENT_ID, user: User = Depends(require_write)):
        _check_attendees(settings, patch.attendees)
        return _run_calendar(request, lambda c: c.update_event(event_id, patch))

    @app.delete("/api/events/{event_id}", status_code=204)
    def delete_event(request: Request, event_id: str = EVENT_ID, user: User = Depends(require_write)):
        _run_calendar(request, lambda c: c.delete_event(event_id))
        return Response(status_code=204)

    return app
