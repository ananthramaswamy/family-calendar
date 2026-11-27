# Family Calendar: Design

Source spec: `~/Documents/Family calendar/Family calendar.md` (authoritative for features, routes, env vars, security list, and what is out of scope). This doc only records decisions and calls made on top of it.

## Intent
A family-only website where each member signs in with Google and views/adds/edits/deletes events on one shared Google Calendar. Google Calendar is the only data store. Works in phone, tablet and laptop browsers.

## Goals / non-goals / anti-goals
- Goals: everything in the spec's "What you will have" and "Routes" sections.
- Non-goals: personal-calendar sync, database, notifications, native apps, RSVP/colors-by-category (v1).
- Anti-goals: any path where a non-allowlisted person sees or changes events; tokens readable by the browser; the browser choosing which calendar is touched.

## Approach
One sensible way, so no alternatives: the spec's stack (FastAPI, Jinja2, Authlib, google-api-python-client, FullCalendar from CDN, Render). The only open choice was token storage, and the user picked:

**Tokens in an encrypted cookie.** Google access and refresh tokens are encrypted with Fernet (key derived from `SESSION_SECRET`) and stored inside the signed Starlette session cookie. Stateless, survives Render spin-down, tokens unreadable by the browser. Cost: rotating `SESSION_SECRET` signs everyone out (acceptable, and desired on a leak).

## Calls I made (the builder's choices, open to correction)
- Location: `/Users/aramaswamy/personal-proj/family-calendar` (spec said `~/projects`).
- Python 3.11+, venv, `requirements.txt`. Includes `render.yaml` and `.env.example`, `.gitignore` covering `.env`.
- Session cookie: HttpOnly, SameSite=Lax, 7-day max age, `Secure` when `APP_BASE_URL` is https. Holds email, name, CSRF token, encrypted tokens only (no id_token, to stay under the 4KB cookie limit).
- CSRF: per-session token sent as `X-CSRF-Token` on POST/PATCH/DELETE, plus an Origin/Host same-origin check. OAuth `state` handled by Authlib.
- Rate limit: small in-memory per-IP limiter on `/login`, `/auth/callback` and event writes (per instance, which is fine for one free Render instance).
- Event fields: title, start/end, all-day, location, notes, attendees ("who's going", chosen from `FAMILY_EMAILS`). Create, update and delete all use `sendUpdates=all`, so Google emails each family member tagged under "who's going" an invitation, a change notice, or a cancellation (it also shows in the Google Calendar/Gmail phone apps). Untagged people are not notified. Added 2026-11-26.
- "Who added this": `extendedProperties.shared.created_by = <email>`; the UI colors events per person, assigned by position in `FAMILY_EMAILS`.
- Validation: titles ≤200 chars, location ≤300, notes ≤5000, attendees must be in the allowlist, times parsed as ISO 8601. Text is rendered as text, never HTML.
- Times: the browser sends ISO times with offset and IANA zone; all-day events use dates.
- Security headers via middleware; CSP allows only the FullCalendar CDN and Google OAuth endpoints.
- Logging never includes tokens.
- Tests (pytest, Google client mocked): allowlist rejection, calendar-ID lock (calendar ID cannot come from the request), CSRF rejection, validation, cookie flags, security headers. I cannot do a live Google sign-in without your credentials, so that step is yours (checklist in README).

## Left to you (can't be automated)
Google Cloud project + OAuth client, shared calendar + its ID, GitHub push, Render service and env vars. The README will have a step-by-step checklist.

## Known limit
While the OAuth consent screen is in "Testing", Google expires refresh tokens after 7 days, so everyone re-signs in weekly (one click). Publishing the app ("In production", unverified, under 100 users) removes that; it's your call when deploying.
