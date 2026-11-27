import json
import re

from tests.conftest import session_cookie, set_session, sign_in


def test_root_anonymous_shows_login_link(app_client):
    r = app_client.get("/")
    assert r.status_code == 200
    assert 'href="/login"' in r.text
    assert "csrf-token" not in r.text
    assert 'id="calendar"' not in r.text


def test_root_signed_in_has_csrf_meta_and_calendar_div(app_client, settings):
    sign_in(app_client, settings, csrf="abc123")
    r = app_client.get("/")
    assert r.status_code == 200
    assert '<meta name="csrf-token" content="abc123">' in r.text
    assert 'id="calendar"' in r.text
    assert 'href="/logout"' in r.text
    assert 'src="/static/calendar.js"' in r.text
    assert 'data-me="mom@gmail.com"' in r.text
    assert r.headers["cache-control"] == "no-store"


def test_removed_user_sees_login_not_calendar(app_client, settings):
    sign_in(app_client, settings, email="exmember@gmail.com")
    r = app_client.get("/")
    assert r.status_code == 200 and 'id="calendar"' not in r.text and 'href="/login"' in r.text


def test_root_escapes_hostile_name(app_client, settings):
    sign_in(app_client, settings, name="<script>alert(1)</script>")
    r = app_client.get("/")
    assert "<script>alert(1)</script>" not in r.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in r.text


def members_from(html):
    raw = re.search(r"data-members='([^']*)'", html).group(1)
    return json.loads(raw)


def test_members_colors_follow_family_emails_order(app_client, settings):
    sign_in(app_client, settings)
    members = members_from(app_client.get("/").text)
    assert [m["email"] for m in members] == ["mom@gmail.com", "dad@gmail.com"]
    assert members[0]["color"] != members[1]["color"]
    assert all(re.fullmatch(r"#[0-9a-f]{6}", m["color"]) for m in members)


def test_member_colors_wrap_after_palette(app_client, settings):
    from app.config import Settings
    from app.main import create_app
    from fastapi.testclient import TestClient

    many = Settings(**{**settings.__dict__, "family_emails": tuple(f"u{i}@gmail.com" for i in range(10))})
    c = TestClient(create_app(many), base_url=many.app_base_url, follow_redirects=False)
    set_session(c, session_cookie(many, "u0@gmail.com"))
    members = members_from(c.get("/").text)
    assert len(members) == 10 and members[8]["color"] == members[0]["color"]


def test_fullcalendar_tag_pinned_with_integrity(app_client, settings):
    sign_in(app_client, settings)
    html = app_client.get("/").text
    tag = re.search(r"<script[^>]*cdn\.jsdelivr\.net[^>]*>", html).group(0)
    assert re.search(r"fullcalendar@6\.\d+\.\d+/index\.global\.min\.js", tag)
    assert re.search(r'integrity="sha384-[A-Za-z0-9+/]+=*"', tag)
    assert 'crossorigin="anonymous"' in tag


def test_static_assets_served(app_client):
    for path, kind in (("/static/calendar.js", "javascript"), ("/static/style.css", "css")):
        r = app_client.get(path)
        assert r.status_code == 200 and kind in r.headers["content-type"], path


def test_no_inline_scripts_or_handlers(app_client, settings):
    for client_state in ("anon", "signed-in"):
        if client_state == "signed-in":
            sign_in(app_client, settings)
        r = app_client.get("/")
        html = r.text
        assert r.status_code == 200, client_state
        assert ("<script" in html) == (client_state == "signed-in"), client_state
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), client_state
        assert not re.search(r"\son[a-z]+\s*=", html), client_state
        assert "javascript:" not in html


def test_page_has_mobile_viewport(app_client, settings):
    sign_in(app_client, settings)
    assert 'name="viewport" content="width=device-width' in app_client.get("/").text


def test_event_form_has_expected_fields(app_client, settings):
    sign_in(app_client, settings)
    html = app_client.get("/").text
    for field_id in ("event-title", "event-all-day", "event-start", "event-end", "event-location", "event-notes", "event-attendees", "event-delete", "event-error"):
        assert f'id="{field_id}"' in html, field_id


def test_css_hidden_attribute_always_wins(app_client):
    # `.button { display: inline-flex }` would otherwise un-hide buttons marked `hidden` (e.g. Delete on a new event)
    css = app_client.get("/static/style.css").text
    assert re.search(r"\[hidden\]\s*\{[^}]*display:\s*none\s*!important", css)


def test_css_mobile_dialog_is_full_screen(app_client):
    css = app_client.get("/static/style.css").text
    mobile = css.split("@media (max-width: 699px)")[1]
    assert "max-width: none" in mobile and "width: 100vw" in mobile
