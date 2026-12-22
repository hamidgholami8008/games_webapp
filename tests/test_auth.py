"""Verify access control with the real HTTP stack, migrations and a temporary SQLite file."""

import time
from urllib.parse import parse_qs, urlsplit

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import auth, db
from app.models import Account, LoginSession
from tests.test_app import CREDENTIALS, ORIGIN, WRITE, isolated_app

LOGIN = "/api/auth/login"
ACCOUNT = "/api/auth/account"
SESSION = "/api/auth/session"
LOGOUT = "/api/auth/logout"
COOKIE = "__Host-gamedeck"


@pytest.fixture
def browser(tmp_path, monkeypatch):
    with (
        isolated_app(tmp_path, monkeypatch) as app,
        TestClient(app, base_url=ORIGIN, follow_redirects=False) as client,
    ):
        yield client


def sign_in(browser, credentials=CREDENTIALS):
    response = browser.post(LOGIN, headers=WRITE, json=credentials)
    assert response.status_code == 200
    assert response.json() == {"username": credentials["username"]}
    return response


def test_anonymous_access_limited_to_login_static_assets_and_health(browser):
    assert browser.get("/login").status_code == 200
    assert browser.get("/icon.svg").status_code == 200
    assert browser.get("/healthz").json() == {"ok": True}
    for path in ("/", "/library?genre=Action", "/watchlist", "/game/1", "/settings"):
        response = browser.get(path)
        assert response.is_redirect
        location = urlsplit(response.headers["location"])
        assert location.path == "/login"
        assert parse_qs(location.query)["next"] == [path]
    for path in (
        SESSION,
        "/api/home",
        "/api/facets",
        "/api/status",
        "/api/games",
        "/api/games/1",
        "/api/records",
    ):
        assert browser.get(path).status_code == 401
    for path in (
        ACCOUNT,
        "/api/preferences",
        "/api/sources/ign",
        "/api/games/1/watchlist",
        "/api/records/1",
    ):
        # Authentication should run before request validation and database lookups.
        assert browser.put(path, headers=WRITE, json={}).status_code == 401
    assert browser.post("/api/refresh", headers=WRITE).status_code == 401
    sign_in(browser)
    assert browser.post("/api/auth/register", headers=WRITE, json=CREDENTIALS).status_code in (
        404,
        405,
    )
    assert browser.app.openapi_url is None


def test_invalid_login_origin_and_validation_are_safe(browser):
    assert browser.post(LOGIN, json=CREDENTIALS).status_code == 403
    headers = {**WRITE, "Origin": "https://another.example"}
    assert browser.post(LOGIN, json=CREDENTIALS, headers=headers).status_code == 403
    wrong_name = browser.post(LOGIN, headers=WRITE, json={**CREDENTIALS, "username": "other"})
    wrong_password = browser.post(
        LOGIN, headers=WRITE, json={**CREDENTIALS, "password": "no access for me"}
    )
    assert wrong_name.status_code == wrong_password.status_code == 401
    assert wrong_name.json() == wrong_password.json()
    assert COOKIE not in browser.cookies
    assert browser.get(SESSION).status_code == 401
    sign_in(browser)
    for change in ({"new_password": "unsafe"}, {"username": " "}, {"username": "a" * 65}):
        body = {"username": "pilot", "current_password": CREDENTIALS["password"], **change}
        response = browser.put(ACCOUNT, headers=WRITE, json=body)
        assert response.status_code == 422
        assert CREDENTIALS["password"] not in response.text
        assert "unsafe" not in response.text
    assert browser.get(SESSION).json() == {"username": "pilot"}


def test_two_https_origins_keep_logins_separate_and_reject_cross_site_writes(tmp_path, monkeypatch):
    alternate = "https://second.example:8443"
    with isolated_app(tmp_path, monkeypatch) as app:
        monkeypatch.setenv("GAMEDECK_ALT_ORIGIN", alternate + "/")
        with TestClient(app, base_url=ORIGIN) as browser:
            for site, other in ((ORIGIN, alternate), (alternate, ORIGIN)):
                assert browser.get(site + SESSION).status_code == 401
                own = {**WRITE, "Origin": site}
                other_site = {**WRITE, "Origin": other}
                denied = browser.post(site + LOGIN, headers=other_site, json=CREDENTIALS)
                assert denied.status_code == 403
                signed_in = browser.post(site + LOGIN, headers=own, json=CREDENTIALS)
                assert signed_in.status_code == 200
                cookie = signed_in.headers["set-cookie"].lower()
                assert (
                    "__host-gamedeck=" in cookie and "secure" in cookie and "domain=" not in cookie
                )
                assert browser.post(site + LOGOUT, headers=other_site).status_code == 403
                assert browser.get(site + SESSION).status_code == 200
            for site in ("https://second.example", "https://unknown.example"):
                headers = {**WRITE, "Origin": site}
                assert (
                    browser.post(site + LOGIN, headers=headers, json=CREDENTIALS).status_code == 403
                )
                assert (
                    browser.post(site + LOGIN, headers=WRITE, json=CREDENTIALS).status_code == 403
                )


@pytest.mark.parametrize(
    "primary, alternate",
    [
        ("", ORIGIN),
        ("/", ""),
        ("http://testserver", ""),
        (ORIGIN, "http://alternate.example"),
        (ORIGIN, "https://*.example"),
        (ORIGIN, "https://alternate.example/path"),
        (ORIGIN, "https://user@alternate.example"),
        (ORIGIN, "https://alternate.example:65536"),
    ],
)
def test_invalid_origins_fail_at_startup(monkeypatch, primary, alternate):
    monkeypatch.setenv("GAMEDECK_ORIGIN", primary)
    monkeypatch.setenv("GAMEDECK_ALT_ORIGIN", alternate)
    with pytest.raises(RuntimeError, match="GAMEDECK_"):
        auth.initialize()


def test_local_login_without_https_origins(tmp_path, monkeypatch):
    site = "http://localhost:8000"
    with isolated_app(tmp_path, monkeypatch) as app:
        monkeypatch.delenv("GAMEDECK_ORIGIN")
        with TestClient(app, base_url=site) as browser:
            signed_in = browser.post(LOGIN, headers={**WRITE, "Origin": site}, json=CREDENTIALS)
            assert signed_in.status_code == 200
            assert "gamedeck_local=" in signed_in.headers["set-cookie"]
            assert browser.get(SESSION).status_code == 200


def test_session_cookie_is_persistent_and_only_digests_are_stored(browser):
    response = browser.post(LOGIN, headers={**WRITE, "Origin": ORIGIN}, json=CREDENTIALS)
    assert response.status_code == 200
    header = response.headers["set-cookie"].lower()
    for attribute in ("secure", "httponly", "samesite=lax", "path=/", "max-age=2592000"):
        assert attribute in header
    assert "domain=" not in header
    token = browser.cookies[COOKIE]
    with db.Session() as session:
        account = session.get(Account, 1)
        assert account.username == "pilot"
        assert account.password_hash.startswith("$argon2id$")
        assert PasswordHasher().verify(account.password_hash, CREDENTIALS["password"])
        (saved,) = session.scalars(select(LoginSession))
        assert token not in saved.digest
        assert abs(saved.expires_at - (time.time() + 30 * 86400)) < 60
    assert browser.get("/settings").status_code == 200
    assert browser.get(SESSION).json() == {"username": "pilot"}
    assert "no-store" in browser.get("/api/home").headers["cache-control"]
    assert browser.get(SESSION, headers={"cookie": f"{COOKIE}=invalid"}).status_code == 401
    assert browser.post(LOGOUT).status_code == 403
    assert browser.get(SESSION).status_code == 200


def test_logout_revokes_cookie_even_if_replayed_and_expiration_is_server_side(browser):
    sign_in(browser)
    token = browser.cookies[COOKIE]
    assert browser.post(LOGOUT, headers=WRITE).status_code == 200
    assert COOKIE not in browser.cookies
    assert browser.get(SESSION, headers={"cookie": f"{COOKIE}={token}"}).status_code == 401
    sign_in(browser)
    with db.Session.begin() as session:
        saved = session.scalar(select(LoginSession))
        saved.expires_at = int(time.time()) - 1
    assert browser.get(SESSION).status_code == 401
    assert browser.get("/api/status").status_code == 401
    assert browser.get("/settings").is_redirect


def test_account_changes_invalidate_other_sessions_and_survive_restart(tmp_path, monkeypatch):
    password = CREDENTIALS["password"]
    changed = {"username": "captain", "password": "a different test phrase"}
    with isolated_app(tmp_path, monkeypatch) as app:
        with TestClient(app, base_url=ORIGIN) as first:
            sign_in(first)
            other_token = first.cookies[COOKIE]
            first.cookies.clear()
            sign_in(first)
            token = first.cookies[COOKIE]
            assert token != other_token
            rename = {"username": changed["username"], "current_password": password}
            wrong = {**rename, "current_password": "incorrect confirmation"}
            assert first.put(ACCOUNT, headers=WRITE, json=wrong).status_code == 400
            assert first.cookies[COOKIE] == token
            assert first.put(ACCOUNT, headers=WRITE, json=rename).json() == {"username": "captain"}
            renewed = first.cookies[COOKIE]
            assert renewed != token
            for old in (token, other_token):
                assert first.get(SESSION, headers={"cookie": f"{COOKIE}={old}"}).status_code == 401
            update = {**rename, "new_password": changed["password"]}
            assert first.put(ACCOUNT, headers=WRITE, json=update).status_code == 200
            assert first.cookies[COOKIE] != renewed
            cookie = first.cookies[COOKIE]

        # Reboot with original bootstrap values and the same database.
        with TestClient(app, base_url=ORIGIN) as second:
            assert second.get(SESSION, headers={"cookie": f"{COOKIE}={cookie}"}).json() == {
                "username": "captain"
            }
            assert second.get(SESSION, headers={"cookie": f"{COOKIE}={renewed}"}).status_code == 401
            old = {**changed, "password": password}
            assert second.post(LOGIN, headers=WRITE, json=old).status_code == 401
            sign_in(second, changed)

        # A first-boot secret can be safely removed after the account exists.
        monkeypatch.delenv("GAMEDECK_PASSWORD", raising=False)
        monkeypatch.delenv("GAMEDECK_USERNAME", raising=False)
        with TestClient(app, base_url=ORIGIN) as without_bootstrap:
            sign_in(without_bootstrap, changed)


def test_login_rate_limit_is_not_bypassed_by_changing_username(browser):
    for attempt in range(9):
        bad = {**CREDENTIALS, "username": f"other-{attempt}"}
        response = browser.post(LOGIN, headers=WRITE, json=bad)
        assert response.status_code == (401 if attempt < 8 else 429)
    assert COOKIE not in browser.cookies


def test_unprovisioned_install_fails_closed(tmp_path, monkeypatch):
    with isolated_app(tmp_path, monkeypatch) as app:
        monkeypatch.delenv("GAMEDECK_PASSWORD")
        with (
            pytest.raises(RuntimeError, match="Initialize the GameDeck account"),
            TestClient(app, base_url=ORIGIN),
        ):
            pytest.fail("Started without a configured account")
        with db.Session() as session:
            assert session.get(Account, 1) is None


def test_offline_reset_is_explicit_and_revokes_existing_sessions(tmp_path, monkeypatch):
    replacement = {"username": "navigator", "password": "new test passphrase"}
    with isolated_app(tmp_path, monkeypatch) as app:
        with TestClient(app, base_url=ORIGIN) as first:
            sign_in(first)
            token = first.cookies[COOKIE]
        with pytest.raises(ValueError, match="Account exists"):
            auth.install_account(**replacement)
        auth.install_account(**replacement, reset=True)
        with TestClient(app, base_url=ORIGIN) as second:
            assert second.get(SESSION, headers={"cookie": f"{COOKIE}={token}"}).status_code == 401
            assert second.post(LOGIN, headers=WRITE, json=CREDENTIALS).status_code == 401
            sign_in(second, replacement)
