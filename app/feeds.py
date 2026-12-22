"""Publisher feeds and bounded, metadata-only listing adapters."""

import hashlib
import io
import json
import math
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from html import unescape
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

import feedparser
import jdatetime
from bs4 import BeautifulSoup
from protego import Protego

from .http import HTTP
from .matching import _key as _title_key

_RSS = {
    "pcgamer": ("PC Gamer", "https://www.pcgamer.com/rss/news/"),
    "eurogamer": ("Eurogamer", "https://www.eurogamer.net/feed/news"),
    "gematsu": ("Gematsu", "https://www.gematsu.com/feed"),
    "gamespot": ("GameSpot", "https://www.gamespot.com/feeds/news/"),
    "ign": ("IGN", "https://www.ign.com/rss/articles/feed?tags=games"),
    "xbox": ("Xbox Wire", "https://news.xbox.com/en-us/feed/"),
    "playstation": ("PlayStation Blog", "https://blog.playstation.com/feed/"),
    "eurogamer_reviews": ("Eurogamer", "https://www.eurogamer.net/feed/reviews"),
    "gamespot_reviews": ("GameSpot", "https://www.gamespot.com/feeds/reviews/"),
}
NEWS = {key: label for key, (label, _) in _RSS.items()}
REVIEWS = {key for key in NEWS if key.endswith("_reviews")}


def _headers(state):
    return {key: state[key] for key in ("If-None-Match", "If-Modified-Since") if state.get(key)}


def _save_validators(state, response):
    state["If-None-Match"] = response.headers.get("etag")
    state["If-Modified-Since"] = response.headers.get("last-modified")


def _link(value, base):
    if not value or "\\" in value or any(ord(c) < 32 for c in value):
        return None
    try:
        parts = urlsplit(urljoin(base, value))
        if parts.scheme in ("https", "http") and parts.hostname and not parts.username:
            return urlunsplit(parts._replace(fragment=""))
    except ValueError:
        pass
    return None


def _image(entry, summary, url):
    for key in ("media_content", "media_thumbnail", "enclosures"):
        for media in entry.get(key, []):
            if media.get("medium", "image") == "image" and media.get("type", "image").startswith(
                "image"
            ):
                src = _link(media.get("url") or media.get("href"), url)
                if src:
                    return src
    img = summary.find("img", src=True)
    if not img and entry.get("content"):
        markup = entry["content"][0].get("value", "")[:12000]
        img = BeautifulSoup(markup, "html.parser").find("img", src=True)
    return _link(img["src"], url) if img else None


def news(http: HTTP, source: str, state: dict):
    """Use conditional requests and identities stable across tracking parameters."""
    _, feed_url = _RSS[source]
    response = http.get(feed_url, headers=_headers(state))
    if response.status_code == 304:
        return
    feed = feedparser.parse(
        io.BytesIO(response.content), sanitize_html=False, resolve_relative_uris=False
    )
    # Some feeds omit both HTTP validators. Skip unchanged entries while still
    # allowing edits and new comment counts to update older stories.
    seen = {}
    previous = state.get("stories", {})
    for entry in feed.entries[:100]:
        url = _link(entry.get("link"), feed_url)
        if not url or not entry.get("title"):
            continue
        parts = urlsplit(url)
        query = "&".join(
            x for x in parts.query.split("&") if not x.startswith(("utm_", "fbclid=", "gclid="))
        )
        url = urlunsplit(parts._replace(query=query))
        if url in seen:
            continue
        summary = BeautifulSoup(entry.get("summary", "")[:6000], "html.parser")
        item = {
            "source": source,
            "external_id": entry.get("id") or url,
            "url": url,
            "title": " ".join(unescape(entry.title).split())[:500],
            "summary": " ".join(summary.get_text(" ", strip=True).split())[:420],
            "image": _image(entry, summary, url),
        }
        published = entry.get("published_parsed") or entry.get("updated_parsed")
        if published:
            item["published"] = datetime(*published[:6], tzinfo=UTC).isoformat()
        comments = entry.get("slash_comments") or ""
        if comments.isdecimal():
            item["popularity"] = min(100, 15 * math.log1p(int(comments[:10])))
        seen[url] = hashlib.blake2s(json.dumps(item).encode(), digest_size=16).hexdigest()
        if seen[url] != previous.get(url):
            yield item
    if not seen:
        raise ValueError("No readable articles in feed")
    state["stories"] = seen
    _save_validators(state, response)


@dataclass(frozen=True)
class _Site:
    name: str
    index: str
    selector: str


_SITES = {
    "downloadha": _Site(
        "Downloadha", "https://www.downloadha.com/", "h1.entry-title a, .post-title a, h2 a, h3 a"
    ),
    "par30games": _Site(
        "Par30Games", "https://par30games.net/pc/", "article.post h2 a, article.slider-post h2 a"
    ),
    "vgdl": _Site(
        "VGDL",
        "https://vgdl.ir/",
        ".post_box__title a, article h2 a, .entry-title a, .post-title a, h3 a",
    ),
    "p30day": _Site(
        "P30Day",
        "https://www.p30day.ir/game/pc1",
        "article.modernPreview h2 a, .starPosts li a, section.special li a",
    ),
}
LISTINGS = {key: site.name for key, site in _SITES.items()}

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك\u200c٫", "01234567890123456789یک .")
_MONTHS = [
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
]
_GROUP = re.compile(
    r"\b(FitGirl|DODI|ElAmigos|RUNE|TENOKE|GOG|SKIDROW|CODEX|FLT|PLAZA|"
    r"GoldBerg|KaOs|Razor1911|P2P|VOICES38|DOGE|FAiRLiGHT|TiNYiSO|EMPRESS)\b",
    re.IGNORECASE,
)
_EDITION = re.compile(
    r"\b((?:(?:Digital |Super )?(?:Deluxe|Standard|Premium|Collector[’']?s|"
    r"Ultimate|Complete|Special|Gold|Legendary|Platinum|Definitive|Anniversary|Royal|"
    r"Enhanced|Limited|Game of the Year|GOTY) Edition)|GOTY|(?<=[–—-] )[\w ]+ Edition)\b",
    re.IGNORECASE,
)
_VERSION = re.compile(
    r"(?<!\w)(?:v(?:er(?:sion)?)?\.?|build|ورژن|نسخه)\s*[:#-]?\s*"
    r"(\d+(?:\.\d+)+(?:[a-z]\d*)?|\d{4,})\b",
    re.IGNORECASE,
)
_SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(GB|MB|گیگا\s*بایت|مگا\s*بایت)\b", re.IGNORECASE)
_PC = re.compile(r"کامپیوتر|رایانه|پی\s*سی|\bpc\b", re.IGNORECASE)


def _clean(text):
    return " ".join(text.translate(_DIGITS).split())


def _match(pattern, text):
    match = pattern.search(text)
    return match.group(1) if match else None


def _size(text):
    match = _SIZE.search(text)
    if match:
        units = "GB" if match[2].lower().startswith(("g", "گ")) else "MB"
        return f"{match[1]} {units}"


def _title(text):
    # Keep sequel numbers, remake/remaster qualifiers and genuine subtitle words.
    name = _PC.split(text)[0].split("+")[0]
    for pattern in (_VERSION, _EDITION):
        name = pattern.sub("", name)
    name = re.sub(r"[-–—]\s*" + _GROUP.pattern, "", name, flags=re.IGNORECASE)
    name = re.sub(r"[\u0600-\u06ff]+", " ", name)
    name = re.sub(r"(?<=\d)(?=[A-Z][a-z])", " ", name)
    return " ".join(name.split()).strip(" -:–—|()[]")


def _published(node):
    tag = node.select_one(
        'meta[property="article:modified_time"], meta[property="og:updated_time"]'
    ) or node.select_one('meta[property="article:published_time"], time[datetime]')
    if tag:
        value = tag.get("content") or tag.get("datetime")
        if value and re.match(r"^20\d\d-\d\d-\d\d", value):
            return value[:10]
    text = _clean(node.get_text(" ", strip=True))
    numeric = re.search(r"\b(14\d\d|13\d\d)/(\d{1,2})/(\d{1,2})\b", text)
    written = re.search(r"\b(\d{1,2}) (" + "|".join(_MONTHS) + r") (14\d\d|13\d\d)\b", text)
    try:
        if numeric:
            return jdatetime.date(*map(int, numeric.groups())).togregorian().isoformat()
        if written:
            return (
                jdatetime.date(int(written[3]), _MONTHS.index(written[2]) + 1, int(written[1]))
                .togregorian()
                .isoformat()
            )
    except ValueError:
        pass
    return None


def _document(html):
    doc = BeautifulSoup(html, "html.parser")
    if doc.select_one("#lsrecaptcha-form") or (
        doc.title
        and re.search(
            r"بررسی امنیتی|Just a moment|Access Denied|Forbidden|captcha",
            doc.title.text,
            re.IGNORECASE,
        )
    ):
        raise PermissionError("Publisher access challenge")
    return doc


def _posts(source, html):
    site = _SITES[source]
    doc = _document(html)
    seen = set()
    # Prefer the rich article card when a featured link repeats the same story.
    anchors = sorted(doc.select(site.selector), key=lambda a: a.find_parent("article") is None)
    for anchor in anchors:
        heading = _clean(anchor.get_text(" ", strip=True) or anchor.get("title", ""))
        url = _link(anchor.get("href"), site.index)
        if not url or "بازی" not in heading or not _PC.search(heading):
            continue
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.netloc != urlsplit(site.index).netloc
            or parts.query
            or not parts.path.endswith(("/", ".html"))
            or parts.path == "/"
        ):
            continue
        title = _title(heading)
        if not title or url in seen:
            continue
        seen.add(url)
        card = anchor.find_parent("article") or anchor.find_parent(class_="post") or anchor.parent
        labels = " ".join(
            _clean(el.get_text(" ", strip=True))
            for el in card.select(
                "figure p[title], .version, .size, .post-update, li, strong, .release, .update"
            )
        )
        text = f"{heading} {labels}"
        post_id = None
        if source == "par30games":
            post_id = _match(re.compile(r"^/(\d+)/"), parts.path)
        elif source == "p30day":
            post_id = _match(re.compile(r"-(\d+)\.html$"), parts.path)
        group_text = re.sub(re.escape(title), "", text, flags=re.IGNORECASE)
        yield {
            "source": source,
            "external_id": post_id or parts.path,
            "title": title,
            "url": url,
            "version": _match(_VERSION, text),
            "size": _size(text),
            "edition": _match(_EDITION, text),
            "published": _published(card),
            "groups": list(dict.fromkeys(_GROUP.findall(group_text))),
        }
        if len(seen) == 30:
            break
    if not seen:
        raise ValueError("No matching posts in listing index")


def _par30_variants(post, html):
    doc = BeautifulSoup(html, "html.parser")
    content = doc.select_one(".dw-game-single")
    if not content:
        raise ValueError("Missing game detail")
    date = _published(doc) or post["published"]
    notes = [_clean(node.get_text(" ", strip=True)) for node in content.select("p strong")]
    found = False
    for icon in content.select(".icon-download-to-folder"):
        # Only the release group header has the total size. Never follow a part link.
        label = _clean(icon.parent.get_text(" ", strip=True))
        group = _match(re.compile(r"نسخه\s+(.+?)\s+حجم"), label)
        if not group:
            continue
        found = True
        note = next((s for s in notes if group.lower() in s.lower()), "")
        yield dict(
            post,
            release=group,
            size=_size(label),
            published=date,
            edition=_match(_EDITION, note) or post["edition"],
            version=_match(_VERSION, note) or post["version"],
        )
    if not found:
        yield dict(post, published=date)


def _publisher(http: HTTP, source: str):
    """Fetch publisher policy before any listing, sitemap or article request."""
    site = _SITES[source]
    response = http.get(
        urljoin(site.index, "/robots.txt"), follow_redirects=False, allow_status={404}
    )
    if response.status_code != 404 and "<html" in response.text.lower():
        raise PermissionError("Unable to read publisher rules")
    rules = Protego.parse("" if response.status_code == 404 else response.text)
    agent = "GameDeck"
    delay = rules.crawl_delay(agent) or 0
    if delay > 30:
        raise PermissionError("Publisher requires longer crawl delay")

    def get_page(url, **kwargs):
        if not url.startswith(urljoin(site.index, "/")):
            raise ValueError("Unexpected publisher host")
        if not rules.can_fetch(url, agent):
            raise PermissionError("Disallowed by publisher")
        if delay:
            time.sleep(delay)
        return http.get(url, follow_redirects=False, **kwargs)

    return get_page, rules


# Both sites disallow /?s= and /search/. Filter URLs published in their sitemaps
# locally and verify the actual article before associating it with a game.
_MAPS = {"vgdl": "post", "downloadha": "game"}


def _index_url(source, rules):
    url = _SITES[source].index + "sitemap_index.xml"
    return url if url in rules.sitemaps else None


def _map_rows(response, root):
    xml = response.content
    if len(xml) > 2_000_000:
        raise ValueError("Unexpected sitemap")
    if b"<html" in xml[:500].lower():
        _document(response.text)  # Distinguish a challenge from an invalid map.
        raise ValueError("HTML returned for sitemap")
    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml or b"\x00" in xml:
        raise ValueError("Unexpected sitemap")
    try:
        tree = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError("Malformed sitemap") from exc
    if tree.tag.split("}")[-1] != root:
        raise ValueError("Unexpected sitemap format")
    # Only the direct loc element is a page. An image:loc is never an article.
    rows = [(node.findtext("{*}lastmod") or "", node.findtext("{*}loc") or "") for node in tree]
    if not any(url for _, url in rows):
        raise ValueError("Empty sitemap")
    return sorted(rows, reverse=True)


def _article_slug(source, url):
    prefix = _SITES[source].index + ("game/" if source == "downloadha" else "")
    if not url.startswith(prefix) or not url.endswith("/") or len(url) > 1024:
        return None
    slug = unquote(url[len(prefix) : -1])
    if not re.fullmatch(r"[\w-]+", slug):
        return None
    return re.sub(r"^(?:download-)?pc\d*-|-(?:for-)?pc\d*$", "", slug, flags=re.IGNORECASE)


def _article(source, url, html, names, modified=""):
    doc = _document(html)
    canonical = doc.select_one('link[rel="canonical"][href]')
    if canonical and _link(canonical["href"], url) != url:
        raise ValueError("Unexpected article destination")
    heading = doc.select_one("h1.entry-title") or doc.find("h1")
    if not heading:
        raise ValueError("Missing article title")
    label = _clean(heading.get_text(" ", strip=True))
    title = _title(label)
    if "بازی" not in label or not _PC.search(label) or _title_key(title) not in names:
        return []
    post = {
        "source": source,
        "external_id": urlsplit(url).path,
        "title": title,
        "url": url,
        "edition": _match(_EDITION, label),
        "version": _match(_VERSION, label),
        "published": _published(doc)
        or (modified[:10] if re.match(r"^20\d\d-\d\d-\d\d", modified) else None),
    }
    if source == "vgdl":
        variants = []
        for tag in doc.select(".irpl-download-legacy-content strong"):
            text = _clean(tag.get_text(" ", strip=True))
            if "بازی" not in text or not _size(text):
                continue
            variants.append(
                dict(
                    post,
                    size=_size(text),
                    release=_match(_GROUP, text.replace(title, "")),
                    edition=_match(_EDITION, text) or post["edition"],
                    version=_match(_VERSION, text) or post["version"],
                )
            )
        if variants:
            return variants
    else:
        for tag in doc.select("article li.list-group-item"):
            text = _clean(tag.get_text(" ", strip=True))
            if text.startswith("حجم"):
                # The publisher does not always identify which size belongs to which group.
                sizes = [_size(m[0]) for m in _SIZE.finditer(text)]
                post["size"] = " / ".join(sizes) or None
                break
    return [dict(post, release=_match(_GROUP, label.replace(title, "")))]


def _sitemap_listings(get_page, source, index_url, games, state=None):
    """Newest map plus one older map per run. Never guess a permalink from a title."""
    names = {
        _title_key(t) for game in games for t in (game["title"], *(game.get("aliases") or [])) if t
    } - {""}
    base = _SITES[source].index
    pattern = re.compile(re.escape(base + _MAPS[source]) + r"-sitemap\d*\.xml")
    maps = [
        url for _, url in _map_rows(get_page(index_url), "sitemapindex") if pattern.fullmatch(url)
    ]
    if not maps:
        raise ValueError("Missing game sitemap")
    scheduled = state is not None
    seen = dict(state.get("checked_articles", {})) if scheduled else {}
    candidates = dict(state.get("catalog_urls", {})) if scheduled else {}
    if len(maps) > 1:
        cursor = state.get("map_cursor", 0) if scheduled else 0
        maps = [maps[0], maps[1 + cursor % (len(maps) - 1)]]
        if scheduled:
            state["map_cursor"] = cursor + 1
    budget = 3 if scheduled else 2
    for sitemap in maps:
        for modified, url in _map_rows(get_page(sitemap), "urlset"):
            slug = _article_slug(source, url)
            if not slug or _title_key(slug) not in names:
                continue
            if scheduled:
                # Remember catalog hits from older maps even after this pass has
                # spent its detail budget. A hint alone is never a listing.
                candidates.pop(url, None)
                candidates[url] = modified
            if not budget or seen.get(url) == modified:
                continue
            detail = get_page(url, allow_status={404, 410})
            budget -= 1
            if detail.status_code == 200:
                rows = _article(source, url, detail.text, names, modified)
                yield from rows
                if rows and not scheduled:
                    return
            seen.pop(url, None)
            seen[url] = modified
        if not scheduled and not budget:
            break
    if scheduled:
        state["checked_articles"] = dict(list(seen.items())[-512:])
        state["catalog_urls"] = dict(list(candidates.items())[-512:])


def find_downloads(http: HTTP, source: str, game: dict):
    """On-demand lookup for one catalog game without consuming the scheduled cursor."""
    if source not in _MAPS:
        raise ValueError("Unknown download source")
    get_page, rules = _publisher(http, source)
    names = {_title_key(t) for t in (game["title"], *(game.get("aliases") or [])) if t}
    for url, modified in sorted(
        game.get("catalog_urls", {}).items(), key=lambda row: row[1], reverse=True
    ):
        slug = _article_slug(source, url)
        if slug and _title_key(slug) in names:
            detail = get_page(url, allow_status={404, 410})
            if detail.status_code == 200:
                rows = _article(source, url, detail.text, names, modified)
                if rows:
                    yield from rows
                    return
            break
    index_url = _index_url(source, rules)
    if index_url:
        yield from _sitemap_listings(get_page, source, index_url, [game])
        return
    for post in _posts(source, get_page(_SITES[source].index).text):
        url = post["url"]
        if _article_slug(source, url) and _title_key(post["title"]) in names:
            detail = get_page(url, allow_status={404, 410})
            if detail.status_code == 200:
                yield from _article(source, url, detail.text, names)
            return


def listings(http: HTTP, source: str, state: dict, games=None):
    """Check one public index. Follow at most three new/updated article permalinks."""
    site = _SITES[source]
    get_page, rules = _publisher(http, source)
    if games and source in _MAPS and (index_url := _index_url(source, rules)):
        yield from _sitemap_listings(get_page, source, index_url, games, state)
        return

    index = get_page(site.index, headers=_headers(state))
    pending = dict(state.get("pending", {}))
    if index.status_code != 304:
        posts = list(_posts(source, index.text))
        previous = state.get("seen", {})
        for post in posts:
            key = post["external_id"]
            if previous.get(key) != post:
                pending[key] = post
        state["seen"] = {p["external_id"]: p for p in posts}
        _save_validators(state, index)

    budget = 3
    for key, raw in list(pending.items()):
        post = raw.copy()
        groups = post.pop("groups")
        if (
            source == "par30games"
            and re.fullmatch(r"https://par30games\.net/\d+/[\w-]+-for-pc/", post["url"])
            and rules.can_fetch(post["url"], "GameDeck")
        ):
            if not budget:
                break
            detail = get_page(post["url"], allow_status={404, 410})
            budget -= 1
            if detail.status_code == 200:
                yield from _par30_variants(post, detail.text)
        else:
            for group in groups or [None]:
                yield dict(post, release=group)
        pending.pop(key)
    state["pending"] = dict(list(pending.items())[-60:])
