# Family Calendar Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A family-only FastAPI website where allowlisted Google accounts view and manage events on one shared Google Calendar.

**Architecture:** FastAPI app factory. Google OAuth (Authlib) signs people in; their Google tokens live Fernet-encrypted inside the signed session cookie, so there is no database. A `CalendarClient` wrapper is the only code that talks to Google, and it is bound to `FAMILY_CALENDAR_ID` at construction. The UI is Jinja2 pages plus FullCalendar (CDN) driven by a small JSON API.

**Tech Stack:** Python 3.11+, FastAPI, Jinja2, Authlib, google-api-python-client, google-auth, cryptography (Fernet), pytest. Hosted on Render.

**Spec:** `docs/superpowers/specs/2026-11-26-family-calendar-design.md`, built on `~/Documents/Family calendar/Family calendar.md` (the feature/route/security source of truth).

**Commits:** no git commits are made during execution unless the user asks. `.gitignore` is still created in Task 1.

## Global Constraints

- Python 3.11+. No database. Google Calendar is the only data store.
- OAuth scopes exactly: `openid email profile` and `https://www.googleapis.com/auth/calendar.events`. Never any other scope.
- Env vars: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `SESSION_SECRET`, `FAMILY_CALENDAR_ID`, `FAMILY_EMAILS` (comma-separated), `APP_BASE_URL`.
- Callback path `/auth/callback`. Routes: `GET /`, `GET /login`, `GET /auth/callback`, `GET /logout`, `GET /api/events?from=&to=`, `POST /api/events`, `PATCH /api/events/{id}`, `DELETE /api/events/{id}`.
- All Calendar API calls use the server-side `FAMILY_CALENDAR_ID`; the browser can never choose a calendar.
- Reject any session email not in `FAMILY_EMAILS` (case-insensitive) and keep no session for it.
- Session cookie: `HttpOnly`, `Secure` when `APP_BASE_URL` is https, `SameSite=Lax`, 7-day max age.
- CSRF protection on POST/PATCH/DELETE. OAuth `state` checked.
- Headers on every response: `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `X-Frame-Options: DENY`.
- Jinja2 autoescape on. No raw HTML from event fields. JSON APIs validate types and lengths.
- Per-IP rate limit on login and event writes.
- Never log access or refresh tokens. Secrets never in git.

## Review Focus

1. Google token expired or refresh fails: API returns 401 JSON and the UI sends the user to `/login` (no 500, no blank calendar). Tests in Tasks 4, 6.
2. Allowlist edge cases: `Mom@Gmail.com` vs `mom@gmail.com`; a member removed from `FAMILY_EMAILS` mid-session gets 403 and the session is cleared. Tests in Tasks 1, 5, 6.
3. All-day events: Google's end date is exclusive; one-day, multi-day, and `end <= start` cases behave sensibly. Tests in Task 3.
4. Forged writes: POST/PATCH/DELETE with no CSRF header, wrong token, or foreign `Origin` gets 403 and the calendar is untouched. Tests in Task 6.
5. Events created outside the app (Google Calendar phone app): no title, no extended properties, recurring instances, cancelled instances must not break the list. Tests in Task 4.

---

## File Structure

| File | Responsibility |
|---|---|
| `app/config.py` | `Settings`, `load_settings`, `ConfigError` |
| `app/security.py` | `TokenBox`, CSRF helpers, `same_origin`, `RateLimiter`, `SecurityHeadersMiddleware` |
| `app/schemas.py` | `EventIn`, `EventPatch` validation |
| `app/calendar_client.py` | `CalendarClient`, `CalendarError`, `build_calendar_client` |
| `app/auth.py` | OAuth setup, login/callback/logout routes, user dependencies |
| `app/main.py` | `create_app`, event API routes, `GET /`, `/healthz` |
| `templates/base.html`, `login.html`, `calendar.html` | pages |
| `static/calendar.js`, `static/style.css` | UI |
| `tests/conftest.py` | `settings` fixture, `FakeCalendar`, `session_cookie` helper |
| `scripts/dev_preview.py` | local UI preview with fake calendar (never deployed path) |
| `render.yaml`, `README.md`, `.env.example`, `.gitignore`, `requirements*.txt` | deploy and docs |

---

### Task 1: Scaffold and config

**Files:**
- Create: `requirements.txt`, `requirements-dev.txt`, `.gitignore`, `.env.example`, `app/__init__.py`, `app/config.py`, `tests/conftest.py`, `tests/test_config.py`

**Interfaces:**
- Produces:
  - `class ConfigError(Exception)`
  - `@dataclass(frozen=True) class Settings` with `google_client_id: str`, `google_client_secret: str`, `session_secret: str`, `family_calendar_id: str`, `family_emails: tuple[str, ...]` (lowercased, de-duplicated, order preserved), `app_base_url: str` (no trailing slash); property `secure_cookies: bool` (base URL starts with `https://`); method `is_allowed(email: str | None) -> bool` (case-insensitive).
  - `load_settings(env: Mapping[str, str] | None = None) -> Settings` (defaults to `os.environ`).
  - `tests/conftest.py` fixture `settings` returning a valid `Settings` (`app_base_url="http://localhost:8000"`, emails `mom@gmail.com`, `dad@gmail.com`, 40-char secret, `family_calendar_id="family-cal-id"`).

- [ ] **Step 1: Environment.** Confirm `python3 --version` is 3.11+. Create `.venv`, then write `requirements.txt` (fastapi, uvicorn, jinja2, authlib, httpx, itsdangerous, google-api-python-client, google-auth, google-auth-httplib2, requests, cryptography, tzdata) and `requirements-dev.txt` (`-r requirements.txt`, pytest). Install, then pin exact installed versions with `==`. `.gitignore` covers `.env`, `.venv/`, `__pycache__/`, `.pytest_cache/`. `.env.example` lists the six vars with placeholders and a note for generating `SESSION_SECRET` (`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`).
- [ ] **Step 2: Write failing tests** in `tests/test_config.py`:
  - `test_emails_are_normalized`: `" Mom@Gmail.com, dad@gmail.com,,MOM@gmail.com "` gives `("mom@gmail.com", "dad@gmail.com")`.
  - `test_base_url_trailing_slash_stripped`.
  - `test_missing_vars_listed`: `ConfigError` message names every missing var.
  - `test_short_session_secret_rejected` (under 32 chars).
  - `test_empty_family_emails_rejected`.
  - `test_secure_cookies_follows_scheme`.
  - `test_is_allowed_case_insensitive`: `"MOM@gmail.com"` is allowed; `""` and `None` are not.
- [ ] **Step 3: Run** `.venv/bin/pytest tests/test_config.py -v`. Expected: FAIL (import error).
- [ ] **Step 4: Implement** `app/config.py` to the interface above.
- [ ] **Step 5: Run** the same command. Expected: all PASS.

---

### Task 2: Security primitives

**Files:**
- Create: `app/security.py`, `tests/test_security.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `class TokenBox(secret: str)`: `seal(data: dict) -> str`, `open(value: str) -> dict | None` (returns `None` for tampered, garbage, or wrong-secret input). Fernet key = urlsafe-b64 of `sha256(b"family-calendar-token-box:" + secret.encode())`.
  - `new_csrf_token() -> str`; `csrf_ok(session_token: str | None, header_token: str | None) -> bool` (constant-time, `False` if either is missing or empty).
  - `same_origin(request: Request, base_url: str) -> bool`: the `Origin` header must equal the scheme+host+port of `base_url`; if `Origin` is absent, use the origin of `Referer`; if both absent, `False`.
  - `class RateLimiter(max_calls: int, per_seconds: float, clock: Callable[[], float] = time.monotonic)`: `allow(key: str) -> bool` (sliding window, forgets idle keys).
  - `client_ip(request: Request) -> str` (`request.client.host`, or `"unknown"`).
  - `class SecurityHeadersMiddleware(app, secure: bool)`: sets the four required headers on every response, plus `Strict-Transport-Security: max-age=31536000` when `secure`, plus `Cache-Control: no-store` on every non-`/static/` response. CSP constant `CSP`: `default-src 'none'; script-src 'self' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; object-src 'none'` (FullCalendar injects inline styles, hence `'unsafe-inline'` for styles only). `Referrer-Policy: same-origin`.

- [ ] **Step 1: Write failing tests** (`tests/test_security.py`):
  - `test_tokenbox_roundtrip`, `test_tokenbox_wrong_secret_returns_none`, `test_tokenbox_tampered_returns_none`, `test_tokenbox_sealed_value_hides_plaintext`.
  - `test_csrf_ok_matching`, `test_csrf_ok_rejects_missing_empty_mismatch`.
  - `test_same_origin_*`: matching Origin passes; foreign Origin fails; Origin `http://localhost:8000.evil.com` fails; no Origin with same-origin Referer passes; neither fails.
  - `test_rate_limiter_blocks_then_recovers` using a fake clock; keys are independent.
  - `test_headers_present_on_page_and_api_response` using a tiny FastAPI app with the middleware; HSTS only when `secure=True`; `no-store` absent on `/static/x`.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_security.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `app/security.py` to the interface above. Use `cryptography.fernet.Fernet`, `hmac.compare_digest`, `secrets`.
- [ ] **Step 4: Run** again. Expected: all PASS.

---

### Task 3: Event schemas

**Files:**
- Create: `app/schemas.py`, `tests/test_schemas.py`

**Interfaces:**
- Produces (pydantic v2, `model_config = ConfigDict(extra="forbid")` on both):
  - `EventIn`: `title: str`, `all_day: bool = False`, `start: str`, `end: str`, `time_zone: str | None = None`, `location: str = ""`, `notes: str = ""`, `attendees: list[str] = []`.
  - `EventPatch`: every field of `EventIn` optional; `start`, `end`, `all_day` must be supplied together or not at all.
  - Contract: all-day `start`/`end` are `YYYY-MM-DD` with **`end` exclusive** (same as Google and FullCalendar), so a one-day event on Dec 1 is `start=2026-12-01, end=2026-12-02`. Timed `start`/`end` are ISO 8601 datetimes **with** a UTC offset or `Z`; `time_zone` is an IANA name and is required for timed events.
  - Rules: `title` stripped, 1 to 200 chars; `location` at most 300; `notes` at most 5000; attendees at most 20, each matching `^[^@\s]+@[^@\s]+$`, lowercased and de-duplicated; `end` strictly after `start`; unknown `time_zone` rejected.

- [ ] **Step 1: Write failing tests** (`tests/test_schemas.py`):
  - `test_valid_timed_event`, `test_valid_all_day_one_day_event` (`end` = next day passes).
  - `test_all_day_end_equal_start_rejected`, `test_timed_end_before_start_rejected`.
  - `test_timed_naive_datetime_rejected`, `test_timed_without_time_zone_rejected`, `test_bad_time_zone_rejected`, `test_all_day_with_datetime_string_rejected`.
  - `test_title_whitespace_only_rejected`, `test_title_stripped`, `test_title_201_chars_rejected`, `test_notes_5001_rejected`, `test_html_in_title_kept_literal` (`"<script>x</script>"` is unchanged).
  - `test_attendees_normalized`, `test_attendee_not_email_rejected`, `test_unknown_field_rejected` (`calendarId`).
  - `test_patch_time_fields_all_or_nothing`, `test_patch_title_only_ok`.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_schemas.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `app/schemas.py` with pydantic field and model validators. Use `datetime.fromisoformat`, `date.fromisoformat` (require exactly 10 chars), `zoneinfo.ZoneInfo`.
- [ ] **Step 4: Run** again. Expected: all PASS.

---

### Task 4: Calendar client

**Files:**
- Create: `app/calendar_client.py`, `tests/test_calendar_client.py`

**Interfaces:**
- Consumes: `Settings` (Task 1), `EventIn`/`EventPatch` (Task 3).
- Produces:
  - `class CalendarError(Exception)` with `status: int` (one of 401, 403, 404, 422, 502) and `message: str`.
  - `class CalendarClient(service, calendar_id: str, credentials=None)`. **No method takes a calendar id.**
    - `list_events(time_min: str, time_max: str) -> list[dict]` (RFC3339 inputs; `singleEvents=True`, `orderBy="startTime"`, `maxResults=250`, follows `nextPageToken`; skips `status == "cancelled"`).
    - `create_event(event: EventIn, created_by: str) -> dict`
    - `update_event(event_id: str, patch: EventPatch) -> dict`
    - `delete_event(event_id: str) -> None`
    - `tokens() -> dict` returning `{"access_token": ..., "refresh_token": ...}` from the (possibly refreshed) credentials.
  - UI event dict shape returned by list/create/update: `{"id", "title", "start", "end", "allDay", "location", "notes", "attendees": [emails], "createdBy": str | None}`. Missing Google `summary` becomes `"(No title)"`; missing `extendedProperties.shared.created_by` becomes `None`.
  - `build_calendar_client(settings: Settings, tokens: dict) -> CalendarClient`: builds `google.oauth2.credentials.Credentials` (token URI `https://oauth2.googleapis.com/token`, client id and secret from settings, scope `calendar.events`) and `googleapiclient.discovery.build("calendar", "v3", credentials=..., cache_discovery=False)`.
  - Error mapping: `googleapiclient.errors.HttpError` 401 and `google.auth.exceptions.RefreshError` give 401; 403 gives 403; 404 and 410 give 404; 400 gives 422; anything else gives 502.
  - Write contract: create sends `sendUpdates="none"`, `attendees=[{"email": e}]`, `extendedProperties={"shared": {"created_by": created_by}}`; timed events use `start={"dateTime", "timeZone"}`, all-day use `{"date"}`; update sends `events().patch` with only the provided fields and never `extendedProperties`.

- [ ] **Step 1: Write failing tests** with a `MagicMock` service (`tests/test_calendar_client.py`):
  - `test_list_uses_configured_calendar_and_params`; `test_list_follows_pagination`.
  - `test_list_normalizes_timed_and_all_day`; `test_list_event_without_title_or_extended_props` (Review Focus 5); `test_list_skips_cancelled_instances`; `test_list_recurring_instance_included`.
  - `test_create_body_and_calendar_id`; `test_create_all_day_uses_date`; `test_create_marks_creator`; `test_create_sends_no_invites`.
  - `test_update_sends_only_provided_fields`; `test_update_never_touches_created_by`; `test_update_clearing_location_sends_empty_string`.
  - `test_delete_calls_delete_with_calendar_id`.
  - `test_http_errors_mapped` (parametrized 401/403/404/410/400/500); `test_refresh_error_is_401` (Review Focus 1).
  - `test_no_method_accepts_calendar_id`: `inspect.signature` of each public method has no parameter containing `calendar`.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_calendar_client.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `app/calendar_client.py`; wrap every Google call in a helper that does the error mapping.
- [ ] **Step 4: Run** again. Expected: all PASS.

---

### Task 5: Google sign-in, sessions, app skeleton

**Files:**
- Create: `app/auth.py`, `app/main.py`, `templates/base.html`, `templates/login.html` (minimal; styled in Task 7), `tests/test_auth.py`
- Modify: `tests/conftest.py`

**Interfaces:**
- Consumes: `Settings`, `TokenBox`, `new_csrf_token`, `RateLimiter`, `client_ip`, `SecurityHeadersMiddleware`.
- Produces:
  - Session keys: `email`, `name`, `csrf`, `tokens` (a `TokenBox.seal` string of `{"access_token", "refresh_token"}`).
  - `class User(NamedTuple)`: `email: str`, `name: str`, `csrf: str`.
  - `build_oauth(settings) -> OAuth` registering `google` with `server_metadata_url="https://accounts.google.com/.well-known/openid-configuration"` and `client_kwargs={"scope": "openid email profile https://www.googleapis.com/auth/calendar.events"}`.
  - `make_auth_router(settings, oauth, limiter: RateLimiter) -> APIRouter` with `GET /login`, `GET /auth/callback`, `GET /logout`.
  - `get_user(request: Request) -> User | None` (reads `request.app.state.settings`; `None` if no session; if the session email is no longer allowed it clears the session and returns `None`).
  - `require_user_api(request: Request) -> User`: raises `HTTPException(401)` when there is no session, `HTTPException(403)` when the email was removed from the allowlist (session cleared).
  - `create_app(settings: Settings | None = None, calendar_factory: Callable[[Settings, dict], CalendarClient] | None = None) -> FastAPI`. It sets `app.state.settings`, `app.state.calendar_factory` (default `build_calendar_client`), `app.state.oauth`, adds `SessionMiddleware(secret_key=settings.session_secret, session_cookie="family_session", max_age=604800, same_site="lax", https_only=settings.secure_cookies)` and `SecurityHeadersMiddleware`, mounts `/static`, and serves `GET /healthz` returning `{"ok": true}`. Uses `load_settings()` when `settings` is `None`.
  - `tests/conftest.py` additions: `session_cookie(settings, email, name="Test User", csrf="csrf-token", tokens=None) -> str` (builds a valid Starlette session cookie value, signing with `itsdangerous.TimestampSigner` over base64 JSON, tokens sealed with `TokenBox`); `app_client(settings, calendar=None)` fixture returning `TestClient` for `create_app(settings, calendar_factory=lambda s, t: calendar)`.
- Login flow decisions: authorize params `access_type=offline` and `prompt=consent` (guarantees a refresh token); `redirect_uri = settings.app_base_url + "/auth/callback"` built from config, not from the request. Callback requires `userinfo.email_verified` true, a lowercased email in the allowlist, and a `refresh_token`. On success: clear the session, then set `email`, `name`, new `csrf`, sealed `tokens`; respond `303 /`. Failures render `login.html` with an `error` string: not allowed or unverified gives 403; OAuth/state error or missing refresh token gives 400. Rate limit `/login` and `/auth/callback`: 10 per 60 s per IP, then 429.

- [ ] **Step 1: Write failing tests** (`tests/test_auth.py`), stubbing `oauth.google.authorize_access_token` and `load_server_metadata`; no network:
  - `test_login_redirect_params`: Location has the exact scope string, `access_type=offline`, `prompt=consent`, a `state`, and `redirect_uri` equal to `http://localhost:8000/auth/callback`.
  - `test_callback_allowed_user_sets_session`: 303 to `/`; cookie has `HttpOnly` and `SameSite=lax`; no `Secure` on http base URL.
  - `test_cookie_secure_on_https_base_url`.
  - `test_tokens_not_readable_in_cookie`: neither the access nor the refresh token appears in the cookie value nor in its base64-decoded payload.
  - `test_callback_email_case_insensitive` (`MOM@Gmail.com`).
  - `test_callback_not_allowlisted_403_no_session`; `test_callback_unverified_email_403`; `test_callback_missing_refresh_token_400`; `test_callback_oauth_error_400_no_session`.
  - `test_login_clears_previous_session_and_rotates_csrf`.
  - `test_logout_clears_session`.
  - `test_removed_user_gets_403_and_session_cleared`: valid cookie for an email no longer in the allowlist; `require_user_api` gives 403 and the next request has no session.
  - `test_login_rate_limited_after_10`.
  - `test_tokens_never_logged`: `caplog` after a full callback contains no token strings.
  - `test_security_headers_on_every_response`; `test_healthz_ok`.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_auth.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `app/auth.py` and `app/main.py` per the interface. `login.html` shows the error text (autoescaped) and a "Sign in with Google" link to `/login`.
- [ ] **Step 4: Run** `.venv/bin/pytest -v`. Expected: all tests so far PASS.

---

### Task 6: Event API

**Files:**
- Modify: `app/main.py`, `tests/conftest.py`
- Create: `tests/test_events_api.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `FakeCalendar` in `tests/conftest.py` implementing the `CalendarClient` interface; it records `calls` as tuples and its `calendar_id`; `fail_with: CalendarError | None` makes every call raise it; `tokens()` returns a settable dict; `list_events` returns a settable list.
  - Routes (all use `require_user_api`; writes also require CSRF):
    - `GET /api/events?from=&to=` returns `{"events": [...]}`. `from` and `to` are tz-aware ISO datetimes; `to` must be after `from` and the range at most 366 days, else 422.
    - `POST /api/events` (body `EventIn`) returns 201 with the event.
    - `PATCH /api/events/{event_id}` (body `EventPatch`) returns 200 with the event.
    - `DELETE /api/events/{event_id}` returns 204.
  - CSRF dependency: header `X-CSRF-Token` must satisfy `csrf_ok` against the session token **and** `same_origin(request, settings.app_base_url)`; otherwise 403. Writes are also rate limited at 30 per 60 s per IP (429).
  - Attendees not in the allowlist give 422.
  - After each Google call, if `client.tokens()` differs from the session's tokens, re-seal and store them in the session.
  - `CalendarError` becomes `HTTPException(status, message)`; status 401 also clears the session.
  - Event `created_by` is the signed-in user's email. The calendar id is never read from request data.

- [ ] **Step 1: Write failing tests** (`tests/test_events_api.py`, requests carry `Origin: http://localhost:8000` and `X-CSRF-Token: csrf-token` unless noted):
  - Auth: `test_api_requires_login_401_json` (no redirect); `test_removed_user_403` (Review Focus 2).
  - Reads: `test_list_returns_events`; `test_list_range_validation` (naive datetime, `to <= from`, over 366 days all 422); `test_list_ignores_calendar_id_query_param`.
  - Calendar lock: `test_create_uses_configured_calendar_only` (FakeCalendar's recorded id is `family-cal-id`); `test_body_with_calendar_id_rejected_422`.
  - Writes: `test_create_returns_201_and_marks_creator`; `test_create_attendee_outside_allowlist_422`; `test_create_invalid_payload_422`; `test_patch_updates`; `test_delete_204`.
  - CSRF (Review Focus 4), parametrized over POST/PATCH/DELETE: no header, wrong token, missing Origin, foreign Origin each give 403 and `FakeCalendar.calls` is empty.
  - Errors: `test_calendar_401_clears_session` (Review Focus 1: JSON 401, next call has no session); `test_calendar_404_and_403_passed_through`; `test_upstream_error_502`.
  - `test_refreshed_tokens_persisted_to_session`.
  - `test_write_rate_limit_429_after_30`.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_events_api.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the routes in `app/main.py`. Use `Query(alias="from")` for the `from` param.
- [ ] **Step 4: Run** `.venv/bin/pytest -v`. Expected: all PASS.

---

### Task 7: Pages and UI

**Files:**
- Create: `templates/calendar.html`, `static/calendar.js`, `static/style.css`, `scripts/dev_preview.py`, `tests/test_pages.py`
- Modify: `app/main.py` (add `GET /`), `templates/base.html`, `templates/login.html`

**Interfaces:**
- Consumes: `get_user`, `Settings.family_emails`.
- Produces: `GET /` renders `calendar.html` for a signed-in user and `login.html` (200) otherwise. `calendar.html` exposes `<meta name="csrf-token" content="{{ csrf }}">` and `<div id="app" data-members='{{ members|tojson|forceescape }}' data-me="{{ email }}">`, where `members` is `[{"email", "color"}]` with colors assigned by position in `FAMILY_EMAILS` from a fixed 8-color palette (wraps).
- UI behavior (`static/calendar.js`, no inline scripts, no `innerHTML` with event data):
  - FullCalendar 6 from `cdn.jsdelivr.net`, version pinned, with an `integrity` SRI hash computed at build time (`curl -s <url> | openssl dgst -sha384 -binary | openssl base64 -A`) and `crossorigin="anonymous"`.
  - Month and week toggle. Initial view is `timeGridWeek` when `window.innerWidth < 700`, else `dayGridMonth`.
  - Events load via a function source calling `/api/events?from=&to=`; each event is colored by `createdBy` (grey when `null`).
  - Clicking a date or event opens a `<dialog>` form: title, all-day, start, end, location, notes, "who's going" checkboxes from `data-members`, Save, and Delete (edit only). The all-day end shown to the user is **inclusive**; convert to/from Google's exclusive end in JS. Timed events send `time_zone` from `Intl.DateTimeFormat().resolvedOptions().timeZone`.
  - All writes use `fetch` with `X-CSRF-Token`; a 401 or 403 response sends `location.href = "/login"`; other errors show an inline message in the dialog.
  - CSS: viewport meta, 44px minimum tap targets, the form stacks in one column, dialog is full-screen under 700px. `apple-mobile-web-app-capable` and title metas for "Add to Home Screen".
- `scripts/dev_preview.py`: builds `create_app` with dummy settings and an in-memory fake calendar, adds a `/dev-login` route that sets a valid session, and serves on `localhost:8000`. Exists only for looking at the UI; it is not part of the app or deploy path.

- [ ] **Step 1: Write failing tests** (`tests/test_pages.py`):
  - `test_root_anonymous_shows_login_link`: 200, contains a link to `/login`.
  - `test_root_signed_in_has_csrf_meta_and_calendar_div`.
  - `test_root_escapes_hostile_name`: session name `<script>alert(1)</script>` appears escaped, never raw.
  - `test_members_colors_follow_family_emails_order`.
  - `test_fullcalendar_tag_pinned_with_integrity`: script tag has a version in the URL, `integrity="sha384-`, and `crossorigin`.
  - `test_static_assets_served`: `/static/calendar.js` and `/static/style.css` return 200.
  - `test_no_inline_script_blocks` (CSP has no `'unsafe-inline'` for scripts).
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_pages.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** templates, `GET /`, JS, CSS.
- [ ] **Step 4: Run** `.venv/bin/pytest -v`. Expected: all PASS.
- [ ] **Step 5: Look at it.** Run `.venv/bin/python scripts/dev_preview.py`, open `http://localhost:8000/dev-login` in a browser, and check month/week toggle, creating, editing, and deleting an event, an all-day event, a `<b>bold</b>` title shown literally, and a narrow (phone-width) window. Report anything not verified.

---

### Task 8: Deploy config, docs, final verification

**Files:**
- Create: `render.yaml`, `README.md`

**Interfaces:**
- `render.yaml`: one `web` service, `runtime: python`, free plan, `buildCommand: pip install -r requirements.txt`, `startCommand: uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'` (factory form replaces the spec's `app.main:app` so importing the module never needs env vars; proxy headers make per-IP limits see the real client behind Render), `healthCheckPath: /healthz`, `PYTHON_VERSION` env, and the six env vars with `sync: false` for secrets (`APP_BASE_URL` documented as the `.onrender.com` URL).
- `README.md` sections: what it is; local dev (venv, `.env`, `uvicorn app.main:create_app --factory --reload`); **Google setup checklist** (create Family calendar, share with each Gmail as "Make changes to events", copy calendar ID, Cloud project, enable Calendar API, consent screen with test users and the two scope groups, Web OAuth client with both callback URLs, copy ID and secret); **Render deploy** (GitHub push, create service from `render.yaml`, set env vars, add the production callback URL to the OAuth client); adding a family member (edit `FAMILY_EMAILS`, share the calendar, add as test user); the 7-day re-sign-in note for Testing mode and how publishing removes it; free-tier spin-down note; rotating `SESSION_SECRET`.

- [ ] **Step 1: Write** `render.yaml` and `README.md`.
- [ ] **Step 2: Full test run:** `.venv/bin/pytest -v`. Expected: all PASS, no warnings about unclosed resources.
- [ ] **Step 3: Boot check.** Start `uvicorn app.main:create_app --factory --port 8000` with dummy env values (a 40+ char `SESSION_SECRET`). `curl -si localhost:8000/healthz` shows 200 and all four security headers. `curl -si localhost:8000/api/events` shows 401 JSON. `curl -si -X POST localhost:8000/api/events -d '{}'` shows 401 (not 500).
- [ ] **Step 4: Secrets check.** `grep -rIE "GOCSPX|client_secret|refresh_token" --exclude-dir=.venv --exclude-dir=.git --exclude-dir=tests .` shows only code references and `.env.example` placeholders; `.gitignore` contains `.env`; no `.env` file exists in the project.
- [ ] **Step 5: Spec walk.** Tick each spec Security bullet against a named test or the boot check, and list any not covered (live Google sign-in is expected to be the one manual item).
