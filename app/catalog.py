"""Incremental, read-only catalog adapters. Network calls run on the job worker."""

import json
import math
import os
import re
import threading
import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

from .matching import normalized

_IGDB = "https://api.igdb.com/v4"
_STEAM = "https://api.steampowered.com"
_STORE = "https://store.steampowered.com"
_STEAM_IMAGES = "https://shared.fastly.steamstatic.com/store_item_assets/"
_VENDORS = {
    "store.steampowered.com": "Steam",
    "store.epicgames.com": "Epic Games",
    "www.gog.com": "GOG",
    "www.nintendo.com": "Nintendo",
    "www.xbox.com": "Xbox",
    "store.playstation.com": "PlayStation",
    "store.ubisoft.com": "Ubisoft",
    "www.humblebundle.com": "Humble Store",
    "www.microsoft.com": "Microsoft",
}
_IGDB_FIELDS = (
    "name,game_type,version_parent,parent_game,version_title,alternative_names.name,"
    "cover.image_id,artworks.image_id,screenshots.image_id,summary,genres.name,"
    "involved_companies.company.name,involved_companies.developer,involved_companies.publisher,"
    "platforms.name,first_release_date,release_dates.platform.name,release_dates.date,"
    "release_dates.human,release_dates.date_format,release_dates.release_region,"
    "release_dates.status,rating,total_rating_count,aggregated_rating,hypes,"
    "videos.name,videos.video_id,websites.url,external_games.external_game_source,external_games.uid"
)
_GAME_TYPES = {0: "game", 4: "standalone_expansion", 8: "remake", 9: "remaster", 11: "port"}

_token_lock = threading.Lock()
_token = None


def _access_token(http, client_id, expired=None):
    """Reuse Twitch credentials in memory only. Retry once after a 401."""
    global _token
    with _token_lock:
        if (
            _token
            and _token[0] == client_id
            and _token[1] > time.monotonic()
            and _token[2] != expired
        ):
            return _token[2]
        response = http.post(
            "https://id.twitch.tv/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": os.environ["IGDB_CLIENT_SECRET"],
            },
            follow_redirects=False,
        ).json()
        _token = (
            client_id,
            time.monotonic() + int(response["expires_in"]) - 60,
            response["access_token"],
        )
        return _token[2]


def _query(http, body, endpoint="games"):
    client_id = os.environ["IGDB_CLIENT_ID"]
    token = _access_token(http, client_id)
    for attempt in range(2):
        try:
            rows = http.post(
                f"{_IGDB}/{endpoint}",
                headers={"Client-ID": client_id, "Authorization": f"Bearer {token}"},
                content=body,
                follow_redirects=False,
            ).json()
        except httpx.HTTPStatusError as exc:
            if attempt or exc.response.status_code != 401:
                raise
            token = _access_token(http, client_id, expired=token)
        else:
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError("Invalid catalog response")
            return rows


def _date(timestamp):
    return datetime.fromtimestamp(timestamp, UTC).date().isoformat()


def _platform(item):
    return "PC" if item.get("id") == 6 else item.get("name")


def _releases(item, now):
    """Choose the first launch per platform, preferring full over early access.

    IGDB represents an imprecise release window with its last possible second.
    Keep the human label instead of displaying a fictitious release day.
    """
    dates = {}
    for row in item.get("release_dates", []):
        platform = _platform(row.get("platform", {}))
        if not platform or row.get("status") not in (6, None, 3):
            continue
        priority = (
            {6: 0, None: 1, 3: 2}[row.get("status")],
            row.get("date", float("inf")),
            row.get("release_region") != 8,
        )
        if platform not in dates or priority < dates[platform][0]:
            dates[platform] = (priority, row)

    def label(row):
        if row.get("date") and not row.get("date_format"):
            return _date(row["date"])
        return row.get("human") or "TBA"

    releases = [{"platform": p, "date": label(r)} for p, (_, r) in dates.items()]
    if dates:
        best = dates.get("PC") or min(dates.values(), key=lambda d: d[1].get("date", float("inf")))
        row = best[1]
    else:
        row = {"date": item.get("first_release_date")}
    exact = row.get("date") and not row.get("date_format")
    return {
        "releases": releases,
        "release_date" if exact else "release_label": label(row),
        "upcoming": not row.get("date") or _date(row["date"]) > _date(now),
    }


def _stores(item):
    stores = {}
    steam_id = next(
        (
            e["uid"]
            for e in item.get("external_games", [])
            if e.get("external_game_source") == 1 and e.get("uid", "").isdecimal()
        ),
        None,
    )
    for site in item.get("websites", []):
        url = site.get("url") or ""
        parts = urlsplit(url)
        vendor = _VENDORS.get(parts.hostname)
        if vendor and parts.scheme in ("https", "http"):
            stores.setdefault(vendor, url)
            if vendor == "Steam" and not steam_id:
                match = re.match(r"/app/(\d+)(?:/|$)", parts.path)
                if match:
                    steam_id = match[1]
    if steam_id:
        stores["Steam"] = f"{_STORE}/app/{steam_id}/"
    return {
        "steam_id": steam_id,
        "stores": [{"name": name, "url": url} for name, url in stores.items()],
    }


def _main_id(item):
    # Remakes can have a parent_game too. Follow that field for ports only.
    if item.get("version_parent"):
        return item["version_parent"]
    if item.get("game_type") == 11 and item.get("parent_game"):
        return item["parent_game"]
    return item["id"]


def _igdb_game(item, now):
    def images(key, size):
        return [
            f"https://images.igdb.com/igdb/image/upload/t_{size}/{row['image_id']}.jpg"
            for row in item.get(key, [])
            if row.get("image_id")
        ]

    def companies(role):
        return [
            c["company"]["name"]
            for c in item.get("involved_companies", [])
            if c.get(role) and c.get("company", {}).get("name")
        ]

    screenshots = images("screenshots", "screenshot_big")[:8]
    cover = item.get("cover", {}).get("image_id")
    game_type = item.get("game_type", 0)
    interest = item.get("hypes", 0) + item.get("total_rating_count", 0) * 2
    platforms = [_platform(p) for p in item.get("platforms", []) if p.get("name")]
    popularity = min(100, 14 * math.log1p(interest) + (9 if "PC" in platforms else 0))
    return {
        "source": "igdb",
        "external_id": str(item["id"]),
        "igdb_id": str(_main_id(item)),
        "kind": "edition" if item.get("version_parent") else _GAME_TYPES.get(game_type, "game"),
        "title": item["name"],
        "aliases": [n["name"] for n in item.get("alternative_names", []) if n.get("name")],
        "cover": f"https://images.igdb.com/igdb/image/upload/t_cover_big/{cover}.jpg"
        if cover
        else None,
        "background": next(iter(images("artworks", "1080p") or screenshots), None),
        "screenshots": screenshots,
        "description": item.get("summary"),
        "genres": [g["name"] for g in item.get("genres", []) if g.get("name")],
        "developers": companies("developer"),
        "publishers": companies("publisher"),
        "platforms": platforms,
        "igdb_rating": item.get("rating") or None,
        "critic_rating": item.get("aggregated_rating") or None,
        "popularity": round(popularity, 1),
        "videos": [
            {"id": video["video_id"], "title": video.get("name") or "Video"}
            for video in item.get("videos", [])
            if re.fullmatch(r"[a-zA-Z0-9_-]{11}", video.get("video_id", ""))
        ],
        **_releases(item, now),
        **_stores(item),
    }


def _rotate(rows, state, key, size):
    """Refresh some watched games first, while keeping capacity for the back catalog."""
    priority = [g for g in rows if g.get("watchlisted")][: size // 2]
    rows = [g for g in rows if g not in priority]
    if not rows:
        return priority
    offset = state.get(key, 0) % len(rows)
    count = min(len(rows), size - len(priority))
    state[key] = (offset + count) % len(rows)
    return priority + (rows[offset:] + rows[:offset])[:count]


def _listing_ids(http, state, unmatched, now):
    """Look up at most six unseen names. Don't hammer IGDB for repeat misses."""
    titles = dict.fromkeys(normalized(t) for t in unmatched if t)
    if not titles:
        return set()
    checked = {
        title: checked_at
        for title, checked_at in state.get("checked", {}).items()
        if title in titles and checked_at > now - 7 * 86400
    }
    ids = set()
    pending = [t for t in titles if 1 < len(t) <= 150 and t not in checked]
    for title in pending[:6]:
        # normalized() permits only letters, numbers and spaces in the search term.
        query = (
            f'search "{title}"; fields name,alternative_names.name,game_type,'
            "parent_game,version_parent; where platforms = (6) & "
            "game_type = (0,4,8,9,11); limit 15;"
        )
        for hit in _query(http, query):
            aliases = [a.get("name", "") for a in hit.get("alternative_names", [])]
            if any(normalized(t) == title for t in [hit["name"], *aliases]):
                # Import all exact games. Ambiguous names stay unlinked for review.
                ids.add(_main_id(hit))
        checked[title] = now
    state["checked"] = checked
    return ids


def _pc_launches(http, tomorrow):
    """Find delayed PC and 1.0 launches outside the original release window."""
    since = tomorrow - 90 * 86400
    until = tomorrow + 365 * 86400
    query = (
        "fields game.game_type,game.parent_game,game.version_parent; "
        f"where date >= {since} & date < {until} & platform = 6 & (status = null | status = 6) "
        "& game.game_type = (0,4,8,9,11) & game.version_parent = null "
        "& (game.total_rating_count > 10 | game.hypes > 10) "
        f"& game.first_release_date < {since}; sort date asc; limit 30;"
    )
    return {_main_id(r["game"]) for r in _query(http, query, "release_dates") if r.get("game")}


def igdb(http, state, games, unmatched=None):
    """Recheck moving release windows and a rotating set of previously imported IDs."""
    if not (os.getenv("IGDB_CLIENT_ID") and os.getenv("IGDB_CLIENT_SECRET")):
        return
    now = int(time.time())
    tomorrow = (now // 86400 + 1) * 86400

    def recent(days):
        return f"first_release_date >= {tomorrow - days * 86400} & first_release_date < {tomorrow}"

    base = (
        "game_type = (0,4,8,9) & version_parent = null & cover != null & "
        "platforms = (6,48,49,130,167,169,508) & (game_status = null | game_status = (0,2,3,4))"
    )
    seen = set()
    for window, metric in (
        (recent(90), "total_rating_count"),
        (f"first_release_date >= {tomorrow}", "hypes"),
        (recent(45), "hypes"),
    ):
        query = (
            f"fields {_IGDB_FIELDS}; where {base} & {window} & {metric} != null; "
            f"sort {metric} desc; limit 35;"
        )
        for item in _query(http, query):
            if item["id"] not in seen:
                seen.add(item["id"])
                yield _igdb_game(item, now)

    # Resolve Steam-only discoveries by exact app identifier before trying title matching.
    unlinked = [g for g in games if g.get("steam_id") and not g.get("igdb_id")]
    steam_ids = [
        str(g["steam_id"])
        for g in _rotate(unlinked, state, "steam", 50)
        if str(g["steam_id"]).isdecimal()
    ]
    extra = _pc_launches(http, tomorrow)
    extra.update(_listing_ids(http, state, unmatched or [], now))
    if steam_ids:
        terms = ",".join(f'"{uid}"' for uid in steam_ids)
        refs = _query(
            http,
            "fields game.version_parent,game.parent_game,game.game_type; "
            f"where external_game_source = 1 & uid = ({terms}); limit 100;",
            "external_games",
        )
        extra.update(_main_id(r["game"]) for r in refs if r.get("game"))
    known = [
        g for g in games if str(g.get("igdb_id")).isdecimal() and int(g["igdb_id"]) not in seen
    ]
    extra.update(int(g["igdb_id"]) for g in _rotate(known, state, "known", 25))
    if extra - seen:
        ids = ",".join(map(str, sorted(extra - seen)))
        query = (
            f"fields {_IGDB_FIELDS}; where id = ({ids}) & game_type = (0,4,8,9,11) "
            "& version_parent = null; limit 250;"
        )
        for item in _query(http, query):
            seen.add(item["id"])
            yield _igdb_game(item, now)

    if seen:
        ids = ",".join(map(str, sorted(seen)))
        relation = f"version_parent = ({ids}) | (game_type = 11 & parent_game = ({ids}))"
        fields = (
            "id,name,version_parent,parent_game,game_type,version_title,platforms.name,"
            "external_games.external_game_source,external_games.uid,release_dates.platform.name,"
            "release_dates.date,release_dates.human,release_dates.date_format,release_dates.status"
        )
        for item in _query(http, f"fields {fields}; where {relation}; limit 500;"):
            edition = item.get("version_parent")
            if item["id"] in seen or (not edition and not item.get("parent_game")):
                continue
            row = {
                "source": "igdb",
                "external_id": str(item["id"]),
                "title": item["name"],
                "kind": "edition" if edition else "port",
                "igdb_id": str(edition or item["parent_game"]),
                **_stores(item),
            }
            if edition:
                row["editions"] = [item.get("version_title") or item["name"]]
            else:
                row["platforms"] = [
                    _platform(p) for p in item.get("platforms", []) if p.get("name")
                ]
                row.update(_releases(item, now))
            yield row


def _steam_discovery(http, category, count):
    """Steam's own store search returns results as a small HTML fragment."""
    params = {
        "filter": category,
        "category1": 998,
        "os": "win",
        "cc": "us",
        "l": "english",
        "infinite": 1,
        "count": count,
    }
    if category == "popularnew":
        params["sort_by"] = "Released_DESC"
    response = http.get(f"{_STORE}/search/results/", params=params).json()
    html = BeautifulSoup(response["results_html"], "html.parser")
    result = {}
    for link in html.select("a.search_result_row[data-ds-appid]"):
        uid = link["data-ds-appid"]
        if not uid.isdecimal():
            continue
        stamp = link.select_one(".search_released")
        result[uid] = stamp.get_text(strip=True) if stamp else ""
    if not result:
        raise ValueError("Steam returned no store listings")
    return result


def _steam_base(uid, title):
    return {
        "source": "steam",
        "external_id": uid,
        "steam_id": uid,
        "title": title,
        "stores": [{"name": "Steam", "url": f"{_STORE}/app/{uid}/"}],
    }


def _steam_release(release, label):
    """Keep the public release window even when Steam also sends an internal date."""
    timestamp = release.get("steam_release_date")
    upcoming = bool(release.get("is_coming_soon"))
    display = release.get("coming_soon_display")
    exact = timestamp and (not upcoming or display == "date_full")
    if exact:
        label = _date(timestamp)
    elif not label:
        label = release.get("custom_release_date_message")
        if timestamp:
            dt = datetime.fromtimestamp(timestamp, UTC)
            label = {
                "date_year": str(dt.year),
                "date_quarter": f"Q{(dt.month - 1) // 3 + 1} {dt.year}",
                "date_month": dt.strftime("%b %Y"),
            }.get(display, label)
    return {
        "release_date" if exact else "release_label": label,
        "upcoming": upcoming,
        "releases": [{"platform": "PC", "date": label}] if label else [],
    }


def _steam_batch(http, listings, category):
    # One request for names, high resolution assets and dates for a complete chart.
    request = {
        "ids": [{"appid": int(uid)} for uid in listings],
        "context": {"language": "english", "country_code": "US"},
        "data_request": {
            "include_assets": True,
            "include_basic_info": True,
            "include_release": True,
            "include_screenshots": True,
            "include_reviews": True,
            "include_platforms": True,
        },
    }
    payload = http.get(
        f"{_STEAM}/IStoreBrowseService/GetItems/v1/",
        params={"input_json": json.dumps(request, separators=(",", ":"))},
    ).json()
    for item in payload["response"]["store_items"]:
        uid = str(item.get("appid"))
        if uid not in listings or item.get("type") != 0 or not item.get("name"):
            continue
        rank = list(listings).index(uid)
        assets = item.get("assets", {})
        info = item.get("basic_info", {})
        popularity = max(
            0,
            {"popularwishlist": 99, "popularcomingsoon": 72, "chart": 96}.get(category, 0)
            - 1.6 * rank,
        )
        reviews = item.get("reviews", {}).get("summary_filtered", {})
        if category in ("popularnew", "known"):
            volume = math.log1p(reviews.get("review_count", 0))
            popularity = min(99, 7 * volume + 0.18 * reviews.get("percent_positive", 0))
        screenshots = [
            _STEAM_IMAGES + shot["filename"]
            for shot in item.get("screenshots", {}).get("all_ages_screenshots", [])[:6]
            if shot.get("filename")
        ]

        def image(key, assets=assets):
            filename = assets.get(key)
            if filename and assets.get("asset_url_format"):
                return _STEAM_IMAGES + assets["asset_url_format"].replace("${FILENAME}", filename)
            return None

        yield {
            **_steam_base(uid, item["name"]),
            "popularity": round(popularity, 1),
            "steam_reviews": reviews.get("review_count"),
            "steam_positive": reviews.get("percent_positive"),
            "platforms": ["PC"],
            "description": info.get("short_description"),
            "developers": [org["name"] for org in info.get("developers", []) if org.get("name")],
            "publishers": [org["name"] for org in info.get("publishers", []) if org.get("name")],
            "cover": image("library_capsule") or image("header"),
            "background": image("library_hero") or next(iter(screenshots), None),
            "screenshots": screenshots,
            **_steam_release(item.get("release", {}), listings[uid]),
        }


def _steam_details(http, game):
    uid = str(game["steam_id"])
    item = (
        http.get(f"{_STORE}/api/appdetails/", params={"appids": uid, "l": "english", "cc": "us"})
        .json()
        .get(uid)
        or {}
    )
    data = item.get("data") or {}
    if not item.get("success") or data.get("type") != "game" or not data.get("name"):
        return None
    requirements = data.get("pc_requirements")
    specs = {}
    if isinstance(requirements, dict):
        for tier in ("minimum", "recommended"):
            if requirements.get(tier):
                doc = BeautifulSoup(requirements[tier], "html.parser")
                for tag in doc.select("br, li"):
                    tag.insert_before("\n")
                text = re.sub(r"\s*\n\s*", "\n", doc.get_text(" ").strip())
                text = re.sub(r"^(?:Minimum|Recommended):\s*", "", text, flags=re.IGNORECASE)
                specs[tier] = re.sub(r"[ \t]+", " ", text)
    row = {
        **_steam_base(uid, data["name"]),
        "requirements": specs,
        "genres": [g["description"] for g in data.get("genres", []) if g.get("description")],
        "developers": data.get("developers"),
        "publishers": data.get("publishers"),
        "description": data.get("short_description"),
    }
    # This field is explicitly published by Steam as Metacritic. IGDB's
    # aggregated_rating remains a separate metric throughout the pipeline.
    score = data.get("metacritic") or {}
    if score.get("score") and 0 < int(score["score"]) <= 100:
        row["metacritic"] = int(score["score"])
        row["metacritic_url"] = score.get("url")
    return row


def steam(http, state, games):
    """Discover first, then enrich a bounded rotating subset via appdetails."""
    current = {}
    for category, count in (
        ("popularnew", 30),
        ("popularwishlist", 30),
        ("popularcomingsoon", 18),
        ("chart", 20),
    ):
        if category == "chart":
            chart = http.get(f"{_STEAM}/ISteamChartsService/GetMostPlayedGames/v1/").json()
            listings = {str(r["appid"]): "" for r in chart["response"]["ranks"][:count]}
        else:
            listings = _steam_discovery(http, category, count)
        for row in _steam_batch(http, listings, category):
            uid = row["steam_id"]
            if uid in current and current[uid]["popularity"] >= row["popularity"]:
                continue
            current[uid] = row
            yield row

    tracked = {str(g["steam_id"]): g for g in games if str(g.get("steam_id")).isdecimal()}
    # Titles leaving the wishlist chart still need an eventual launch-date update.
    absent = [g for uid, g in tracked.items() if uid not in current]
    refresh = {str(g["steam_id"]): "" for g in _rotate(absent, state, "known", 24)}
    if refresh:
        yield from _steam_batch(http, refresh, "known")
    recent = _date(time.time() - 90 * 86400)
    ordered = sorted(
        (current | tracked).values(),
        key=lambda g: (
            bool(g.get("upcoming")),
            (g.get("release_date") or "") < recent,
            not g.get("critic_rating"),
            -float(g.get("popularity", 0)),
            str(g["steam_id"]),
        ),
    )
    for game in _rotate(ordered, state, "details", 10):
        row = _steam_details(http, game)
        if row:
            yield row


def players(http, state, games):
    """Use actual concurrent counts, never the peaks from the Steam chart."""
    candidates = sorted(
        [g for g in games if g.get("steam_id") and not g.get("upcoming")],
        key=lambda g: (-float(g.get("popularity", 0)), str(g["steam_id"])),
    )
    for game in _rotate(candidates, state, "players", 18):
        uid = str(game["steam_id"])
        try:
            response = http.get(
                f"{_STEAM}/ISteamUserStats/GetNumberOfCurrentPlayers/v1/", params={"appid": uid}
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # Some listed apps have no stats endpoint. Don't pin the rotation
            # to this batch or erase the last known count for that app.
            if exc.response.status_code == 404:
                continue
            raise
        payload = response.json()["response"]
        count = payload.get("player_count")
        if payload.get("result") == 1 and isinstance(count, int) and count >= 0:
            yield {**_steam_base(uid, game["title"]), "players": count}


def _rawg_id(http, game, key):
    if game.get("rawg_id"):
        return game["rawg_id"]
    response = http.get(
        "https://api.rawg.io/api/games",
        params={"key": key, "search": game["title"], "search_exact": "true", "page_size": 10},
        follow_redirects=False,
    ).json()
    titles = {normalized(n) for n in [game["title"], *game.get("aliases", [])]}
    years = {
        stamp[:4]
        for stamp in [game.get("release_date"), *(r["date"] for r in game.get("releases", []))]
        if stamp and stamp[:4].isdecimal()
    }
    matches = {
        str(hit["id"])
        for hit in response["results"]
        if normalized(hit.get("name", "")) in titles
        and (not years or (hit.get("released") or "")[:4] in years)
    }
    return next(iter(matches)) if len(matches) == 1 else None


def rawg(http, state, games):
    key = os.getenv("RAWG_API_KEY")
    if not key:
        return
    candidates = sorted(
        [g for g in games if not g.get("upcoming")],
        key=lambda g: (-float(g.get("popularity", 0)), g["title"]),
    )
    for game in _rotate(candidates, state, "reviews", 10):
        uid = _rawg_id(http, game, key)
        if not uid or not str(uid).isdecimal():
            continue
        data = http.get(
            f"https://api.rawg.io/api/games/{uid}",
            params={"key": key},
            follow_redirects=False,
        ).json()
        row = {
            "source": "rawg",
            "external_id": str(uid),
            "rawg_id": str(uid),
            "title": data["name"],
            "igdb_id": game.get("igdb_id"),
            "steam_id": game.get("steam_id"),
            "description": data.get("description_raw"),
            "background": data.get("background_image"),
            "genres": [g["name"] for g in data.get("genres", []) if g.get("name")],
            "developers": [d["name"] for d in data.get("developers", []) if d.get("name")],
            "publishers": [p["name"] for p in data.get("publishers", []) if p.get("name")],
            "rawg_url": f"https://rawg.io/games/{data['slug']}"
            if data.get("slug")
            else "https://rawg.io/",
        }
        if data.get("metacritic") and 0 < int(data["metacritic"]) <= 100:
            row["metacritic"] = int(data["metacritic"])
            row["metacritic_url"] = data.get("metacritic_url")
        yield row
