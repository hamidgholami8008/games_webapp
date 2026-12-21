from datetime import UTC, datetime

import httpx
import pytest

from app import catalog


def response(payload):
    return httpx.Response(200, json=payload)


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(catalog, "_token", None)
    monkeypatch.setenv("IGDB_CLIENT_ID", "client")
    monkeypatch.setenv("IGDB_CLIENT_SECRET", "testsecret")


def test_igdb_reauth_and_parent_mapping(token):
    auth_count = 0

    def handle(request):
        nonlocal auth_count
        assert "testsecret" not in str(request.url)
        if request.url.host == "id.twitch.tv":
            auth_count += 1
            return response({"access_token": str(auth_count), "expires_in": 500})
        if request.headers["authorization"] == "Bearer 1":
            return httpx.Response(401, request=request).raise_for_status()
        if b"version_parent = (" in request.content:
            return response(
                [
                    {"id": 9, "game_type": 11, "name": "New Port", "parent_game": 2},
                    {
                        "id": 10,
                        "name": "New Deluxe",
                        "version_title": "Deluxe",
                        "version_parent": 2,
                    },
                ]
            )
        return response(
            [
                {
                    "id": 2,
                    "name": "New",
                    "game_type": 8,
                    "parent_game": 1,
                    "rating": 78,
                    "aggregated_rating": 91,
                    "alternative_names": [{"name": "Alternate"}],
                    "external_games": [{"external_game_source": 1, "uid": "456"}],
                    "videos": [{"video_id": "a_Bc-123456"}, {"video_id": "invalid"}],
                }
            ]
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        rows = list(catalog.igdb(http, {}, []))
    assert auth_count == 2
    assert [(r["kind"], r["igdb_id"]) for r in rows] == [
        ("remake", "2"),
        ("port", "2"),
        ("edition", "2"),
    ]
    assert rows[-1]["editions"] == ["Deluxe"]
    game = rows[0]
    assert game["igdb_rating"] == 78
    assert game["critic_rating"] == 91
    assert "metacritic" not in game
    assert game["aliases"] == ["Alternate"]
    assert game["steam_id"] == "456"
    assert game["videos"] == [{"id": "a_Bc-123456", "title": "Video"}]


def test_igdb_pc_release_is_not_early_access_or_invented_end_of_year():
    pc = {"id": 6, "name": "PC (Microsoft Windows)"}
    date = int(datetime(2028, 12, 31, tzinfo=UTC).timestamp())
    data = {
        "release_dates": [
            {"platform": {"id": 167, "name": "PS5"}, "date": date - 10000000},
            {"platform": pc, "date": date - 3000000, "status": 3},
            {"platform": pc, "date": date, "date_format": 2, "human": "2028", "status": 6},
        ]
    }
    result = catalog._releases(data, date - 2000000)
    assert result["release_label"] == "2028" and result["upcoming"]
    assert "release_date" not in result
    assert result["releases"][-1] == {"platform": "PC", "date": "2028"}


def test_pc_rerelease_does_not_replace_original_launch():
    pc = {"id": 6}
    item = {
        "release_dates": [
            {"platform": pc, "date": 855014400, "release_region": 1},
            {"platform": pc, "date": 1793836800, "release_region": 8},
        ],
    }
    assert catalog._releases(item, 1800000000)["release_date"] == "1997-02-04"


def test_listing_lookup_is_bounded_and_only_accepts_exact_matches(monkeypatch):
    queries = []

    def query(http, body):
        queries.append(body)
        return [
            {"id": 10, "game_type": 11, "parent_game": 9, "name": "First!"},
            {"id": 8, "name": "First II"},
        ]

    monkeypatch.setattr(catalog, "_query", query)
    state = {}
    unmatched = [
        "first",
        "First!",
        'Test"; limit 9;',
        "Game 1",
        "Game 2",
        "Game 3",
        "Game 4",
        "Game 5",
    ]
    assert catalog._listing_ids(None, state, unmatched, 1) == {9}
    assert len(queries) == 6 and "limit 9;" not in "".join(queries)
    assert not catalog._listing_ids(None, state, unmatched, 2)
    assert len(queries) == 7
    assert catalog._listing_ids(None, state, unmatched, 8 * 86400) == {9}


def test_steam_uses_wishlist_rank_and_public_date_precision():
    def handle(request):
        return response(
            {
                "response": {
                    "store_items": [
                        {
                            "type": 0,
                            "appid": uid,
                            "name": str(uid),
                            "release": {
                                "steam_release_date": 1806476400,
                                "is_coming_soon": True,
                                "coming_soon_display": "date_quarter",
                            },
                            "assets": {
                                "asset_url_format": "steam/apps/7/${FILENAME}",
                                "library_capsule": "abc.jpg",
                            },
                        }
                        for uid in (7, 8)
                    ]
                }
            }
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        first, second = catalog._steam_batch(http, {"7": "Q1 2027", "8": ""}, "popularwishlist")
    assert first["popularity"] > second["popularity"]
    assert first["release_label"] == second["release_label"] == "Q1 2027"
    assert "release_date" not in first
    assert first["cover"].endswith("/7/abc.jpg")


def test_steam_explicit_review_and_html_requirements():
    def handle(request):
        return response(
            {
                "7": {
                    "success": True,
                    "data": {
                        "name": "Game",
                        "type": "game",
                        "metacritic": {"score": 87},
                        "pc_requirements": {
                            "minimum": "<strong>Minimum:</strong><li>RAM: 4 GB</li><li>OS: PC</li>"
                        },
                    },
                }
            }
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        game = catalog._steam_details(http, {"steam_id": "7"})
    assert game["requirements"] == {"minimum": "RAM: 4 GB\nOS: PC"}
    assert game["metacritic"] == 87


def test_players_separate_failed_calls_from_zero_concurrency():
    def handle(request):
        result = 1 if request.url.params["appid"] == "7" else 42
        return response({"response": {"result": result, "player_count": 0}})

    games = [{"steam_id": "7", "title": "Game"}, {"steam_id": "8", "title": "Other"}]
    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        rows = list(catalog.players(http, {}, games))
    assert [(r["steam_id"], r["players"]) for r in rows] == [("7", 0)]


def test_missing_player_stats_does_not_block_the_batch():
    def handle(request):
        if request.url.params["appid"] == "7":
            return httpx.Response(404)
        return response({"response": {"result": 1, "player_count": 104}})

    games = [{"steam_id": "7", "title": "Game"}, {"steam_id": "8", "title": "Other"}]
    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        rows = list(catalog.players(http, {}, games))
    assert [(r["steam_id"], r["players"]) for r in rows] == [("8", 104)]


def test_optional_rawg_matches_year_and_rejects_ambiguous_names(monkeypatch):
    hits = [
        {"id": 1, "name": "Game", "released": "2000-01-01"},
        {"id": 2, "name": "Game", "released": "2024-01-01"},
    ]
    game = {"title": "Game", "igdb_id": "43", "release_date": "2024-01-01"}
    monkeypatch.delenv("RAWG_API_KEY", raising=False)
    assert not list(catalog.rawg(None, {}, [game]))
    monkeypatch.setenv("RAWG_API_KEY", "testkey")

    def handle(request):
        if request.url.path.endswith("/2"):
            return response({"name": "Game", "metacritic": 85, "slug": "game-2024"})
        return response({"results": hits})

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        fresh = list(catalog.rawg(http, {}, [game]))
        assert not list(catalog.rawg(http, {}, [{"title": "Game"}]))
    assert fresh[0]["metacritic"] == 85 and fresh[0]["igdb_id"] == "43"
    assert "testkey" not in str(fresh)


def test_watchlist_rotation_leaves_room_for_catalog():
    games = [{"id": i, "watchlisted": i < 3} for i in range(10)]
    state = {}
    seen = set()
    for _ in range(4):
        batch = catalog._rotate(games, state, "details", 4)
        assert len(batch) == 4 and batch[0]["watchlisted"]
        seen.update(g["id"] for g in batch)
    assert len(seen) == len(games)
