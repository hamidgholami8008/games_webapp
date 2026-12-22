import pytest
from fastapi.testclient import TestClient

from app import auth
from tests.test_app import CREDENTIALS, ORIGIN, WRITE, isolated_app

PAGES = "https://owner.github.io"
SECONDARY = "https://alternate.example"
READ = {"Origin": PAGES}
SUBMIT = {**READ, **WRITE}
LOGIN = "/api/auth/login"
SESSION = "/api/auth/session"


@pytest.fixture
def browser(tmp_path, monkeypatch):
    with isolated_app(tmp_path, monkeypatch) as app:
        monkeypatch.setenv("GAMEDECK_ALT_ORIGIN", SECONDARY)
        monkeypatch.setenv("GAMEDECK_PAGES_ORIGIN", PAGES)
        with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
            yield client


def test_pages_cors_is_scoped_to_api_and_primary_host(browser):
    headers = {
        **READ,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-gamedeck",
    }
    allowed = browser.options(LOGIN, headers=headers)
    assert allowed.status_code == 204
    assert allowed.headers["access-control-allow-origin"] == PAGES
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert "x-gamedeck" in allowed.headers["access-control-allow-headers"].lower()
    assert "PUT" in allowed.headers["access-control-allow-methods"]
    assert "Origin" in allowed.headers["vary"]
    for path in (SECONDARY + LOGIN, "/settings", "/healthz"):
        assert "access-control-allow-origin" not in browser.options(path, headers=headers).headers
    for origin in ("null", "https://other.github.io", PAGES + ".evil.example"):
        response = browser.options(LOGIN, headers={**headers, "Origin": origin})
        assert "access-control-allow-origin" not in response.headers
        denied = browser.post(LOGIN, headers={**WRITE, "Origin": origin}, json=CREDENTIALS)
        assert denied.status_code == 403
    assert browser.post(LOGIN, headers=READ, json=CREDENTIALS).status_code == 403
    assert browser.post(SECONDARY + LOGIN, headers=SUBMIT, json=CREDENTIALS).status_code == 403


def test_pages_auth_is_partitioned_and_independent(browser):
    anon = browser.get("/api/home", headers=READ)
    assert anon.status_code == 401
    assert anon.headers["access-control-allow-origin"] == PAGES
    signin = browser.post(LOGIN, headers=SUBMIT, json=CREDENTIALS)
    assert signin.status_code == 200
    cookie = signin.headers["set-cookie"].lower()
    for part in ("__host-gamedeck-pages=", "partitioned", "secure", "httponly", "samesite=none"):
        assert part in cookie
    assert "domain=" not in cookie
    assert browser.get(SESSION).status_code == 401
    assert browser.get(SESSION, headers=READ).status_code == 200
    own = browser.post(LOGIN, headers=WRITE, json=CREDENTIALS)
    assert "partitioned" not in own.headers["set-cookie"].lower()
    assert browser.get(SESSION).status_code == 200
    changed = browser.put(
        "/api/auth/account",
        headers=SUBMIT,
        json={"current_password": CREDENTIALS["password"], "username": "updated"},
    )
    assert changed.status_code == 200
    assert "partitioned" in changed.headers["set-cookie"].lower()
    assert browser.get(SESSION).status_code == 401
    assert browser.get(SESSION, headers=READ).json() == {"username": "updated"}
    logout = browser.post("/api/auth/logout", headers=SUBMIT)
    assert logout.status_code == 200
    assert "partitioned" in logout.headers["set-cookie"].lower()
    assert "max-age=0" in logout.headers["set-cookie"].lower()
    assert browser.get(SESSION, headers=READ).status_code == 401


def test_pages_disabled_by_default(tmp_path, monkeypatch):
    with isolated_app(tmp_path, monkeypatch) as app, TestClient(app, base_url=ORIGIN) as client:
        assert client.post(LOGIN, headers=SUBMIT, json=CREDENTIALS).status_code == 403
        assert "access-control-allow-origin" not in client.get(SESSION, headers=READ).headers


@pytest.mark.parametrize("frontend", [ORIGIN, PAGES + "/games_webapp", "https://*.github.io"])
def test_invalid_pages_origins_fail_closed(monkeypatch, frontend):
    monkeypatch.setenv("GAMEDECK_ORIGIN", ORIGIN)
    monkeypatch.setenv("GAMEDECK_PAGES_ORIGIN", frontend)
    with pytest.raises(RuntimeError, match="GAMEDECK_"):
        auth.pages_origins()
