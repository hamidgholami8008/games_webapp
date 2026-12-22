"""One scheduler and a bounded pool of I/O workers per application process."""

import logging
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass

import httpx
from sqlalchemy import select

from . import catalog, feeds, matching
from .db import Session, writer
from .http import HTTP, CoolingDown
from .models import Correction, Game, Preferences, Record, Source

# HTTPX's request line can include a RAWG key. Only report sanitized diagnostics.
for logger in ("httpx", "httpcore"):
    logging.getLogger(logger).setLevel(logging.WARNING)

JOBS = {
    "igdb": ("IGDB", "Catalog", 360),
    "steam": ("Steam Store", "Catalog", 180),
    **{
        slug: (name, "Reviews", 180) if slug in feeds.REVIEWS else (name, "News", 30)
        for slug, name in feeds.NEWS.items()
    },
    **{slug: (name, "Listings", 360) for slug, name in feeds.LISTINGS.items()},
    "players": ("Steam players", "Activity", 15),
    "rawg": ("RAWG", "Reviews", 720),
}
DOWNLOAD_SOURCES = ("vgdl", "downloadha")
DOWNLOAD_COOLDOWN = 120


@dataclass
class _DownloadSearch:
    sources: dict[str, dict]
    retry_at: float = 0

    @property
    def running(self):
        return any(row["state"] == "loading" for row in self.sources.values())


def configured(slug):
    required = {"igdb": ["IGDB_CLIENT_ID", "IGDB_CLIENT_SECRET"], "rawg": ["RAWG_API_KEY"]}
    return all(os.getenv(k, "").strip() for k in required.get(slug, ()))


def initialize():
    with writer, Session.begin() as db:
        for slug, (_, _, interval) in JOBS.items():
            if not db.get(Source, slug):
                db.add(Source(slug=slug, interval=interval))
        if not db.get(Preferences, 1):
            db.add(Preferences(id=1))


def diagnostics(exc):
    if isinstance(exc, CoolingDown):
        return "Waiting for source rate limit"
    if isinstance(exc, PermissionError):
        return "Access restricted by source"
    if isinstance(exc, httpx.HTTPStatusError):
        return f"Source returned HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.TimeoutException):
        return "Request timed out"
    if isinstance(exc, httpx.RequestError):
        return "Connection failed"
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return "Unexpected source data"
    return "Sync failed (" + type(exc).__name__ + ")"


def store(batch, ingest):
    with writer, Session.begin() as db:
        for item in batch:
            ingest(db, item)


class Scheduler:
    def __init__(self):
        self.lock = threading.Lock()
        self.pending = set()
        self.stop_event = threading.Event()
        self.pool = ThreadPoolExecutor(3, thread_name_prefix="sync")
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.revision = 0
        self.catalog_ready = threading.Event()
        self.searches: dict[int, _DownloadSearch] = {}
        self.after_sync = {}
        self.next_search = 0.0

    def start(self):
        self.thread.start()

    def stop(self):
        with self.lock:
            self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join()
        self.pool.shutdown(wait=True, cancel_futures=True)

    def loop(self):
        while not self.stop_event.is_set():
            self.schedule()
            self.stop_event.wait(30)

    def schedule(self, manual=False, only=None):
        with Session() as db:
            rows = {s.slug: s for s in db.scalars(select(Source))}
        queued = []
        with self.lock:
            for slug in JOBS:
                s = rows[slug]
                if (
                    (only and slug != only)
                    or slug in self.pending
                    or not s.enabled
                    or not configured(slug)
                ):
                    continue
                interval = s.interval
                if not manual and s.last_attempt and s.last_attempt + 60 * interval > time.time():
                    continue
                self.pending.add(slug)
                if slug == "igdb" and not s.last_success:
                    self.catalog_ready.clear()
                queued.append(slug)
                self.pool.submit(self.run, slug)
        return queued

    def download_links(self, gid, start=False):
        """Return a short-lived progress snapshot. Only an authenticated POST starts work."""
        with Session() as db:
            game = db.execute(
                select(Game.title, Game.data["aliases"].label("aliases")).where(Game.id == gid)
            ).first()
            if not game:
                return None
            enabled = set(
                db.scalars(
                    select(Source.slug).where(Source.slug.in_(DOWNLOAD_SOURCES), Source.enabled)
                )
            )
        with self.lock:
            now = time.monotonic()
            # One game at a time, then a short global pause. Completed searches
            # expire with their per-game cooldown. Only verified listings persist.
            for key, previous in list(self.searches.items()):
                if previous.retry_at and previous.retry_at <= now:
                    del self.searches[key]
            search = self.searches.get(gid)
            if search is None:
                search = _DownloadSearch(
                    {
                        slug: {
                            "slug": slug,
                            "name": feeds.LISTINGS[slug],
                            "state": "idle" if slug in enabled else "disabled",
                            "count": 0,
                            "error": None,
                        }
                        for slug in DOWNLOAD_SOURCES
                    }
                )
            delay = max(0, math.ceil(max(search.retry_at, self.next_search) - now))
            if any(previous.running for previous in self.searches.values()):
                delay = max(5, delay)
            if start and enabled and not delay and not self.stop_event.is_set():
                self.searches[gid] = search
                target = {"id": gid, "title": game.title, "aliases": game.aliases or []}
                for slug in enabled:
                    search.sources[slug]["state"] = "loading"
                    if slug in self.pending:
                        # The automatic index scan already owns this host.
                        self.after_sync[slug] = target
                    else:
                        self.pending.add(slug)
                        self.pool.submit(self._download, slug, target)
            return {
                "running": search.running,
                "retry_after": 0 if search.running else delay,
                "sources": [row.copy() for row in search.sources.values()],
            }

    def _download(self, slug, game):
        state, count, error = "disabled", 0, None
        try:
            with Session() as db:
                source = db.get(Source, slug)
                if self.stop_event.is_set() or not source.enabled:
                    return
                if hints := source.state.get("catalog_urls"):
                    game = dict(game, catalog_urls=hints)
            with closing(HTTP()) as http:
                items = list(feeds.find_downloads(http, slug, game))
            # No network waits while holding SQLite's writer. Never force a
            # search hit onto the requested game or undo a manual correction.
            found = set()
            if items:
                with writer, Session.begin() as db:
                    for item in items:
                        record = matching.ingest_listing(db, item)
                        if record.game_id == game["id"]:
                            found.add(record.external_id)
            count = len(found)
            state = "success" if count else "empty"
        except Exception as exc:  # noqa: BLE001 - isolate source failures and sanitize details
            state, error = "error", diagnostics(exc)
        finally:
            with self.lock:
                search = self.searches[game["id"]]
                search.sources[slug].update(state=state, count=count, error=error)
                if not search.running:
                    now = time.monotonic()
                    search.retry_at = now + DOWNLOAD_COOLDOWN
                    self.next_search = now + 5
                self.pending.discard(slug)
                self.revision += 1

    def run(self, slug):
        try:
            if self.stop_event.is_set():
                return
            with writer, Session.begin() as db:
                job = db.get(Source, slug)
                if not job.enabled:
                    return
                job.last_attempt = int(time.time())
                state = deepcopy(job.state)
            batch = []
            count = 0
            error = None
            http = HTTP()
            try:
                if slug in feeds.NEWS:
                    ingest = matching.ingest_news
                    stream = feeds.news(http, slug, state)
                elif slug in feeds.LISTINGS:
                    ingest = matching.ingest_listing
                    titles = []
                    if slug in DOWNLOAD_SOURCES:
                        with Session() as db:
                            titles = [
                                {"title": name, "aliases": aliases or []}
                                for name, aliases in db.execute(
                                    select(Game.title, Game.data["aliases"])
                                )
                            ]
                    stream = (
                        feeds.listings(http, slug, state, games=titles)
                        if titles
                        else feeds.listings(http, slug, state)
                    )
                else:
                    ingest = matching.ingest_game
                    if slug == "steam" and "igdb" in self.pending:
                        self.catalog_ready.wait(15)
                    with Session() as db:
                        # Keep large media, requirements and descriptions out of sync snapshots.
                        keys = [
                            "steam_id",
                            "igdb_id",
                            "rawg_id",
                            "upcoming",
                            "release_date",
                            "popularity",
                            "critic_rating",
                        ]
                        if slug == "rawg":
                            keys.extend(["aliases", "releases"])
                        games = [
                            {k: v for k, v in row.items() if v is not None}
                            for row in db.execute(
                                select(
                                    Game.id,
                                    Game.title,
                                    Game.watchlisted,
                                    *(Game.data[k].label(k) for k in keys),
                                ).order_by(Game.id)
                            ).mappings()
                        ]
                        if slug == "igdb":
                            unmatched = list(
                                db.scalars(
                                    select(Record.data["title"].as_string())
                                    .outerjoin(
                                        Correction,
                                        (Record.source == Correction.source)
                                        & (Record.external_id == Correction.external_id),
                                    )
                                    .where(
                                        Record.kind == "listing",
                                        Record.game_id.is_(None),
                                        Correction.source.is_(None),
                                    )
                                    .order_by(Record.id.desc())
                                )
                            )
                    stream = (
                        catalog.igdb(http, state, games, unmatched)
                        if slug == "igdb"
                        else getattr(catalog, slug)(http, state, games)
                    )
                last = time.monotonic()
                for item in stream:
                    if self.stop_event.is_set():
                        return
                    batch.append(item)
                    if len(batch) >= 60 or time.monotonic() - last > 2:
                        store(batch, ingest)
                        count += len(batch)
                        batch.clear()
                        last = time.monotonic()
                        self.revision += 1
                if batch:
                    store(batch, ingest)
                    count += len(batch)
                if ingest is matching.ingest_game and count and slug != "players":
                    with writer, Session.begin() as db:
                        matching.relink(db)
            except Exception as exc:  # noqa: BLE001 - isolate plugins and sanitize before persistence
                error = diagnostics(exc)
            finally:
                http.close()
            with writer, Session.begin() as db:
                job = db.get(Source, slug)
                job.error = error
                if not error:
                    job.last_success = int(time.time())
                    job.state = state
                    job.count = count
        finally:
            if slug == "igdb":
                self.catalog_ready.set()
            with self.lock:
                target = self.after_sync.pop(slug, None)
                if target and not self.stop_event.is_set():
                    self.pool.submit(self._download, slug, target)
                else:
                    self.pending.discard(slug)
                self.revision += 1

    def status(self, db):
        with self.lock:
            pending = list(self.pending)
        sources = []
        for s in db.scalars(select(Source)):
            if s.slug not in JOBS:
                continue
            name, group, _ = JOBS[s.slug]
            sources.append(
                {
                    "slug": s.slug,
                    "name": name,
                    "group": group,
                    "enabled": s.enabled,
                    "configured": configured(s.slug),
                    "interval": s.interval,
                    "last_success": s.last_success,
                    "error": s.error,
                    "count": s.count,
                    "running": s.slug in pending,
                }
            )
        pref = db.get(Preferences, 1)
        return {
            "sources": sources,
            "running": len(pending),
            "revision": self.revision,
            "last_success": max((s["last_success"] or 0 for s in sources), default=0),
            "pc_only": pref.pc_only,
            "prioritize_watchlist": pref.prioritize_watchlist,
        }
