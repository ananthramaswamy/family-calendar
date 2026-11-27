import logging
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest
import httpx
from authlib.integrations.base_client.errors import OAuthError
from joserfc.errors import InvalidClaimError, JoseError
from fastapi import Depends
from fastapi.testclient import TestClient

from app.auth import require_user_api
from app.config import Settings
from app.main import create_app
from tests.conftest import SESSION_COOKIE, decode_session_cookie, session_cookie, set_session, sign_in

SCOPE = "openid email profile https://www.googleapis.com/auth/calendar.events"
METADATA = {
    "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
    "token_endpoint": "https://oauth2.googleapis.com/token",
    "jwks_uri": "https://www.googleapis.com/oauth2/v3/certs",
    "issuer": "https://accounts.google.com",
}


def token(email="mom@gmail.com", verified=True, refresh="1//REFRESH-SECRET", name="Mom"):
    t = {
        "access_token": "ya29.ACCESS-SECRET",
        "userinfo": {"email": email, "email_verified": verified, "name": name},
    }
    if refresh:
        t["refresh_token"] = refresh
    return t


def stub_token(client, **kw):
    client.app.state.oauth.google.authorize_access_token = AsyncMock(return_value=token(**kw))


def cookie_value(response):
    header = response.headers.get("set-cookie", "")
    assert f"{SESSION_COOKIE}=" in header, header
    return header.split(f"{SESSION_COOKIE}=")[1].split(";")[0]


def assert_no_session(response):
    """Response must not establish a session: no cookie, or a deletion / email-less one."""
    for header in response.headers.get_list("set-cookie"):
        if f"{SESSION_COOKIE}=" not in header:
            continue
        value = header.split(f"{SESSION_COOKIE}=")[1].split(";")[0]
        assert value == "null" or "email" not in decode_session_cookie(value), header


def test_login_redirect_params(app_client):
    app_client.app.state.oauth.google.load_server_metadata = AsyncMock(return_value=METADATA)
    r = app_client.get("/login")
    assert r.status_code in (302, 303, 307)
    loc = urlsplit(r.headers["location"])
    q = parse_qs(loc.query)
    assert loc.netloc == "accounts.google.com"
    assert q["scope"] == [SCOPE]
    assert q["access_type"] == ["offline"]
    assert q["prompt"] == ["consent"]
    assert q["redirect_uri"] == ["http://localhost:8000/auth/callback"]
    assert q["state"][0]
    assert q["client_id"] == ["client-id"]


def test_callback_allowed_user_sets_session(app_client):
    stub_token(app_client)
    r = app_client.get("/auth/callback?code=x&state=y")
    assert r.status_code == 303 and r.headers["location"] == "/"
    header = r.headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=lax" in header and "max-age=604800" in header
    assert "secure" not in header
    session = decode_session_cookie(cookie_value(r))
    assert session["email"] == "mom@gmail.com" and session["name"] == "Mom" and session["csrf"]


def test_cookie_secure_on_https_base_url(settings):
    https = Settings(**{**settings.__dict__, "app_base_url": "https://family.onrender.com"})
    client = TestClient(create_app(https), base_url=https.app_base_url, follow_redirects=False)
    stub_token(client)
    r = client.get("/auth/callback?code=x&state=y")
    assert "secure" in r.headers["set-cookie"].lower()
    assert "strict-transport-security" in r.headers


def test_tokens_not_readable_in_cookie(app_client):
    import base64

    stub_token(app_client)
    r = app_client.get("/auth/callback?code=x&state=y")
    value = cookie_value(r)
    payload = value.split(".")[0]
    decoded = base64.b64decode(payload + "=" * (-len(payload) % 4)).decode()
    for secret in ("ACCESS-SECRET", "REFRESH-SECRET"):
        assert secret not in value and secret not in decoded
    assert decode_session_cookie(value)["tokens"]


def test_callback_email_case_insensitive(app_client):
    stub_token(app_client, email="MOM@Gmail.com")
    r = app_client.get("/auth/callback?code=x&state=y")
    assert r.status_code == 303
    assert decode_session_cookie(cookie_value(r))["email"] == "mom@gmail.com"


def test_callback_not_allowlisted_403_no_session(app_client):
    stub_token(app_client, email="stranger@gmail.com")
    r = app_client.get("/auth/callback?code=x&state=y")
    assert r.status_code == 403
    assert "stranger@gmail.com" not in r.text
    assert "not authorized" in r.text.lower()
    assert_no_session(r)


def test_callback_unverified_email_403(app_client):
    stub_token(app_client, verified=False)
    assert app_client.get("/auth/callback?code=x&state=y").status_code == 403


def test_callback_missing_refresh_token_400(app_client):
    stub_token(app_client, refresh=None)
    r = app_client.get("/auth/callback?code=x&state=y")
    assert r.status_code == 400
    assert_no_session(r)


def test_callback_oauth_error_400_no_session(app_client):
    app_client.app.state.oauth.google.authorize_access_token = AsyncMock(side_effect=OAuthError("access_denied"))
    r = app_client.get("/auth/callback?error=access_denied&state=y")
    assert r.status_code == 400
    assert_no_session(r)


def test_callback_state_mismatch_400(app_client):
    # real Authlib state check, no stub: no state was ever stored in the session
    r = app_client.get("/auth/callback?code=x&state=forged")
    assert r.status_code == 400
    assert_no_session(r)


def test_login_clears_previous_session_and_rotates_csrf(app_client, settings):
    sign_in(app_client, settings, csrf="old-csrf", stale="leftover")
    stub_token(app_client)
    r = app_client.get("/auth/callback?code=x&state=y")
    session = decode_session_cookie(cookie_value(r))
    assert session["csrf"] != "old-csrf"
    assert "stale" not in session


def test_logout_clears_session(app_client, settings):
    sign_in(app_client, settings)
    r = app_client.get("/logout")
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert "expires=thu, 01 jan 1970" in r.headers["set-cookie"].lower()
    assert not app_client.cookies.get(SESSION_COOKIE)


def probe_client(settings):
    app = create_app(settings)

    @app.get("/_probe")
    def probe(user=Depends(require_user_api)):
        return {"email": user.email, "csrf": user.csrf}

    return TestClient(app, base_url=settings.app_base_url, follow_redirects=False)


def test_probe_requires_session_401(settings):
    assert probe_client(settings).get("/_probe").status_code == 401


def test_probe_with_session_ok(settings):
    c = probe_client(settings)
    sign_in(c, settings, email="Dad@Gmail.com")
    r = c.get("/_probe")
    assert r.status_code == 200 and r.json()["email"] == "dad@gmail.com"


def test_removed_user_gets_403_and_session_cleared(settings):
    c = probe_client(settings)
    sign_in(c, settings, email="exmember@gmail.com")
    assert c.get("/_probe").status_code == 403
    assert c.get("/_probe").status_code == 401  # session was cleared


def test_tampered_session_cookie_is_anonymous(settings):
    c = probe_client(settings)
    set_session(c, session_cookie(settings, "mom@gmail.com") + "x")
    assert c.get("/_probe").status_code == 401


def test_login_rate_limited_after_10(app_client):
    app_client.app.state.oauth.google.load_server_metadata = AsyncMock(return_value=METADATA)
    codes = [app_client.get("/login").status_code for _ in range(11)]
    assert all(c in (302, 303, 307) for c in codes[:10]), codes
    assert codes[10] == 429


def test_tokens_never_logged(app_client, caplog):
    caplog.set_level(logging.DEBUG)
    stub_token(app_client)
    app_client.get("/auth/callback?code=x&state=y")
    assert "ACCESS-SECRET" not in caplog.text and "REFRESH-SECRET" not in caplog.text


def test_security_headers_on_every_response(app_client):
    app_client.app.state.oauth.google.load_server_metadata = AsyncMock(return_value=METADATA)
    for path in ("/healthz", "/login", "/logout", "/auth/callback?code=x&state=bad"):
        r = app_client.get(path)
        assert r.headers["x-frame-options"] == "DENY", path
        assert "content-security-policy" in r.headers, path
        assert r.headers["x-content-type-options"] == "nosniff", path


def test_healthz_ok(app_client):
    r = app_client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_api_docs_not_exposed(app_client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert app_client.get(path).status_code == 404


def test_callback_google_unreachable_is_502_page_not_500(app_client):
    app_client.app.state.oauth.google.authorize_access_token = AsyncMock(side_effect=httpx.ConnectError("boom SECRET-DETAIL"))
    r = app_client.get("/auth/callback?code=x&state=y")
    assert r.status_code == 502 and "SECRET-DETAIL" not in r.text and "try again" in r.text.lower()
    assert_no_session(r)


def test_callback_bad_id_token_is_400_page_not_500(app_client):
    assert issubclass(InvalidClaimError, JoseError)  # the class Authlib 1.9 really raises
    app_client.app.state.oauth.google.authorize_access_token = AsyncMock(side_effect=InvalidClaimError("exp"))
    r = app_client.get("/auth/callback?code=x&state=y")
    assert r.status_code == 400 and "InvalidClaim" not in r.text
    assert_no_session(r)


def test_login_google_metadata_unreachable_is_502_page(app_client):
    app_client.app.state.oauth.google.load_server_metadata = AsyncMock(side_effect=httpx.ConnectError("boom"))
    r = app_client.get("/login")
    assert r.status_code == 502 and "try again" in r.text.lower()


def test_rate_limit_cannot_be_bypassed_with_spoofed_forwarded_for(app_client):
    codes = [
        app_client.get("/auth/callback?code=x&state=bad", headers={"X-Forwarded-For": f"10.0.0.{i}, 1.2.3.4"}).status_code
        for i in range(12)
    ]
    assert codes[:10] == [400] * 10 and codes[10:] == [429, 429], codes
