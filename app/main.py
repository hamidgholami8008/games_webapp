from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DBSession

from . import matching, queries, sync
from .db import ROOT, Session, migrate, writer
from .models import Correction, Game, Preferences, Record, Source


@asynccontextmanager
async def lifespan(app):
    migrate()
    sync.initialize()
    jobs = sync.Scheduler()
    app.state.jobs = jobs
    jobs.start()
    try:
        yield
    finally:
        jobs.stop()


app = FastAPI(title="GameDeck", lifespan=lifespan)


@app.middleware("http")
async def local_writes(request: Request, call_next):
    # No public write API. Cross-origin forms cannot send JSON or this custom header.
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if (
            origin and origin != f"{request.url.scheme}://{request.headers.get('host')}"
        ) or request.headers.get("x-gamedeck") != "1":
            return JSONResponse({"detail": "Same-origin requests only"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; frame-src https://www.youtube-nocookie.com; frame-ancestors 'none'; base-uri 'none'"
    )
    return response


def session():
    with Session() as db:
        yield db


DB = Annotated[DBSession, Depends(session)]


@app.get("/api/home")
def home(db: DB):
    return queries.dashboard(db)


@app.get("/api/facets")
def facets(db: DB):
    return queries.facets(db)


@app.get("/api/games")
def games(
    db: DB,
    q: str = Query("", max_length=200),
    genre: str = "",
    platform: str = "",
    period: str = "",
    sort: str = "popular",
    watched: bool = False,
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=96),
):
    return queries.library(db, q, genre, platform, period, sort, watched, offset, limit)


def find(db, model, key):
    obj = db.get(model, key)
    if not obj:
        raise HTTPException(404, "Record not found")
    return obj


@app.get("/api/games/{gid}")
def game(gid: int, db: DB):
    return queries.detail(db, find(db, Game, gid))


class Bookmark(BaseModel):
    watchlisted: bool


@app.put("/api/games/{gid}/watchlist")
def bookmark(gid: int, body: Bookmark):
    with writer, Session.begin() as db:
        item = find(db, Game, gid)
        item.watchlisted = body.watchlisted
        return queries.card(item)


@app.get("/api/status")
def status(db: DB):
    return app.state.jobs.status(db)


@app.post("/api/refresh")
def refresh(source: str | None = None):
    if source and source not in sync.JOBS:
        raise HTTPException(404, "Source not found")
    return {"queued": app.state.jobs.schedule(True, source)}


class Config(BaseModel):
    interval: int = Field(ge=5, le=10080)
    enabled: bool


@app.put("/api/sources/{source}")
def source_config(source: str, body: Config):
    with writer, Session.begin() as db:
        row = find(db, Source, source)
        row.interval = body.interval
        row.enabled = body.enabled
    return body


class Options(BaseModel):
    prioritize_watchlist: bool
    pc_only: bool


@app.put("/api/preferences")
def preferences(body: Options):
    with writer, Session.begin() as db:
        prefs = find(db, Preferences, 1)
        prefs.prioritize_watchlist = body.prioritize_watchlist
        prefs.pc_only = body.pc_only
    return body


@app.get("/api/records")
def records(db: DB, q: str = "", source: str = "", view: str = "", offset: int = Query(0, ge=0)):
    query = (
        select(Record, Game.title, Correction)
        .outerjoin(Game, Record.game_id == Game.id)
        .outerjoin(
            Correction,
            (Record.source == Correction.source) & (Record.external_id == Correction.external_id),
        )
    )
    if q:
        query = query.where(
            func.json_extract(Record.data, "$.title").icontains(q, autoescape=True)
            | Record.external_id.icontains(q, autoescape=True)
        )
    if source:
        query = query.where(Record.source == source)
    if view == "unmatched":
        query = query.where(Record.game_id.is_(None), Correction.source.is_(None))
    if view == "manual":
        query = query.where(Correction.source.is_not(None))
    rows = db.execute(
        query.order_by(Record.game_id.is_(None).desc(), Record.id.desc()).offset(offset).limit(21)
    ).all()
    return {
        "more": len(rows) > 20,
        "items": [
            {
                "id": r.id,
                "title": r.data["title"],
                "source": r.source,
                "external_id": r.external_id,
                "kind": r.kind,
                "game_id": r.game_id,
                "canonical": name,
                "manual": pin is not None,
                "url": r.data.get("url"),
            }
            for r, name, pin in rows[:20]
        ],
    }


class Change(BaseModel):
    action: Literal["assign", "block", "reset", "split"]
    game_id: int | None = Field(default=None, ge=1)


@app.put("/api/records/{rid}")
def correct(rid: int, body: Change):
    with writer, Session.begin() as db:
        record = find(db, Record, rid)
        key = record.source, record.external_id
        try:
            if body.action == "reset":
                matching.reset(db, *key)
            elif body.action == "assign":
                if not body.game_id:
                    raise HTTPException(422, "Choose a target game")
                find(db, Game, body.game_id)
                matching.correct(db, *key, body.game_id)
            else:
                matching.correct(db, *key, 0 if body.action == "split" else None)
            matching.relink(db)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"saved": True}


dist = ROOT / "frontend/dist"
app.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def frontend(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    if path == "icon.svg":
        return FileResponse(dist / "icon.svg")
    if not (dist / "index.html").exists():
        raise HTTPException(503, "Build the frontend or open the Vite development server")
    return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})
