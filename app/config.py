from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

REQUIRED_VARS = (
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "SESSION_SECRET",
    "FAMILY_CALENDAR_ID",
    "FAMILY_EMAILS",
    "APP_BASE_URL",
)
MIN_SECRET_LENGTH = 32


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    google_client_id: str
    google_client_secret: str
    session_secret: str
    family_calendar_id: str
    family_emails: tuple[str, ...]
    app_base_url: str

    @property
    def secure_cookies(self) -> bool:
        return self.app_base_url.startswith("https://")

    def is_allowed(self, email: str | None) -> bool:
        return bool(email) and email.strip().lower() in self.family_emails


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    missing = [name for name in REQUIRED_VARS if not (env.get(name) or "").strip()]
    if missing:
        raise ConfigError("Missing required environment variables: " + ", ".join(missing))

    secret = env["SESSION_SECRET"].strip()
    if len(secret) < MIN_SECRET_LENGTH:
        raise ConfigError(f"SESSION_SECRET must be at least {MIN_SECRET_LENGTH} characters")

    emails: list[str] = []
    for part in env["FAMILY_EMAILS"].split(","):
        email = part.strip().lower()
        if email and email not in emails:
            emails.append(email)
    if not emails:
        raise ConfigError("FAMILY_EMAILS must contain at least one email")

    return Settings(
        google_client_id=env["GOOGLE_CLIENT_ID"].strip(),
        google_client_secret=env["GOOGLE_CLIENT_SECRET"].strip(),
        session_secret=secret,
        family_calendar_id=env["FAMILY_CALENDAR_ID"].strip(),
        family_emails=tuple(emails),
        app_base_url=env["APP_BASE_URL"].strip().rstrip("/"),
    )
