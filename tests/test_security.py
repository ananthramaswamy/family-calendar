import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.security import (
    CSP,
    RateLimiter,
    SecurityHeadersMiddleware,
    TokenBox,
    client_ip,
    csrf_ok,
    new_csrf_token,
    same_origin,
)


def test_tokenbox_roundtrip():
    box = TokenBox("a" * 40)
    assert box.open(box.seal({"access_token": "abc", "refresh_token": "def"})) == {
        "access_token": "abc",
        "refresh_token": "def",
    }


def test_tokenbox_wrong_secret_returns_none():
    sealed = TokenBox("a" * 40).seal({"x": 1})
    assert TokenBox("b" * 40).open(sealed) is None


def test_tokenbox_tampered_returns_none():
    box = TokenBox("a" * 40)
    sealed = box.seal({"x": 1})
    assert box.open(sealed[:-4] + "AAAA") is None
    assert box.open("not-a-token") is None
    assert box.open("") is None


def test_tokenbox_sealed_value_hides_plaintext():
    sealed = TokenBox("a" * 40).seal({"access_token": "ya29.SECRETVALUE"})
    assert "SECRETVALUE" not in sealed


def test_csrf_ok_matching():
    t = new_csrf_token()
    assert len(t) >= 32
    assert csrf_ok(t, t)
    assert new_csrf_token() != t


@pytest.mark.parametrize("session,header", [(None, "x"), ("x", None), ("", ""), ("a", "b"), ("x", "")])
def test_csrf_ok_rejects_missing_empty_mismatch(session, header):
    assert not csrf_ok(session, header)


def req(headers):
    return SimpleNamespace(headers={k.lower(): v for k, v in headers.items()})


BASE = "http://localhost:8000"


def test_same_origin_matching_origin_passes():
    assert same_origin(req({"Origin": BASE}), BASE)


def test_same_origin_foreign_origin_fails():
    assert not same_origin(req({"Origin": "https://evil.com"}), BASE)


def test_same_origin_lookalike_origin_fails():
    assert not same_origin(req({"Origin": "http://localhost:8000.evil.com"}), BASE)


def test_same_origin_referer_fallback():
    assert same_origin(req({"Referer": BASE + "/some/page?x=1"}), BASE)
    assert not same_origin(req({"Referer": "https://evil.com/x"}), BASE)


def test_same_origin_neither_header_fails():
    assert not same_origin(req({}), BASE)


def test_rate_limiter_blocks_then_recovers():
    now = [0.0]
    rl = RateLimiter(2, 10, clock=lambda: now[0])
    assert rl.allow("ip1") and rl.allow("ip1")
    assert not rl.allow("ip1")
    assert rl.allow("ip2")  # independent key
    now[0] = 11.0
    assert rl.allow("ip1")


def make_app(secure):
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware, secure=secure)

    @app.get("/page")
    def page():
        return {"ok": True}

    @app.get("/static/x")
    def static_x():
        return {"ok": True}

    return TestClient(app)


def test_headers_present_on_response():
    r = make_app(secure=False).get("/page")
    assert r.headers["content-security-policy"] == CSP
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "same-origin"
    assert r.headers["cache-control"] == "no-store"
    assert "strict-transport-security" not in r.headers


def test_hsts_only_when_secure():
    assert "max-age=31536000" in make_app(secure=True).get("/page").headers["strict-transport-security"]


def test_no_store_absent_on_static():
    r = make_app(secure=False).get("/static/x")
    assert "cache-control" not in r.headers
    assert r.headers["x-frame-options"] == "DENY"


def test_csp_is_locked_down():
    assert "default-src 'none'" in CSP
    assert "frame-ancestors 'none'" in CSP
    assert "font-src data:" in CSP  # FullCalendar embeds its icon font as a data: URI
    assert "script-src 'self' https://cdn.jsdelivr.net" in CSP
    assert "'unsafe-inline'" not in CSP.split("script-src")[1].split(";")[0]


def fake_request(headers=None, host="9.9.9.9"):
    return SimpleNamespace(headers={k.lower(): v for k, v in (headers or {}).items()}, client=SimpleNamespace(host=host))


def test_client_ip_uses_rightmost_forwarded_entry():
    # the right-most entry is the one appended by the trusted proxy; everything left of it is client-controlled
    assert client_ip(fake_request({"X-Forwarded-For": "6.6.6.6, 7.7.7.7, 1.2.3.4"})) == "1.2.3.4"
    assert client_ip(fake_request({"X-Forwarded-For": " 1.2.3.4 "})) == "1.2.3.4"


def test_client_ip_falls_back_to_socket_peer():
    assert client_ip(fake_request()) == "9.9.9.9"
    assert client_ip(fake_request({"X-Forwarded-For": ""})) == "9.9.9.9"


def test_rate_limiter_memory_is_bounded():
    now = [0.0]
    rl = RateLimiter(5, 60, clock=lambda: now[0], max_keys=100)
    for i in range(1000):
        rl.allow(f"ip{i}")
    assert len(rl) <= 100
