"""Reconcile immutable provider identities with editable canonical games.

The caller owns the transaction. Records retain provider-specific facts so that
moving one source to another game can rebuild *both* games from their evidence.
"""

import re
import unicodedata
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .models import Article, Correction, Game, Record


def normalized(title: str) -> str:
    """Unicode-preserving comparison, ignoring trademarks and punctuation."""
    text = unicodedata.normalize("NFKD", title.replace("™", "").replace("®", "")).casefold()
    text = "".join(
        str(unicodedata.decimal(c)) if c.isdecimal() else c
        for c in text
        if not unicodedata.combining(c) and c not in "'’"
    )
    return " ".join(re.findall(r"[^\W_]+", text))


_EDITION = re.compile(
    r" (?:game of the year|goty|(?:digital )?(?:deluxe|premium|ultimate|standard|"
    r"collector[s]?|gold|complete|special)) edition$| (?:game of the year|goty)$"
)
_NUMERALS = "ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi"
_ROMAN = {s: n for n, s in enumerate(_NUMERALS.split(), 2)}
_REVISIONS = {"remake", "remaster", "standalone_expansion"}
_PROVIDERS = ("igdb", "steam", "rawg")


def _key(title: str) -> str:
    words = _EDITION.sub("", normalized(title)).split()
    if len(words) > 1 and words[-1] in _ROMAN:
        words[-1] = str(_ROMAN[words[-1]])
    return " ".join(words)


def _titles(data):
    return {_key(t) for t in (data["title"], *data.get("aliases", []))} - {""}


def _ids(data):
    return {
        (source, str(data[f"{source}_id"])) for source in _PROVIDERS if data.get(f"{source}_id")
    }


class _Index:
    """Snapshot of names and identifier claims, scoped to one write transaction."""

    def __init__(self, db: Session):
        self.by_name = defaultdict(set)
        self.by_id = defaultdict(set)
        self.claims = defaultdict(set)
        # A catalogue can contain large descriptions, art lists and system
        # requirements. Project only identity fields into this short-lived map.
        for gid, title, aliases in db.execute(select(Game.id, Game.title, Game.data["aliases"])):
            for name in _titles({"title": title, "aliases": aliases or []}):
                self.by_name[name].add(gid)
        # A game may have several Steam applications and edition IDs. The
        # primary store link on the game is only one of those identities.
        query = select(
            Record.game_id,
            *(Record.data[f"{s}_id"].as_string() for s in _PROVIDERS),
        ).where(Record.kind == "game", Record.game_id.is_not(None))
        for gid, *ids in db.execute(query):
            self.claims[gid].update((s, str(v)) for s, v in zip(_PROVIDERS, ids, strict=True) if v)
        for gid, claims in self.claims.items():
            for identity in claims:
                self.by_id[identity].add(gid)
        self.pins = {
            (row.source, row.external_id): row.game_id for row in db.scalars(select(Correction))
        }

    def add(self, gid, data, records):
        for name in _titles(data):
            self.by_name[name].add(gid)
        for record in records:
            self.claims[gid].update(_ids(record.data))
        for identity in self.claims[gid]:
            self.by_id[identity].add(gid)

    def discard(self, game):
        if game.data:
            for name in _titles(game.data):
                self.by_name[name].discard(game.id)
            for identity in self.claims.pop(game.id, ()):
                self.by_id[identity].discard(game.id)

    def names(self, data):
        return set().union(*(self.by_name[name] for name in _titles(data)))


def _index(db):
    transaction = db.get_transaction() or db.begin()
    if db.info.get("matching_transaction") is not transaction:
        db.info["matching_index"] = _Index(db)
        db.info["matching_transaction"] = transaction
    return db.info["matching_index"]


def _year(data):
    date = data.get("release_date") or data.get("release_label") or ""
    year = re.search(r"\b(?:19|20)\d{2}\b", date)
    return int(year[0]) if year else None


def _compatible(row, other):
    """A name alone cannot join two games from the same provider."""
    kind, other_kind = row.get("kind"), other.get("kind")
    both_igdb = row.get("igdb_id") and other.get("igdb_id")
    if both_igdb and kind != other_kind and {kind, other_kind} & _REVISIONS:
        return False
    year, other_year = _year(row), _year(other)
    if year and other_year and abs(year - other_year) > 1:
        return False
    if any(row.get(k) and other.get(k) and row[k] != other[k] for k in ("steam_id", "rawg_id")):
        return False
    if both_igdb and row["igdb_id"] != other["igdb_id"]:
        same_day = row.get("release_date") and row["release_date"] == other.get("release_date")
        companies = {normalized(d) for d in row.get("developers", [])}
        shared = companies.intersection(normalized(d) for d in other.get("developers", []))
        return bool(same_day and (shared or _key(row["title"]) == _key(other["title"])))
    return True


def _match_name(db, data):
    matches = [gid for gid in _index(db).names(data) if _compatible(data, db.get(Game, gid).data)]
    return matches[0] if len(matches) == 1 else None


def _record(db, source, external_id):
    return db.scalar(select(Record).filter_by(source=source, external_id=external_id))


def _priority(record, pins):
    child = record.data.get("kind") in {"edition", "port"}
    # Assigning an older duplicate to a newer game should keep the selected
    # game's primary title and artwork when both belong to the same provider.
    secondary = (record.source, record.external_id) in pins
    return (3 if child else _PROVIDERS.index(record.source), secondary, record.id)


def _precision(date):
    """Prefer a day over a release window, and a window over a placeholder."""
    if not date:
        return 0
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        return 3
    if re.fullmatch(r"\d{4}", date):
        return 1
    return 2 if re.search(r"\b\d{4}\b", date) else 0


def _release_order(row):
    platforms = {normalized(p) for p in row.get("platforms", [])}
    pc = row["source"] == "steam" or platforms & {"pc", "windows", "pc microsoft windows"}
    return bool(pc), _precision(row.get("release_date") or row.get("release_label"))


def _collect(rows, field):
    values = {}
    for row in rows:
        for item in row.get(field, []):
            if isinstance(item, str):
                key = normalized(item)
            elif field == "releases":
                key = normalized(item["platform"])
                if key in values and _precision(item.get("date")) > _precision(
                    values[key].get("date")
                ):
                    values[key] = item
            else:
                key = item.get("id") or item["url"].rstrip("/")
            values.setdefault(key, item)
    return list(values.values())


def _materialize(records, gid, pins):
    """Rebuild, rather than incrementally append, to make corrections reversible."""
    rows = [r.data for r in sorted(records, key=lambda r: _priority(r, pins))]
    data = {}
    for row in reversed(rows):
        if row["source"] == "rawg":
            # RAWG carries these hints from the caller to simplify matching.
            # They aren't independent evidence for adopting a store ID.
            row = {k: v for k, v in row.items() if k not in ("steam_id", "igdb_id")}
        data.update(row)
    for field in (
        "aliases",
        "genres",
        "developers",
        "publishers",
        "platforms",
        "screenshots",
        "stores",
        "releases",
        "videos",
        "editions",
    ):
        data[field] = _collect(rows, field)
    for row in rows:
        if row["title"] != data["title"] and row["title"] not in data["aliases"]:
            data["aliases"].append(row["title"])
        if row.get("kind") == "edition" and not row.get("editions"):
            data["editions"].append(row["title"])
        if row["source"] == "rawg" and row.get("metacritic") is not None:
            data["metacritic"] = row["metacritic"]
            if row.get("metacritic_url"):
                data["metacritic_url"] = row["metacritic_url"]
    for source, external_id in _ids(data):
        if pins.get((source, external_id), gid) != gid:
            del data[f"{source}_id"]
            if source == "steam":
                data["stores"] = [
                    s
                    for s in data["stores"]
                    if urlsplit(s["url"]).path.rstrip("/") != f"/app/{external_id}"
                ]
    if "players" in data:
        data.pop("players")
        for row in rows:
            if "players" in row and row.get("steam_id") == data.get("steam_id"):
                data["players"] = row["players"]
                break
    data["popularity"] = max((r.get("popularity", 0) for r in rows), default=0)
    # Steam library heroes are widescreen backgrounds, whereas some catalog
    # artwork consists only of a logo on a solid or transparent background.
    for row in rows:
        if (
            row["source"] == "steam"
            and row.get("steam_id") == data.get("steam_id")
            and "/library_hero" in (row.get("background") or "")
        ):
            data["background"] = row["background"]
            break

    dates = [r for r in rows if r.get("release_date") or r.get("release_label")]
    if dates:
        chosen = max(dates, key=_release_order)
        for key in ("release_date", "release_label", "upcoming"):
            data.pop(key, None)
            if key in chosen:
                data[key] = chosen[key]
    return data


def _rebuild(db, gid, replacement=None):
    if gid is None:
        return
    db.flush()
    index = _index(db)
    game = db.get(Game, gid)
    records = list(db.scalars(select(Record).filter_by(kind="game", game_id=gid)))
    if not records and replacement is None:
        raise ValueError("A game must keep at least one catalog source.")
    index.discard(game)
    if records:
        game.data = _materialize(records, gid, index.pins)
        game.title = game.data["title"]
        index.add(gid, game.data, records)
    else:
        _retire(db, game, replacement)
    db.flush()


def _retire(db, game, target):
    """Move dependent rows before removing an empty or merged game."""
    if game.watchlisted:
        db.get(Game, target).watchlisted = True
    for model in (Record, Correction):
        db.execute(update(model).where(model.game_id == game.id).values(game_id=target))
    pins = _index(db).pins
    for key, value in pins.items():
        if value == game.id:
            pins[key] = target
    db.delete(game)
    db.flush()


def _choose_game(db, record, reuse_id=None):
    """Explicit IGDB parent and store identifiers outrank title similarity."""
    index = _index(db)
    key = record.source, record.external_id
    if key in index.pins:
        return index.pins[key]
    row = record.data
    matches = []
    for source in _PROVIDERS:
        value = row.get(f"{source}_id")
        if not value:
            continue
        if source == "igdb" and row.get("kind") in {"edition", "port"}:
            # A parent can itself be a secondary IGDB record whose ID isn't
            # the primary identifier exposed on Game.data.
            parent = _record(db, source, value)
            if parent and parent.game_id:
                matches.append(parent.game_id)
                continue
        if (source, value) in index.pins:
            continue
        claims = index.by_id[source, value]
        if len(claims) != 1:
            continue
        gid = next(iter(claims))
        other = db.get(Game, gid).data
        if (
            source != "igdb"
            and row.get("igdb_id")
            and other.get("igdb_id")
            and row["igdb_id"] != other["igdb_id"]
            and not _compatible(row, other)
        ):
            continue
        matches.append(gid)

    target = matches[0] if matches else record.game_id or _match_name(db, row)
    if target is None:
        return reuse_id or _new_game(db, row)
    # A newly discovered cross-reference can bridge two pre-existing catalogs.
    # An operator's split always takes precedence over that inference.
    for gid in set(matches) - {target, record.game_id}:
        if any(s in _PROVIDERS and g in (gid, target) for (s, _), g in index.pins.items()):
            continue
        game = db.get(Game, gid)
        index.discard(game)
        _retire(db, game, target)
    return target


def _new_game(db, data):
    game = Game(title=data["title"], data={})
    db.add(game)
    db.flush()
    return game.id


def ingest_game(db: Session, item: dict) -> Record:
    row = {k: v for k, v in item.items() if v is not None and v != "" and v != [] and v != {}}
    source, external_id = row["source"], str(row["external_id"])
    row["external_id"] = external_id
    row.setdefault(f"{source}_id", external_id)
    for key, value in _ids(row):
        row[f"{key}_id"] = value
    record = _record(db, source, external_id)
    if record is None:
        record = Record(source=source, external_id=external_id, kind="game", data={})
    previous = record.game_id
    old = dict(record.data)
    if "players" in row and old.get("title"):
        # The activity endpoint only returns a count. Its title is copied
        # from the canonical game and mustn't overwrite a store alias.
        row["title"] = old["title"]
    if "release_date" in row or "release_label" in row:
        old.pop("release_date", None)
        old.pop("release_label", None)
    record.data = old | row
    target = _choose_game(db, record)
    record.game_id = target
    db.add(record)
    if previous != target:
        _rebuild(db, previous, target)
    _rebuild(db, target)
    return record


def _listing_target(db, record):
    index = _index(db)
    key = record.source, record.external_id
    if key in index.pins:
        return index.pins[key]
    candidates = index.names(record.data)
    return next(iter(candidates)) if len(candidates) == 1 else None


def variant_key(item: dict) -> tuple[str, str, str]:
    release = normalized(item.get("release") or "").replace(" repack", "")
    edition = normalized(item.get("edition") or "").removesuffix(" edition")
    version = re.sub(r"^(?:version|ver|v)\s*(?=\d)", "", normalized(item.get("version") or ""))
    return release, edition, version


def ingest_listing(db: Session, item: dict) -> Record:
    source, external_id = item["source"], str(item["external_id"])
    record = _record(db, source, external_id)
    if record is None:
        record = Record(source=source, external_id=external_id, kind="listing", data={})
    # Versions belong to a post. Never let a later fetch from a different site
    # replace the URL or publication information of another site's version.
    variants = {variant_key(v): v for v in record.data.get("variants", [])}
    key = variant_key(item)
    fresh = {k: v for k, v in item.items() if v}
    previous = variants.get(key, {})
    if fresh.get("published", "") < previous.get("published", ""):
        variants[key] = fresh | previous
    else:
        variants[key] = previous | fresh
    record.data = {"title": item["title"], "url": item["url"], "variants": list(variants.values())}
    record.game_id = _listing_target(db, record)
    db.add(record)
    db.flush()
    return record


def relink(db: Session):
    """Retry unassigned posts, and withdraw matches that became ambiguous."""
    _index(db)
    for record in db.scalars(select(Record).filter_by(kind="listing")):
        target = _listing_target(db, record)
        if record.game_id != target:
            record.game_id = target
    db.flush()


def _restore_claims(db, source, external_id, exclude):
    # A previous manual move may have suppressed, e.g., a Steam ID supplied
    # by IGDB. Only revisit these references when an operator changes a pin.
    ids = db.scalars(
        select(Record.game_id).where(
            Record.kind == "game",
            Record.data[f"{source}_id"].as_string() == external_id,
        )
    )
    for gid in set(ids) - {exclude, None}:
        _rebuild(db, gid)


def correct(db: Session, source: str, external_id: str, game_id: int | None):
    """Pin to an existing game, split (0), or suppress a source (None)."""
    record = _record(db, source, external_id)
    if record is None:
        raise ValueError("Source record not found.")
    if game_id and db.get(Game, game_id) is None:
        raise ValueError("Game not found.")
    previous = record.game_id
    if game_id == 0 and record.kind != "game":
        raise ValueError("Only a catalog source can create a game.")
    if previous and record.kind == "game" and not game_id:
        other = db.scalar(
            select(Record.id).filter_by(kind="game", game_id=previous).where(Record.id != record.id)
        )
        if other is None:
            raise ValueError("A game must keep at least one catalog source.")
    index = _index(db)
    if game_id == 0:
        game_id = _new_game(db, record.data)
    key = source, external_id
    pin = db.get(Correction, key) or Correction(source=source, external_id=external_id)
    pin.game_id = game_id
    db.add(pin)
    index.pins[key] = game_id
    record.game_id = game_id
    db.flush()
    if record.kind == "game":
        if previous != game_id:
            _rebuild(db, previous, game_id)
        _rebuild(db, game_id)
        _restore_claims(db, source, external_id, game_id)
        relink(db)


def reset(db: Session, source: str, external_id: str):
    """Release a manual mapping and rematch without its own prior evidence."""
    key = source, external_id
    pin = db.get(Correction, key)
    record = _record(db, *key)
    if pin is None or record is None:
        raise ValueError("Correction not found.")
    index = _index(db)
    del index.pins[key]
    db.delete(pin)
    if record.kind == "listing":
        record.game_id = _listing_target(db, record)
        db.flush()
        return
    old = record.game_id
    reuse_id = None
    record.game_id = None
    db.flush()
    if old:
        if db.scalar(select(Record.id).filter_by(kind="game", game_id=old)):
            _rebuild(db, old)
        else:
            index.discard(db.get(Game, old))
            reuse_id = old
    _restore_claims(db, source, external_id, old)
    target = _choose_game(db, record, reuse_id)
    record.game_id = target
    if old != target:
        _rebuild(db, old, target)
    _rebuild(db, target)
    relink(db)


_TRACKING = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref_src"}


def _article_url(url):
    parts = urlsplit(url)
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING
    ]
    return urlunsplit(
        (parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), "")
    )


_STOPWORDS = (
    "the a an with by from and into now to on of in at for after its it is as this that "
    "says has have gets get new first out another more game gaming here are will be up was "
    "about just finally official confirms confirmed coming been their can this next "
    "getting own our you your but who we all each other"
)
_STOP = frozenset(_STOPWORDS.split())
_EVENT = {
    "delay": "delayed delays delay postponed postpones pushed",
    "launch": "launch launches launched launching release releases releasing released",
    "announce": "announced announces announce announcement revealed reveals reveal",
    "review": "review reviews reviewed",
    "trailer": "trailer trailers",
    "sale": "sold sales sells",
    "update": "patch update updates",
    "cancel": "cancels cancelled canceled cancel",
    "shutdown": "closed closure shutdown shuts",
    "layoff": "layoffs layoff",
    "death": "dead died dies",
}
_STEMS = {token: stem for stem, words in _EVENT.items() for token in words.split()}
_STEMS.update(film="movie", maker="developer", dev="developer", starred="actor")


@lru_cache(maxsize=2048)
def _headline(title):
    canonical = normalized(title)
    words = canonical.split()
    terms = {_STEMS.get(t, t) for t in words if t not in _STOP}
    return canonical, terms, terms & _EVENT.keys(), {t for t in terms if t.isdecimal()}


def _similarity(left, right):
    title_a, a, events_a, numbers_a = _headline(left)
    title_b, b, events_b, numbers_b = _headline(right)
    if title_a == title_b:
        return 1
    if numbers_a and numbers_b and not (numbers_a <= numbers_b or numbers_b <= numbers_a):
        return 0
    if events_a and events_b and not events_a.intersection(events_b):
        return 0
    common = len(a & b)
    if common < 3 or len((a & b) - _EVENT.keys()) < 2:
        return 0
    # Discount the extra context in a longer headline when at least four
    # terms of a shorter headline refer to the same event.
    dice = 2 * common / (len(a) + len(b))
    if common >= 4:
        return (dice + common / min(len(a), len(b))) / 2
    return dice


def _cluster(db, title, published):
    # Compare only to representatives to avoid chaining unrelated stories
    # through transitive matches. Bound the news window, not the whole archive.
    stamp = datetime.fromisoformat(published)
    week = timedelta(days=6)
    candidates = db.execute(
        select(Article.id, Article.title).where(
            Article.cluster == Article.id,
            Article.published.between((stamp - week).isoformat(), (stamp + week).isoformat()),
        )
    )
    score, cluster = max(
        ((_similarity(title, other), aid) for aid, other in candidates),
        default=(0, None),
    )
    return cluster if score >= 0.63 else None


def ingest_news(db: Session, item: dict) -> Article:
    url = _article_url(item["url"])
    article = db.scalar(select(Article).filter_by(url=url))
    if article is not None and article.source != item["source"]:
        return article
    if article is None:
        article = db.scalar(
            select(Article).filter_by(source=item["source"], external_id=str(item["external_id"]))
        )
    published = item.get("published") or (
        article.published if article else datetime.now(UTC).isoformat()
    )
    if article is None:
        article = Article(
            source=item["source"],
            external_id=str(item["external_id"]),
            cluster=_cluster(db, item["title"], published) or 0,
            data={},
        )
        db.add(article)
    article.url = url
    article.title = item["title"]
    article.published = published
    article.data = article.data | {k: v for k, v in item.items() if v is not None}
    db.flush()
    if not article.cluster:
        article.cluster = article.id
        db.flush()
    return article
