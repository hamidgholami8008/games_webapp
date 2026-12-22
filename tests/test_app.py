"""Application tests run the real migrations, FastAPI lifespan and scheduler on a private DB."""

import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, event
from sqlalchemy.orm import sessionmaker

from app import auth, db, main, matching, sync
from app.models import Source

WRITE = {"x-gamedeck": "1"}
ORIGIN = "https://testserver"
CREDENTIALS = {"username": "pilot", "password": "test-only access phrase"}


@contextmanager
def isolated_app(tmp_path, monkeypatch):
    path = tmp_path / "dashboard.db"
    engine = create_engine(URL.create("sqlite", database=str(path)))
    event.listen(engine, "connect", db.configure)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db, "DATABASE", path)
    monkeypatch.setattr(db, "engine", engine)
    for module in (db, main, sync, auth):
        monkeypatch.setattr(module, "Session", factory)
    for key in ("IGDB_CLIENT_ID", "IGDB_CLIENT_SECRET", "RAWG_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GAMEDECK_ORIGIN", ORIGIN)
    monkeypatch.delenv("GAMEDECK_ALT_ORIGIN", raising=False)
    monkeypatch.delenv("GAMEDECK_PAGES_ORIGIN", raising=False)
    monkeypatch.setenv("GAMEDECK_USERNAME", CREDENTIALS["username"])
    monkeypatch.setenv("GAMEDECK_PASSWORD", CREDENTIALS["password"])
    frontend = tmp_path / "dist"
    frontend.mkdir()
    (frontend / "index.html").write_text("<html>GameDeck</html>", encoding="utf-8")
    (frontend / "icon.svg").write_text("<svg/>", encoding="utf-8")
    monkeypatch.setattr(main, "dist", frontend)

    # Disable only the periodic trigger. A manual refresh still runs real worker threads.
    monkeypatch.setattr(sync.Scheduler, "start", lambda self: None)
    transport = httpx.MockTransport(lambda request: httpx.Response(503))
    monkeypatch.setattr(sync, "HTTP", lambda: httpx.Client(transport=transport))
    try:
        yield main.app
    finally:
        engine.dispose()


@pytest.fixture
def client(tmp_path, monkeypatch):
    with isolated_app(tmp_path, monkeypatch) as app, TestClient(app, base_url=ORIGIN) as browser:
        assert browser.post("/api/auth/login", headers=WRITE, json=CREDENTIALS).status_code == 200
        yield browser


def game(external_id, title, days=0, **extra):
    return {
        "source": "igdb",
        "external_id": external_id,
        "title": title,
        "release_date": (datetime.now(UTC).date() + timedelta(days=days)).isoformat(),
        "cover": "https://example.org/cover.jpg",
        "platforms": ["PC"],
        "genres": ["Action"],
        **extra,
    }


def source(client, slug):
    status = client.get("/api/status").json()
    return next(row for row in status["sources"] if row["slug"] == slug)


def test_search_migration_prefix_alias_facets_and_watchlist(client):
    assert client.get("/api/games").json() == {"items": [], "total": 0}
    with db.Session.begin() as session:
        first = matching.ingest_game(
            session, game("1", "Flight", aliases=["Étoile du Nord"], players=5)
        ).game_id
        matching.ingest_game(session, game("2", "Orbit", 30, players=2, genres=["Puzzle"]))

    assert client.get("/api/facets").json() == {
        "genres": ["Action", "Puzzle"],
        "platforms": ["PC"],
    }
    query = {"q": '"eto* nor"', "platform": "PC", "genre": "Action"}
    hits = client.get("/api/games", params=query).json()
    assert hits["total"] == 1 and hits["items"][0]["id"] == first
    assert client.get("/api/games?period=recent").json()["total"] == 1
    assert client.get("/api/games?period=upcoming").json()["items"][0]["title"] == "Orbit"
    page = client.get("/api/games?limit=1&offset=1&sort=players").json()
    assert page["total"] == 2 and page["items"][0]["title"] == "Orbit"
    assert client.get("/api/games?limit=0").status_code == 422

    path = f"/api/games/{first}/watchlist"
    assert client.put(path, headers=WRITE, json={"watchlisted": True}).json()["watchlisted"]
    assert client.get("/api/games?watched=true").json()["total"] == 1
    with db.Session.begin() as session:
        matching.ingest_game(session, game("1", "Flight", aliases=["North Star"]))
    assert client.get("/api/games", params=query).json()["total"] == 0
    hits = client.get("/api/games?q=star").json()
    assert hits["total"] == 1 and hits["items"][0]["watchlisted"]
    assert client.get("/api/games/9999").status_code == 404


def test_home_detail_cluster_and_preferences(client):
    with db.Session.begin() as session:
        gid = matching.ingest_game(
            session, game("1", "Astral Flight", critic_rating=96, igdb_rating=85)
        ).game_id
        matching.ingest_game(session, game("2", "Future", 60, platforms=["PS5"]))
        for provider in ("ign", "gematsu"):
            matching.ingest_news(
                session,
                {
                    "external_id": "story",
                    "source": provider,
                    "url": f"https://{provider}.example.org/launch",
                    "title": "Astral Flight launches today",
                    "published": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
                },
            )
        matching.ingest_news(
            session,
            {
                "external_id": "latest",
                "source": "ign",
                "url": "https://ign.example.org/story",
                "title": "Industry update",
                "published": datetime.now(UTC).isoformat(),
            },
        )
    home = client.get("/api/home").json()
    assert home["recent"][0]["metacritic"] is None
    assert home["recent"][0]["igdb_rating"] == 85
    assert home["upcoming"][0]["title"] == "Future"
    assert len(home["news"]) == 2
    assert len(home["news"][0]["links"]) == 2
    (related,) = client.get(f"/api/games/{gid}").json()["news"]
    assert related["id"] == home["news"][0]["id"]
    prefs = {"prioritize_watchlist": False, "pc_only": True}
    response = client.put("/api/preferences", headers=WRITE, json=prefs)
    assert response.json() == prefs
    assert not client.get("/api/home").json()["upcoming"]
    assert client.get("/api/status").json()["pc_only"]


def test_manual_listing_assignment_survives_reingestion_and_can_be_reset(client):
    row = {
        "title": "Other title",
        "source": "vgdl",
        "url": "https://vgdl.ir/story/",
        "external_id": "post",
        "version": "1.0",
    }
    with db.Session.begin() as session:
        gid = matching.ingest_game(session, game("1", "Flight")).game_id
        matching.ingest_listing(session, row)
    (entry,) = client.get("/api/records?view=unmatched&source=vgdl&q=other").json()["items"]
    path = f"/api/records/{entry['id']}"
    assert client.put(path, headers=WRITE, json={"action": "assign"}).status_code == 422
    assert client.put(path, headers=WRITE, json={"action": "assign", "game_id": gid}).json()[
        "saved"
    ]
    with db.Session.begin() as session:
        matching.ingest_listing(session, row)
    (manual,) = client.get("/api/records?view=manual").json()["items"]
    assert manual["game_id"] == gid and manual["canonical"] == "Flight"
    detail = client.get(f"/api/games/{gid}").json()
    assert [v["version"] for v in detail["listings"]["VGDL"]] == ["1.0"]
    assert client.put(path, headers=WRITE, json={"action": "reset"}).json()["saved"]
    assert not client.get(f"/api/games/{gid}").json()["listings"]


def test_source_controls_and_write_guard(client):
    assert not source(client, "igdb")["configured"]
    assert client.post("/api/refresh?source=igdb", headers=WRITE).json()["queued"] == []
    assert client.post("/api/refresh?source=unknown", headers=WRITE).status_code == 404
    assert client.post("/api/refresh").status_code == 403
    foreign = {**WRITE, "Origin": "https://unrelated.example.org"}
    assert client.post("/api/refresh", headers=foreign).status_code == 403
    broken = {**WRITE, "Origin": "https://["}
    assert client.post("/api/refresh", headers=broken).status_code == 403
    body = {"enabled": False, "interval": 90}
    route = "/api/sources/ign"
    assert client.put(route, headers=WRITE, json={**body, "interval": 0}).status_code == 422
    assert client.put(route, headers=WRITE, json=body).json() == body
    sync.initialize()
    status = source(client, "ign")
    assert status["interval"] == 90 and not status["enabled"]
    assert client.post("/api/refresh?source=ign", headers=WRITE).json()["queued"] == []


def test_reviews_wide_art_and_separate_critic_scores(client):
    with db.Session.begin() as session:
        gid = matching.ingest_game(
            session,
            game(
                "11",
                "Moon Flight",
                steam_id="44",
                critic_rating=84,
                background="https://example.org/logo.jpg",
            ),
        ).game_id
        hero = "https://example.org/library_hero.jpg"
        matching.ingest_game(
            session,
            {
                "source": "steam",
                "external_id": "44",
                "title": "Moon Flight",
                "background": hero,
                "steam_positive": 89,
                "steam_reviews": 302,
            },
        )
        matching.ingest_news(
            session,
            {
                "source": "eurogamer_reviews",
                "external_id": "111",
                "title": "Moon Flight review",
                "url": "https://example.org/review",
            },
        )
    detail = client.get(f"/api/games/{gid}").json()
    assert detail["reviews"][0]["links"][0]["name"] == "Eurogamer"
    assert detail["background"] == hero
    assert detail["critic_rating"] == 84 and detail["metacritic"] is None
    assert detail["steam_positive"] == 89 and detail["steam_reviews"] == 302
    assert not detail["news"]


def wait_for_idle(client):
    deadline = time.monotonic() + 5
    while client.get("/api/status").json()["running"]:
        assert time.monotonic() < deadline, "Worker failed to return to idle"
        time.sleep(0.01)


def test_refresh_deduplication_intervals_failure_isolation_and_cache(client, monkeypatch):
    started = threading.Event()
    release = threading.Event()

    def load(http, state, games):
        started.set()
        release.wait(5)
        state["cursor"] = "page-1"
        return [{"source": "steam", "external_id": "1", "title": "Flight"}]

    monkeypatch.setattr(sync.catalog, "steam", load)
    refresh = "/api/refresh?source=steam"
    try:
        assert client.post(refresh, headers=WRITE).json()["queued"] == ["steam"]
        assert started.wait(5)
        assert client.post(refresh, headers=WRITE).json()["queued"] == []
        assert client.get("/api/games").json()["total"] == 0
    finally:
        release.set()
    wait_for_idle(client)
    success = source(client, "steam")
    assert success["count"] == 1 and success["last_success"] and not success["error"]
    assert main.app.state.jobs.schedule(only="steam") == []

    def fail(http, state, games):
        state["cursor"] = "page-2"
        raise httpx.TimeoutException("provider error with confidential details")

    def news(http, source, state):
        yield {
            "source": source,
            "external_id": "1",
            "url": "https://example.org/flight",
            "title": "Flight ships",
        }

    monkeypatch.setattr(sync.catalog, "steam", fail)
    monkeypatch.setattr(sync.feeds, "news", news)
    assert client.post(refresh, headers=WRITE).json()["queued"] == ["steam"]
    assert client.post("/api/refresh?source=ign", headers=WRITE).json()["queued"] == ["ign"]
    wait_for_idle(client)
    status = source(client, "steam")
    assert status["last_success"] == success["last_success"]
    assert status["error"] and "confidential" not in client.get("/api/status").text
    with db.Session() as session:
        assert session.get(Source, "steam").state == {"cursor": "page-1"}
    assert client.get("/api/games").json()["total"] == 1
    assert client.get("/api/home").json()["news"][0]["title"] == "Flight ships"


def test_scheduled_crawlers_and_late_catalog_match(client, monkeypatch):
    def listings(http, slug, state):
        if slug == "vgdl":
            raise PermissionError("access denied")
        yield {
            "source": slug,
            "title": "Flight",
            "url": "https://example.org/post",
            "external_id": "post",
        }

    def igdb(http, state, games, unmatched=None):
        assert unmatched == ["Flight"]
        yield game("42", "Flight")

    monkeypatch.setattr(sync.feeds, "listings", listings)
    monkeypatch.setattr(sync.catalog, "igdb", igdb)
    jobs = main.app.state.jobs
    for slug in ("vgdl", "p30day"):
        assert jobs.schedule(only=slug) == [slug]
    wait_for_idle(client)
    assert source(client, "vgdl")["error"] and not source(client, "vgdl")["last_success"]
    assert source(client, "p30day")["last_success"]
    assert client.get("/api/records?view=unmatched").json()["items"][0]["title"] == "Flight"
    monkeypatch.setenv("IGDB_CLIENT_ID", "test-id")
    monkeypatch.setenv("IGDB_CLIENT_SECRET", "test-secret")
    assert jobs.schedule(only="igdb") == ["igdb"]
    wait_for_idle(client)
    assert source(client, "igdb")["last_success"]
    assert "test-secret" not in client.get("/api/status").text
    assert not client.get("/api/records?view=unmatched").json()["items"]
    gid = client.get("/api/games").json()["items"][0]["id"]
    assert client.get(f"/api/games/{gid}").json()["listings"]["P30Day"][0]["title"] == "Flight"
