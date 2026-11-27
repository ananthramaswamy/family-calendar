# Family Calendar

A small website where family members sign in with Google and share **one** Google Calendar. Google Calendar is the only data store (no database), and events also show up in the Google Calendar phone app.

- Only Google accounts listed in `FAMILY_EMAILS` get in. Everyone else sees "not authorized".
- The app only asks Google for `openid email profile` and `calendar.events`. It never touches anyone's personal calendar, and the browser can't choose which calendar is used.
- Works in a phone, tablet or laptop browser. On a phone use "Add to Home Screen" for an app-like icon.

## Part 1: Google setup (once, about 15 minutes)

You need to do this yourself; it ties the app to your Google account.

### A. The shared calendar
1. Open [Google Calendar](https://calendar.google.com) → **Other calendars → + → Create new calendar**. Name it **Family**.
2. In the calendar's settings → **Share with specific people**, add each family Gmail with **Make changes to events**.
3. In the same settings page, under **Integrate calendar**, copy the **Calendar ID**. This is `FAMILY_CALENDAR_ID`.

### B. Google Cloud project
Go to the [Google Cloud Console](https://console.cloud.google.com).

1. **New project** (name it "Family Calendar").
2. **APIs & Services → Library →** search **Google Calendar API → Enable**.
3. **APIs & Services → OAuth consent screen** (may be called "Google Auth Platform"):
   - User type **External**.
   - App name "Family Calendar", your email as support and developer contact.
   - **Scopes:** add `openid`, `.../auth/userinfo.email`, `.../auth/userinfo.profile`, and `https://www.googleapis.com/auth/calendar.events`.
   - **Test users:** add every family Gmail address.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - Application type **Web application**.
   - **Authorized redirect URIs** (add both):
     - `http://localhost:8000/auth/callback`
     - `https://<your-app>.onrender.com/auth/callback` (add this after you know the Render URL, see Part 3)
   - Copy the **Client ID** and **Client secret**. These are `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.

> **Weekly re-sign-in:** while the consent screen is in **Testing** mode, Google expires sign-ins after 7 days, so each person signs in again about once a week (one tap). To stop that, click **Publish app** ("In production"). It stays "unverified" (people see a one-time warning screen) which is fine for a handful of family accounts.

## Part 2: Run it locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env        # then fill in the six values
set -a; source .env; set +a
.venv/bin/uvicorn app.main:create_app --factory --reload --port 8000
```

Open <http://localhost:8000> (use `localhost`, not `127.0.0.1`, so it matches the OAuth redirect URI).

| Variable | What it is |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | From the OAuth client above |
| `SESSION_SECRET` | 32+ random characters: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `FAMILY_CALENDAR_ID` | From the calendar's settings |
| `FAMILY_EMAILS` | Comma-separated Gmail addresses allowed in |
| `APP_BASE_URL` | `http://localhost:8000` locally; the Render URL in production (no trailing slash) |

**Tests:** `.venv/bin/pytest` (JS helper tests need Node and are skipped without it).

**See the UI without Google:** `.venv/bin/python scripts/dev_preview.py`, then open <http://127.0.0.1:8765/dev-login>. This uses fake in-memory events and is for looking only.

## Part 3: Put it on the internet (Render)

1. Push this folder to a GitHub repo. `.env` is git-ignored; never commit it.
2. On [Render](https://render.com): **New → Blueprint** (or **Web Service**) and pick the repo. `render.yaml` sets everything up on the **Free** plan.
3. Fill in the environment variables Render asks for. `SESSION_SECRET` is generated for you. Set `APP_BASE_URL` to the service's URL, for example `https://family-calendar.onrender.com`.
4. Back in Google Cloud, add `https://<your-app>.onrender.com/auth/callback` to the OAuth client's redirect URIs.
5. Send the URL to the family. Each person signs in once, and can also turn on the **Family** calendar in the Google Calendar app on their phone.

Free Render services sleep after 15 minutes idle, so the first visit after a pause can take up to a minute. A paid instance (about $7/month) stays awake.

## Everyday admin

- **Add a family member:** share the Google calendar with them, add them as a **Test user** (if the app is still in Testing), and add their email to `FAMILY_EMAILS` in Render (the service restarts).
- **Remove a member:** delete their email from `FAMILY_EMAILS` and stop sharing the calendar. They lose access on their next click.
- **Sign everyone out / secret leaked:** change `SESSION_SECRET` in Render.
- **Notifications:** when someone adds, edits or deletes an event that has people tagged under "who's going", Google emails each of them an invitation, update or cancellation (also visible in the Google Calendar and Gmail phone apps). People not tagged aren't notified.
- Events made in the app are colored by who created them. Events made directly in Google Calendar show in grey.

## Security notes

- Google sign-in only, no passwords stored. The allowlist is checked on every request, and Google's own calendar sharing is a second gate.
- Google tokens are encrypted inside the session cookie (`HttpOnly`, `Secure` on https, `SameSite=Lax`, 7 days). Nothing is stored on the server.
- Writes need a CSRF token and a same-origin request. Login and writes are rate limited per IP.
- Responses carry a strict Content-Security-Policy and the usual hardening headers. Event text is always rendered as text, never HTML.
- No small app is unhackable. If a family member's Google account is phished, that person can use the app as themselves, exactly as with Google Calendar.
