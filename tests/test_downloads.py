"""Manual listing lookups use the real worker pool and an isolated SQLite database."""

import threading
import time

from app import db, main, matching, sync
from app.models import Source
from tests.test_app import WRITE, game, source, wait_for_idle
from tests.test_app import client as client  # noqa: PLC0414 - share the fixture across test modules


def listing(slug, title="Flight"):
    return {
        "title": title,
        "source": slug,
        "url": f"https://{slug}.example.org/flight/",
        "external_id": "flight",
        "version": "1.0",
    }


def results(progress):
    return {row["slug"]: row for row in progress["sources"]}


def test_search_endpoints_require_login_and_valid_game(client, monkeypatch):
    calls = []
    monkeypatch.setattr(sync.feeds, "find_downloads", lambda *args: calls.append(args) or [])
    with db.Session.begin() as session:
        gid = matching.ingest_game(session, game("1", "Flight")).game_id
    missing = "/api/games/999/download-links"
    assert client.post(missing, headers=WRITE).status_code == 404
    assert client.get(missing).status_code == 404
    path = f"/api/games/{gid}/download-links"
    assert {row["state"] for row in client.get(path).json()["sources"]} == {"idle"}
    assert client.post(path).status_code == 403
    started = client.post(path, headers=WRITE).json()
    assert started["running"]
    wait_for_idle(client)
    assert {row["state"] for row in client.get(path).json()["sources"]} == {"empty"}
    assert len(calls) == 2
    client.cookies.clear()
    assert client.get(path).status_code == 401
    assert client.post(path, headers=WRITE).status_code == 401


def test_partial_results_cooldowns_and_preservation_on_failure(client, monkeypatch):
    with db.Session.begin() as session:
        gid = matching.ingest_game(session, game("1", "Flight", aliases=["Airborne"])).game_id
        other = matching.ingest_game(session, game("2", "Flight II")).game_id
        matching.ingest_listing(session, listing("downloadha"))
    calls = []
    release = threading.Event()

    def lookup(http, slug, target):
        calls.append((slug, target))
        if slug == "downloadha":
            release.wait(5)
            raise PermissionError("confidential response")
        # Two versions from one matched page. Do not count the sequel.
        yield listing(slug, "Airborne")
        yield dict(listing(slug, "Airborne"), version="1.1")
        yield dict(listing(slug, "Flight II"), external_id="sequel", url="https://example.org/2/")

    monkeypatch.setattr(sync.feeds, "find_downloads", lookup)
    jobs = main.app.state.jobs
    try:
        snapshot = jobs.download_links(gid, True)
        assert snapshot["running"]
        assert jobs.download_links(gid, True)["running"]
        assert jobs.download_links(other, True)["retry_after"] > 0
        assert jobs.schedule(manual=True, only="downloadha") == []
        deadline = time.monotonic() + 5
        while results(current := jobs.download_links(gid))["vgdl"]["state"] == "loading":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert results(snapshot)["vgdl"]["state"] == "loading"
        assert current["running"] and jobs.revision == 1
        assert results(current)["vgdl"]["state"] == "success"
        assert results(current)["vgdl"]["count"] == 1
        assert len(client.get(f"/api/games/{gid}").json()["listings"]["VGDL"]) == 2
    finally:
        release.set()
    wait_for_idle(client)
    finished = jobs.download_links(gid, True)
    assert not finished["running"] and 0 < finished["retry_after"] <= sync.DOWNLOAD_COOLDOWN
    assert results(finished)["downloadha"]["state"] == "error"
    assert results(finished)["downloadha"]["error"] == "Access restricted by source"
    assert jobs.download_links(other, True)["retry_after"] > 0
    assert sorted(slug for slug, _ in calls) == ["downloadha", "vgdl"]
    assert all(
        target == {"id": gid, "title": "Flight", "aliases": ["Airborne"]} for _, target in calls
    )
    saved = client.get(f"/api/games/{gid}").json()["listings"]
    assert saved["Downloadha"] == [listing("downloadha")]


def test_disabled_and_blocked_hits_and_retry_after_cooldown(client, monkeypatch):
    with db.Session.begin() as session:
        gid = matching.ingest_game(session, game("1", "Flight")).game_id
        matching.ingest_listing(session, listing("vgdl"))
        matching.correct(session, "vgdl", "flight", None)
        session.get(Source, "downloadha").enabled = False
    calls = []

    def lookup(http, slug, target):
        calls.append(slug)
        yield listing(slug)

    monkeypatch.setattr(sync.feeds, "find_downloads", lookup)
    jobs = main.app.state.jobs
    assert jobs.download_links(gid, True)["running"]
    wait_for_idle(client)
    end = results(jobs.download_links(gid))
    assert end["downloadha"]["state"] == "disabled"
    assert end["vgdl"]["state"] == "empty"
    assert not client.get(f"/api/games/{gid}").json()["listings"]
    assert calls == ["vgdl"]
    # Expire the bounded progress cache without sleeping for the cooldown.
    jobs.searches[gid].retry_at = jobs.next_search = time.monotonic() - 1
    assert jobs.download_links(gid, True)["running"]
    wait_for_idle(client)
    assert calls == ["vgdl", "vgdl"]


def test_manual_lookup_waits_only_for_same_site_and_keeps_index_cursor(client, monkeypatch):
    started, release = threading.Event(), threading.Event()
    manual = threading.Event()
    with db.Session.begin() as session:
        gid = matching.ingest_game(session, game("1", "Flight")).game_id

    def index(http, slug, state, games=None):
        assert games == [{"title": "Flight", "aliases": []}]
        started.set()
        release.wait(5)
        state["cursor"] = "page-2"
        return []

    def lookup(http, slug, target):
        if slug == "vgdl":
            manual.set()
        return [listing(slug)]

    monkeypatch.setattr(sync.feeds, "listings", index)
    monkeypatch.setattr(sync.feeds, "find_downloads", lookup)
    jobs = main.app.state.jobs
    try:
        assert jobs.schedule(only="vgdl") == ["vgdl"]
        assert started.wait(5)
        assert jobs.download_links(gid, True)["running"]
        deadline = time.monotonic() + 5
        while results(jobs.download_links(gid))["downloadha"]["state"] == "loading":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert not manual.is_set()
    finally:
        release.set()
    wait_for_idle(client)
    assert manual.is_set()
    assert all(row["state"] == "success" for row in jobs.download_links(gid)["sources"])
    assert source(client, "vgdl")["last_success"]
    assert not source(client, "downloadha")["last_success"]
    with db.Session() as session:
        assert session.get(Source, "vgdl").state == {"cursor": "page-2"}
