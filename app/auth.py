from __future__ import annotations

from typing import NamedTuple

import httpx
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from joserfc.errors import JoseError  # what Authlib 1.9 raises for bad ID tokens

from app.config import Settings
from app.security import RateLimiter, TokenBox, client_ip, new_csrf_token
from app.templating import templates

SCOPE = "openid email profile https://www.googleapis.com/auth/calendar.events"
GOOGLE_METADATA_URL = "https://accounts.google.com/.well-known/openid-configuration"

UNREACHABLE = "Couldn't reach Google. Please try again in a moment."
NOT_AUTHORIZED = "That Google account is not authorized for this family calendar."


class User(NamedTuple):
    email: str
    name: str
    csrf: str


def build_oauth(settings: Settings) -> OAuth:
    oauth = OAuth()
    oauth.register(
        name="google",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        server_metadata_url=GOOGLE_METADATA_URL,
        client_kwargs={"scope": SCOPE},
    )
    return oauth


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def get_user(request: Request) -> User | None:
    """The signed-in, still-allowlisted user, or None (clearing a stale session)."""
    email = request.session.get("email")
    if not email:
        return None
    if not _settings(request).is_allowed(email):
        request.session.clear()
        return None
    return User(email=email.lower(), name=request.session.get("name") or email, csrf=request.session.get("csrf") or "")


def require_user_api(request: Request) -> User:
    email = request.session.get("email")
    if not email:
        raise HTTPException(401, "Please sign in.")
    user = get_user(request)
    if user is None:
        raise HTTPException(403, NOT_AUTHORIZED)
    return user


def _login_page(request: Request, error: str, status: int):
    return templates.TemplateResponse(request, "login.html", {"error": error}, status_code=status)


def make_auth_router(settings: Settings, oauth: OAuth, limiter: RateLimiter) -> APIRouter:
    router = APIRouter()
    box = TokenBox(settings.session_secret)

    @router.get("/login")
    async def login(request: Request):
        if not limiter.allow(f"login:{client_ip(request)}"):
            return _login_page(request, "Too many attempts. Please wait a minute.", 429)
        redirect_uri = settings.app_base_url + "/auth/callback"
        try:
            return await oauth.google.authorize_redirect(
                request, redirect_uri, access_type="offline", prompt="consent"
            )
        except httpx.HTTPError:
            return _login_page(request, UNREACHABLE, 502)

    @router.get("/auth/callback")
    async def callback(request: Request):
        if not limiter.allow(f"callback:{client_ip(request)}"):
            return _login_page(request, "Too many attempts. Please wait a minute.", 429)
        try:
            token = await oauth.google.authorize_access_token(request)
        except httpx.HTTPError:
            request.session.clear()
            return _login_page(request, UNREACHABLE, 502)
        except (OAuthError, JoseError):
            request.session.clear()
            return _login_page(request, "Sign-in was cancelled or expired. Please try again.", 400)

        info = token.get("userinfo") or {}
        email = (info.get("email") or "").strip().lower()
        if not info.get("email_verified") or not settings.is_allowed(email):
            request.session.clear()
            return _login_page(request, NOT_AUTHORIZED, 403)
        refresh = token.get("refresh_token")
        if not refresh:
            request.session.clear()
            return _login_page(request, "Google did not complete sign-in. Please try again.", 400)

        request.session.clear()  # fresh session: no fixation, new CSRF token
        request.session["email"] = email
        request.session["name"] = info.get("name") or email
        request.session["csrf"] = new_csrf_token()
        request.session["tokens"] = box.seal(
            {"access_token": token.get("access_token"), "refresh_token": refresh}
        )
        return RedirectResponse("/", status_code=303)

    @router.get("/logout")
    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/", status_code=303)

    return router
