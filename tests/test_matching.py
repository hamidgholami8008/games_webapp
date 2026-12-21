import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.matching import (
    correct,
    ingest_game,
    ingest_listing,
    ingest_news,
    normalized,
    relink,
    reset,
)
from app.models import Article, Base, Correction, Game, Record


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(conn)
        conn.commit()
        with Session(conn) as session:
            yield session
    engine.dispose()


def game(db, title="Night Flight", source="igdb", eid="1", **fields):
    row = {"source": source, "external_id": eid, "title": title, **fields}
    return ingest_game(db, row).game_id


def listing(db, title="Night Flight", source="vgdl", eid="12", **fields):
    return ingest_listing(
        db,
        {
            "source": source,
            "external_id": eid,
            "title": title,
            "url": f"https://{source}.example/{eid}",
            **fields,
        },
    )


def news(db, title, source="ign", eid="1", day="2026-03-01", url=None):
    return ingest_news(
        db,
        {
            "source": source,
            "external_id": eid,
            "title": title,
            "url": url or f"https://{source}.example/{eid}",
            "published": f"{day}T08:30:00+00:00",
        },
    )


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_normalized_unicode():
    assert normalized("Tést’s® ™ / کار ۳") == "tests کار 3"


def test_child_first_same_id_keeps_canonical_artwork_and_pc_date(db):
    child = game(
        db,
        "Night Flight: Gold Edition",
        eid=3,
        kind="edition",
        igdb_id=1,
        editions=["Gold Edition"],
        cover="old",
    )
    port = game(
        db,
        "Night Flight PC",
        eid=2,
        kind="port",
        igdb_id=1,
        platforms=["PC"],
        releases=[{"platform": "PC", "date": "2026-07-14"}],
        release_date="2026-07-14",
    )
    primary = game(db, platforms=["Switch"], cover="new", kind="game", release_date="2024-02-01")
    assert child == port == primary
    data = db.get(Game, primary).data
    assert data["cover"] == "new"
    assert data["editions"] == ["Gold Edition"]
    assert data["platforms"] == ["Switch", "PC"]
    assert data["release_date"] == "2026-07-14"
    assert data["igdb_id"] == "1"
    assert count(db, Game) == 1
    assert count(db, Record) == 3


def test_remake_remaster_and_sequel_not_collapsed(db):
    original = game(db, kind="game", release_date="2000-03-01")
    remake = game(db, eid="2", kind="remake", release_date="2026-03-01")
    remaster = game(db, eid="3", kind="remaster", release_date="2026-03-01")
    sequel = game(db, "Night Flight II", eid="4", kind="game")
    assert len({original, remake, remaster, sequel}) == 4
    assert listing(db).game_id is None
    assert listing(db, title="Night Flight 2", eid="13").game_id == sequel


def test_duplicate_igdb_ids_same_day_title_or_developer(db):
    first = game(db, developers=["Arc"], release_date="2026-01-01")
    assert game(db, eid="2", release_date="2026-01-01") == first
    assert game(db, "Port", eid="20", kind="port", igdb_id="2") == first
    assert (
        game(
            db,
            "Nachtflug",
            eid="3",
            aliases=["Night Flight"],
            developers=["Arc"],
            release_date="2026-01-01",
        )
        == first
    )
    assert game(db, eid="4", release_date="2010-03-14") != first


def test_same_title_different_store_ids_stay_distinct(db):
    first = game(db, source="steam", eid="12")
    second = game(db, source="steam", eid="13")
    assert first != second
    assert game(db, steam_id="13") == second


def test_secondary_steam_edition_identity_survives_reload(db):
    base = game(db, steam_id="17")
    assert (
        game(db, "Night Flight Gold", eid="2", kind="edition", igdb_id="1", steam_id="27") == base
    )
    db.commit()
    assert game(db, "Nachtflug Gold", source="steam", eid="27") == base
    assert game(db, source="steam", eid="27", players=1) == base
    assert "Nachtflug Gold" in db.get(Game, base).data["aliases"]
    assert db.get(Game, base).data["steam_id"] == "17"
    assert "players" not in db.get(Game, base).data


@pytest.mark.parametrize(
    ("igdb_date", "steam_date", "expected"),
    [
        ("2027-01-19", "2027-01-18", "2027-01-19"),
        ("TBD", "2027-01-18", "2027-01-18"),
        ("Q2 2027", "2027", "Q2 2027"),
        ("2027", "Coming soon", "2027"),
    ],
)
def test_one_consistent_release_per_platform(db, igdb_date, steam_date, expected):
    for source, date in (("igdb", igdb_date), ("steam", steam_date)):
        key = "release_date" if "-" in date else "release_label"
        gid = game(
            db,
            source=source,
            platforms=["PC"],
            releases=[{"platform": "PC", "date": date}],
            **{key: date},
        )
    data = db.get(Game, gid).data
    assert data.get("release_date", data.get("release_label")) == expected
    assert data["releases"] == [{"platform": "PC", "date": expected}]


def test_steam_and_rawg_enrichment_preserves_data_and_ratings(db):
    gid = game(db, aliases=["Nachtflug"], critic_rating=84.6, igdb_rating=70)
    steam = game(
        db,
        "Nachtflug",
        source="steam",
        eid="33",
        description="Story",
        players=45,
        metacritic=80,
        platforms=["PC"],
    )
    assert gid == steam
    assert game(db, source="rawg", eid="23", metacritic=82) == gid
    assert game(db, source="steam", eid="33", players=0) == gid
    data = db.get(Game, gid).data
    assert data["players"] == 0
    assert data["description"] == "Story"
    assert data["metacritic"] == 82
    assert data["critic_rating"] == 84.6
    assert data["igdb_rating"] == 70
    assert data["steam_id"] == "33"
    assert count(db, Record) == 3


def test_bridge_across_existing_games_preserves_watchlist_and_corrections(db):
    a = game(db)
    b = game(db, "Local title", source="steam", eid="2", players=47)
    assert a != b
    db.get(Game, b).watchlisted = True
    post = listing(db, "Unrelated")
    correct(db, post.source, post.external_id, b)
    assert game(db, steam_id="2") == a
    assert count(db, Game) == 1
    assert db.get(Game, a).watchlisted
    assert db.get(Game, a).data["players"] == 47
    assert post.game_id == a
    assert db.get(Correction, (post.source, post.external_id)).game_id == a


def test_split_pin_survives_reload_and_can_be_reversed(db):
    primary = game(db, steam_id="10")
    assert game(db, "Localized", source="steam", eid="10", players=100) == primary
    correct(db, "steam", "10", 0)
    db.commit()
    assert "players" not in db.get(Game, primary).data
    assert "steam_id" not in db.get(Game, primary).data
    split = game(db, "Localized", source="steam", eid="10", players=90)
    assert game(db, steam_id="10") == primary
    assert split != primary
    reset(db, "steam", "10")
    db.commit()
    assert count(db, Game) == 1
    assert count(db, Correction) == 0
    assert db.get(Game, primary).data["players"] == 90


def test_reassign_and_block_rebuild_both_sides(db):
    left = game(db)
    right = game(db, "Day Flight", eid="3")
    assert game(db, source="steam", eid="2", players=7) == left
    correct(db, "steam", "2", right)
    assert "players" not in db.get(Game, left).data
    assert db.get(Game, right).data["players"] == 7
    correct(db, "steam", "2", None)
    assert game(db, source="steam", eid="2", players=8) is None
    assert "players" not in db.get(Game, right).data
    reset(db, "steam", "2")
    assert db.get(Game, left).data["players"] == 8


def test_manual_same_provider_merge_keeps_target_identity(db):
    source = game(db, title="Translated title")
    target = game(db, title="Main title", eid="2")
    db.get(Game, source).watchlisted = True
    correct(db, "igdb", "1", target)
    db.commit()
    assert game(db, title="Translated title") == target
    selected = db.get(Game, target)
    assert selected.watchlisted
    assert selected.title == "Main title"
    assert selected.data["igdb_id"] == "2"
    assert count(db, Game) == 1
    reset(db, "igdb", "1")
    assert count(db, Game) == 2
    assert db.get(Game, target).title == "Main title"


def test_unpinning_single_source_game_does_not_change_its_url(db):
    target = game(db)
    correct(db, "igdb", "1", target)
    reset(db, "igdb", "1")
    assert game(db) == target


@pytest.mark.parametrize("target", [None, 0, 900])
def test_prevent_orphan_correction(db, target):
    game(db)
    with pytest.raises(ValueError):
        correct(db, "igdb", "1", target)
    assert count(db, Correction) == 0


def test_rematching_manual_listing_and_reset(db):
    post = listing(db, title="Night Flight: Deluxe Edition")
    assert post.game_id is None
    original = game(db, kind="game")
    relink(db)
    assert post.game_id == original
    remake = game(db, eid="2", kind="remake")
    relink(db)
    assert post.game_id is None
    correct(db, "vgdl", "12", remake)
    db.commit()
    assert listing(db).game_id == remake
    correct(db, "vgdl", "12", None)
    assert listing(db, "Unmatched").game_id is None
    assert listing(db).game_id is None
    reset(db, "vgdl", "12")
    assert post.game_id is None


def test_repack_version_identity_and_provenance(db):
    primary = game(db)
    post = listing(db, release="FitGirl", version="v1.2", edition="Gold", size="9 GB")
    listing(db, release="FitGirl Repack", version="1.2", edition="Gold Edition", size="10 GB")
    listing(db, release="FitGirl", version="1.3", edition="Gold")
    listing(db, release="Other", version="1.3", edition="Gold")
    another = listing(db, source="downloadha", release="FitGirl", version="1.3", edition="Gold")
    assert post.game_id == another.game_id == primary
    assert len(post.data["variants"]) == 3
    assert post.data["variants"][0]["size"] == "10 GB"
    assert count(db, Record) == 3  # game and two source listings


def test_news_clusters_by_event_within_time_window_only(db):
    title = "Night Flight 2 delayed to 2027, developer says"
    first = news(db, title)
    other = news(db, "Developer delays Night Flight 2 to 2027", source="gematsu")
    sequel = news(db, "Night Flight 3 delayed to 2027, developer says", eid="2")
    trailer = news(db, "Night Flight 2 trailer for 2027", eid="3")
    later = news(db, title, eid="4", day="2026-04-01")
    assert first.cluster == other.cluster == first.id
    assert len({first.cluster, sequel.cluster, trailer.cluster, later.cluster}) == 4
    assert count(db, Article) == 5


def test_news_idempotent_by_url_and_provider_id(db):
    url = "https://ign.example/story/?utm_source=rss"
    article = news(db, "Title", url=url)
    assert news(db, "Title updated", eid="22", url="https://ign.example/story").id == article.id
    assert news(db, "New title", url="https://ign.example/moved").id == article.id
    assert count(db, Article) == 1
