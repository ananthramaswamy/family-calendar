import pytest

from app.config import ConfigError, Settings, load_settings

BASE_ENV = {
    "GOOGLE_CLIENT_ID": "cid",
    "GOOGLE_CLIENT_SECRET": "csecret",
    "SESSION_SECRET": "x" * 40,
    "FAMILY_CALENDAR_ID": "cal-id",
    "FAMILY_EMAILS": "mom@gmail.com,dad@gmail.com",
    "APP_BASE_URL": "http://localhost:8000",
}


def env(**overrides):
    e = dict(BASE_ENV)
    e.update(overrides)
    return e


def test_emails_are_normalized():
    s = load_settings(env(FAMILY_EMAILS=" Mom@Gmail.com, dad@gmail.com,,MOM@gmail.com "))
    assert s.family_emails == ("mom@gmail.com", "dad@gmail.com")


def test_base_url_trailing_slash_stripped():
    assert load_settings(env(APP_BASE_URL="https://x.onrender.com/")).app_base_url == "https://x.onrender.com"


def test_missing_vars_listed():
    with pytest.raises(ConfigError) as exc:
        load_settings({})
    for name in BASE_ENV:
        assert name in str(exc.value)


def test_short_session_secret_rejected():
    with pytest.raises(ConfigError, match="SESSION_SECRET"):
        load_settings(env(SESSION_SECRET="short"))


def test_empty_family_emails_rejected():
    with pytest.raises(ConfigError, match="FAMILY_EMAILS"):
        load_settings(env(FAMILY_EMAILS=" , ,"))


def test_secure_cookies_follows_scheme():
    assert load_settings(env(APP_BASE_URL="https://x.onrender.com")).secure_cookies is True
    assert load_settings(env()).secure_cookies is False


def test_is_allowed_case_insensitive():
    s = load_settings(env())
    assert s.is_allowed("MOM@gmail.com")
    assert not s.is_allowed("evil@gmail.com")
    assert not s.is_allowed("")
    assert not s.is_allowed(None)
