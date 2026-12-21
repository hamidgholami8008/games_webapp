"""Local read models. No HTTP on the request path."""

import math
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, select, text

from .feeds import LISTINGS, NEWS, REVIEWS
from .matching import normalized, variant_key
from .models import Article, Game, Preferences, Record


def card(game):
    data = game.data
    return dict(
        id=game.id,
        title=game.title,
        watchlisted=game.watchlisted,
        **{
            key: data.get(key)
            for key in (
                "cover",
                "background",
                "release_date",
                "release_label",
                "platforms",
                "genres",
                "metacritic",
                "critic_rating",
                "igdb_rating",
                "players",
                "popularity",
                "upcoming",
            )
        },
    )


def value(key):
    return func.json_extract(Game.data, "$." + key)


def includes(key, name):
    elem = func.json_each(Game.data, "$." + key).table_valued("value")
    return select(1).select_from(elem).where(elem.c.value == name).correlate(Game).exists()


def library(
    db, q="", genre="", platform="", period="", sort="popular", watched=False, offset=0, limit=24
):
    query = select(Game)
    today = datetime.now(UTC).date()
    released = value("release_date")
    words = re.findall(r"[^\W_]+", q, re.UNICODE)
    if words:
        phrase = " ".join(f'"{w}"*' for w in words[:16])
        query = query.where(
            text(
                "games.id in (select rowid from game_search where game_search MATCH :phrase)"
            ).bindparams(phrase=phrase)
        )
        if sort == "popular":
            query = query.order_by(
                func.lower(Game.title).startswith(q.lower(), autoescape=True).desc(),
                text(
                    "(select rank from game_search where game_search MATCH :terms and rowid=games.id)"
                ).bindparams(terms=phrase),
            )
    if genre:
        query = query.where(includes("genres", genre))
    if platform:
        query = query.where(includes("platforms", platform))
    if watched:
        query = query.where(Game.watchlisted)
    upcoming = case(
        (released.is_not(None), released > today.isoformat()), else_=value("upcoming") == 1
    )
    if period == "upcoming":
        query = query.where(upcoming)
    if period == "released":
        query = query.where(released <= today.isoformat())
    if period == "recent":
        query = query.where(
            released.between((today - timedelta(days=90)).isoformat(), today.isoformat())
        )
    orders = {
        "title": func.lower(Game.title),
        "newest": released.desc(),
        "soonest": released.asc().nulls_last(),
        "score": value("metacritic").desc(),
        "players": value("players").desc(),
        "igdb": value("igdb_rating").desc(),
    }
    ordered = query.order_by(orders.get(sort, value("popularity").desc()), Game.id)
    return {
        "items": [card(g) for g in db.scalars(ordered.offset(offset).limit(limit))],
        "total": db.scalar(query.order_by(None).with_only_columns(func.count(Game.id))),
    }


def facets(db):
    def names(key):
        elem = func.json_each(Game.data, "$." + key).table_valued("value", joins_implicitly=True)
        return list(
            db.scalars(
                select(elem.c.value).select_from(Game, elem).distinct().order_by(elem.c.value)
            )
        )

    return {"genres": names("genres"), "platforms": names("platforms")}


def title_pattern(titles):
    names = {normalized(t) for t in titles if t and len(normalized(t)) >= 4}
    if not names:
        return None
    return re.compile(r"\b(?:" + "|".join(re.escape(t) for t in names) + r")\b")


def stories(db, limit, related=None, boost=None, featured=None, reviews=False):
    now = datetime.now(UTC)
    rows = select(Article).order_by(Article.published.desc()).limit(2000 if related else 400)
    if reviews:
        rows = rows.where(Article.source.in_(REVIEWS))
    elif related:
        rows = rows.where(Article.source.not_in(REVIEWS))
    groups = defaultdict(list)
    for row in db.scalars(rows):
        groups[row.cluster].append(row)
    result = []
    for group in groups.values():
        article = max(group, key=lambda a: (bool(a.data.get("image")), a.published))
        corpus = normalized(
            " ".join(a.title + " " + (a.data.get("summary") or "")[:300] for a in group)
        )
        if related and not related.search(corpus):
            continue
        age = max(
            0,
            (now - datetime.fromisoformat(group[0].published).astimezone(UTC)).total_seconds()
            / 3600,
        )
        data = article.data
        # Coverage by independent publishers is a proxy for event prominence.
        sources = len({a.source for a in group})
        rank = (
            42 * math.exp(-age / 32)
            + min(sources - 1, 4) * 18
            + min(data.get("popularity") or 0, 100) * 0.45
        )
        if boost and boost.search(corpus):
            rank += 22
        if featured and featured.search(corpus):
            rank += 13
        # Favor significant game announcements over commerce and peripheral news.
        if re.search(
            r"\b(announces?|reveals?|release date|launches|delayed|trailer|expansion|gameplay|review)\b",
            corpus,
        ):
            rank += 7
        if re.search(
            r"\b(deals?|best prices?|discounts?|coupon|sale)\b", normalized(article.title)
        ):
            rank -= 12
        rank *= math.exp(-age / (24 * 6))
        rank += 5 if data.get("image") else 0
        result.append(
            {
                "id": article.cluster,
                "title": article.title,
                "image": data.get("image"),
                "published": article.published,
                "summary": data.get("summary"),
                "rank": rank,
                "links": [
                    {"name": NEWS.get(a.source, a.source), "url": a.url}
                    for a in [article] + [a for a in group if a != article]
                ],
            }
        )
    return sorted(result, key=lambda r: r["rank"], reverse=True)[:limit]


def dashboard(db):
    today = datetime.now(UTC).date()
    prefs = db.get(Preferences, 1)
    recent = []
    future = []
    watched = []
    since = (today - timedelta(days=90)).isoformat()
    query = select(Game).where(
        (value("release_date") >= since) | (value("upcoming") == 1) | Game.watchlisted
    )
    for g in db.scalars(query):
        if g.watchlisted:
            watched.append(g.title)
        data = g.data
        if not (data.get("cover") or data.get("background")):
            continue
        pc = "PC" in (data.get("platforms") or []) or data.get("steam_id")
        if prefs.pc_only and not pc:
            continue
        popularity = (data.get("popularity") or 0) + (8 if pc else 0)
        date = data.get("release_date")
        if (date and date > today.isoformat()) or (not date and data.get("upcoming")):
            future.append((popularity, g))
        elif date and date >= since:
            age = (today - datetime.fromisoformat(date).date()).days
            score = (
                popularity
                + 20 * math.exp(-age / 30)
                + 10 * bool(data.get("metacritic"))
                + 5 * bool(data.get("critic_rating"))
            )
            recent.append((score, g))
    recent.sort(key=lambda pair: -pair[0])
    future.sort(key=lambda pair: -pair[0])
    features = [
        {**card(g), "description": g.data.get("description")}
        for _, g in recent
        if g.data.get("background") and g.data.get("description")
    ][:5]
    return {
        "recent": [card(g) for _, g in recent[:24]],
        "spotlight": features,
        "upcoming": [card(g) for _, g in future[:24]],
        "news": stories(
            db,
            16,
            boost=title_pattern(watched) if prefs.prioritize_watchlist else None,
            featured=title_pattern(g.title for _, g in recent[:40] + future[:40]),
        ),
    }


def detail(db, game):
    listings = defaultdict(dict)
    for r in db.scalars(select(Record).filter_by(kind="listing", game_id=game.id)):
        for v in r.data["variants"]:
            key = variant_key(v)
            if not any(key):
                key = (r.external_id,)
            entries = listings[LISTINGS.get(r.source, r.source)]
            if key not in entries or (v.get("published") or "") > (
                entries[key].get("published") or ""
            ):
                entries[key] = v
    related = title_pattern([game.title, *game.data.get("aliases", [])])
    return {
        **game.data,
        **card(game),
        "listings": {name: list(entries.values()) for name, entries in listings.items()},
        "news": stories(db, 8, related) if related else [],
        "reviews": stories(db, 8, related, reviews=True) if related else [],
    }
