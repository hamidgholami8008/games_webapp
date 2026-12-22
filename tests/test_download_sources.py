import httpx
import pytest

from app.feeds import find_downloads, listings
from tests.test_feeds import Responses

VGDL = "https://vgdl.ir/"
DOWNLOADHA = "https://www.downloadha.com/"
GAME = {"title": "Squadrons", "aliases": ["Star Wars: Squadrons"]}


def lookup(base, urls, *responses):
    name = "post" if base == VGDL else "game"
    robots = f"User-agent: *\nDisallow: /?s=\nDisallow: /search/\nSitemap: {base}sitemap_index.xml"
    index = f"""
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://unrelated.example/{name}-sitemap1.xml</loc></sitemap>
      <sitemap><loc>{base}{name}-sitemap1.xml</loc></sitemap>
      <sitemap><loc>{base}category-sitemap.xml</loc></sitemap>
    </sitemapindex>"""
    pages = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    for url in urls:
        pages += f"<url><loc>{url}</loc><lastmod>2026-10-19</lastmod></url>"
    return Responses(robots, index, pages + "</urlset>", *responses)


def test_vgdl_verified_pc_page_and_release_sizes():
    url = VGDL + "pc-star-wars-squadrons/"
    detail = f"""
    <link rel="canonical" href="{url}">
    <meta property="og:updated_time" content="2026-12-19T02:15:17+03:30">
    <h1>دانلود بازی Star Wars: Squadrons برای کامپیوتر</h1>
    <div class="irpl-download-legacy-content">
      <p><strong>بازی Star Wars: Squadrons - RUNE حجم: 31.6 گیگابایت</strong></p>
      <p><strong>بازی Star Wars: Squadrons v1.2 - FitGirl Repack حجم: ۲۱٫۶ گیگابایت</strong></p>
      <a href="/part1.zip">part1</a>
    </div>
    <li>32 GB RAM</li>"""
    http = lookup(VGDL, [url], detail)
    results = list(find_downloads(http, "vgdl", GAME))
    assert [(r["release"], r["size"], r["version"]) for r in results] == [
        ("RUNE", "31.6 GB", None),
        ("FitGirl", "21.6 GB", "1.2"),
    ]
    assert all(r["published"] == "2026-12-19" and r["url"] == url for r in results)
    assert [u for u, _ in http.calls] == [
        VGDL + "robots.txt",
        VGDL + "sitemap_index.xml",
        VGDL + "post-sitemap1.xml",
        url,
    ]
    assert all(not kwargs["follow_redirects"] for _, kwargs in http.calls)


def test_downloadha_verified_page_and_scheduled_deduplication():
    url = DOWNLOADHA + "game/pc3-star-wars-squadrons/"
    detail = """
    <article>
        <h1 class="entry-title">دانلود بازی STAR WARS: Squadrons برای کامپیوتر</h1>
        <li class="list-group-item">حجم فایل: 31.6گیگابایت  |  21.6گیگابایت</li>
        <li>40GB</li>
    </article>
    <p class="comment">request FitGirl</p>
    """
    state = {}
    http = lookup(DOWNLOADHA, [url], detail)
    (item,) = listings(http, "downloadha", state, games=[GAME])
    assert item["size"] == "31.6 GB / 21.6 GB"
    assert item["published"] == "2026-10-19"
    assert item["url"] == url
    assert item["release"] is None
    http = lookup(DOWNLOADHA, [url])
    assert not list(listings(http, "downloadha", state, games=[GAME]))
    assert len(http.calls) == 3
    assert list(find_downloads(lookup(DOWNLOADHA, [url], detail), "downloadha", GAME)) == [item]


def test_urls_are_never_generated_or_fetched_from_other_domains():
    http = lookup(
        VGDL,
        [
            "https://other.invalid/star-wars-squadrons/",
            VGDL + "star-wars-squadrons.zip",
            VGDL + "star-wars-squadrons-2/",
            VGDL + "star-wars-squadrons-remake/",
            VGDL + "news/star-wars-squadrons/",
            VGDL + "star-wars-squadrons/?part=2",
            VGDL + "%2fstar-wars-squadrons/",
            VGDL + "star-wars-squadrons/?s=x/",
        ],
    )
    assert not list(find_downloads(http, "vgdl", GAME))
    assert len(http.calls) == 3


def test_scheduled_hints_recheck_older_pages_before_a_manual_index_scan():
    url = VGDL + "pc-star-wars-squadrons/"
    detail = "<h1>دانلود بازی Star Wars: Squadrons برای کامپیوتر</h1>"
    state = {}
    (item,) = listings(lookup(VGDL, [url], detail), "vgdl", state, games=[GAME])
    game = dict(GAME, catalog_urls=state["catalog_urls"])
    http = Responses("User-agent: *\nAllow: /", detail)
    assert list(find_downloads(http, "vgdl", game)) == [item]
    assert [u for u, _ in http.calls] == [VGDL + "robots.txt", url]
    with pytest.raises(PermissionError):
        list(find_downloads(Responses("User-agent: *\nDisallow: /pc-"), "vgdl", game))


@pytest.mark.parametrize(
    "detail",
    [
        "<h1>دانلود بازی Star Wars Squadrons Remastered برای کامپیوتر</h1>",
        "<h1>دانلود بازی Star Wars Squadrons برای اندروید</h1>",
        httpx.Response(404),
    ],
)
def test_unverified_or_distinct_games_never_become_links(detail):
    http = lookup(VGDL, [VGDL + "star-wars-squadrons/"], detail)
    assert not list(find_downloads(http, "vgdl", GAME))


def test_cross_origin_canonical_and_missing_headings_are_errors():
    for detail in [
        '<link rel="canonical" href="https://elsewhere.invalid/"><h1>Title</h1>',
        "<title>Unexpected</title>",
    ]:
        with pytest.raises(ValueError):
            list(
                find_downloads(lookup(VGDL, [VGDL + "star-wars-squadrons/"], detail), "vgdl", GAME)
            )


def test_security_challenges_and_robots_are_not_no_results():
    http = Responses("User-agent: *\nDisallow: /")
    with pytest.raises(PermissionError):
        list(find_downloads(http, "downloadha", GAME))
    assert len(http.calls) == 1
    http = Responses(
        f"User-agent: *\nSitemap: {DOWNLOADHA}sitemap_index.xml",
        "<!DOCTYPE html><html><title>بررسی امنیتی</title></html>",
    )
    with pytest.raises(PermissionError):
        list(find_downloads(http, "downloadha", GAME))
    assert len(http.calls) == 2


@pytest.mark.parametrize(
    ("source", "markup"),
    [
        (
            "vgdl",
            '<article><div class="post_box__title"><a href="/pc-game/"><h2>دانلود بازی Game – voices38 v302256 برای کامپیوتر</h2></a></div></article>',
        ),
        (
            "downloadha",
            '<article><h1 class="entry-title"><a href="/game/pc-game/">دانلود بازی Game برای کامپیوتر</a></h1></article>',
        ),
    ],
)
def test_real_homepage_heading_shapes(source, markup):
    (post,) = listings(Responses("", markup), source, {})
    assert post["title"] == "Game"
