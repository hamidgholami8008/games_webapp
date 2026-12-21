from collections import deque

import httpx
import pytest

from app.feeds import LISTINGS, NEWS, listings, news


class Responses:
    def __init__(self, *items):
        self.items = deque(items)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        item = self.items.popleft()
        return httpx.Response(200, text=item) if isinstance(item, str) else item


def test_feed_source_metadata_conditional_and_duplicate_handling():
    xml = """
        <rss version="2.0" xmlns:slash="http://purl.org/rss/1.0/modules/slash/">
        <channel>
            <title>Feed</title>
            <item>
                <guid isPermaLink="false">article1</guid>
                <title>Game &amp; sequel</title>
                <link>https://www.gematsu.com/story?utm_source=feed</link>
                <pubDate>Mon, 21 Dec 2026 15:10:58 +0330</pubDate>
                <description><![CDATA[<img src="https://img.example/bg.jpg"><b>Summary</b>]]></description>
                <slash:comments>13</slash:comments>
            </item>
            <item><title>Repeat</title><link>https://www.gematsu.com/story#reviews</link></item>
            <item><title>Invalid</title><link>javascript:alert()</link></item>
        </channel></rss>"""
    http = Responses(httpx.Response(200, text=xml, headers={"etag": '"1"'}), httpx.Response(304))
    state = {}
    (item,) = news(http, "gematsu", state)
    assert item["url"] == "https://www.gematsu.com/story"
    assert item["external_id"] == "article1"
    assert item["title"] == "Game & sequel"
    assert item["summary"] == "Summary"
    assert item["published"] == "2026-12-21T11:40:58+00:00"
    assert item["image"] == "https://img.example/bg.jpg"
    assert 0 < item["popularity"] < 100
    assert not list(news(http, "gematsu", state))
    assert http.calls[-1][1]["headers"] == {"If-None-Match": '"1"'}


@pytest.mark.parametrize("source", NEWS)
def test_feed_challenge_not_mistaken_for_empty_success(source):
    state = {}
    with pytest.raises(ValueError):
        list(news(Responses("<html>challenge</html>"), source, state))
    assert not state


def test_unconditional_feed_only_emits_changed_stories():
    xml = """<rss version="2.0"><channel>
    <item><title>A</title><link>https://example.test/a</link></item>
    <item><title>B</title><link>https://example.test/b</link></item>
    </channel></rss>"""
    http = Responses(xml, xml, xml.replace(">A<", ">Correction<"))
    state = {}
    assert len(list(news(http, "ign", state))) == 2
    assert not list(news(http, "ign", state))
    (item,) = news(http, "ign", state)
    assert item["title"] == "Correction"


@pytest.mark.parametrize("source", LISTINGS)
def test_robots_and_security_challenges_stop_crawler(source):
    http = Responses("User-agent: *\nDisallow: /")
    with pytest.raises(PermissionError):
        list(listings(http, source, {}))
    assert len(http.calls) == 1
    assert http.calls[0][0].endswith("/robots.txt")
    http = Responses("", "<title>بررسی امنیتی</title>")
    with pytest.raises(PermissionError):
        list(listings(http, source, {}))
    assert len(http.calls) == 2


@pytest.mark.parametrize("source", ["vgdl", "downloadha"])
def test_listing_metadata_only_for_pc_posts(source):
    markup = """
    <article>
        <h2><a href="/news/rune/">دانلود بازی Rune 2 Remastered برای کامپیوتر</a></h2>
        <strong>نسخه FitGirl v2.4.0 حجم ۲٫۴ گیگابایت</strong>
        <time datetime="2026-10-28T00:00:00Z"></time>
        <a href="/part1.zip">part1</a>
    </article>
    <article><h2><a href="/phone/">دانلود بازی Title برای اندروید</a></h2></article>
    <article><h2><a href="https://other.example/">دانلود بازی Title برای کامپیوتر</a></h2></article>
    <article><h2><a href="/part1.zip">دانلود بازی Title برای کامپیوتر</a></h2></article>
    """
    http = Responses("", markup)
    (item,) = listings(http, source, {})
    assert item["source"] == source
    assert item["title"] == "Rune 2 Remastered"
    assert item["release"] == "FitGirl"
    assert item["size"] == "2.4 GB"
    assert item["published"] == "2026-10-28"
    assert item["version"] == "2.4.0"
    assert len(http.calls) == 2


def test_p30day_variants_jalali_and_incremental_updates():
    markup = """
    <section class="starPosts">
        <li><a href="/game-pc-321.html">
            دانلود بازی 007First Light – Deluxe Edition کامپیوتر</a></li>
    </section>
    <article class="modernPreview">
        <figure><h2><a href="/game-pc-321.html">
            دانلود بازی 007First Light – Deluxe Edition کامپیوتر + آپدیت v1.4.1</a></h2>
        <p title="آپدیت">نسخه ElAmigos & Fitgirl</p></figure>
        <dfn class="icon-calendar"><dd>۱۴۰۵/۰۹/۳۰</dd></dfn>
    </article>"""
    state = {}
    http = Responses("", markup, "", markup, "", markup.replace("v1.4.1", "v1.4.2"))
    groups = list(listings(http, "p30day", state))
    assert [g["release"] for g in groups] == ["ElAmigos", "Fitgirl"]
    for row in groups:
        assert row["external_id"] == "321"
        assert row["title"] == "007 First Light"
        assert row["edition"] == "Deluxe Edition"
        assert row["version"] == "1.4.1"
        assert row["published"] == "2026-12-21"
    assert not list(listings(http, "p30day", state))
    assert all(g["version"] == "1.4.2" for g in listings(http, "p30day", state))


def test_par30_detail_budget_pending_work_and_distinct_sizes():
    markup = "".join(
        f'<article class="post"><h2><a href="/{i}/download-title-for-pc/">'
        "دانلود بازی Title برای PC</a></h2>"
        "<span>دوشنبه 30 آذر 1405</span><li>حجم : ۲۴ گیگابایت</li></article>"
        for i in range(4)
    )
    detail = """
    <meta property="article:published_time" content="2026-12-21T00:00:00Z">
    <meta property="article:modified_time" content="2026-12-22T00:00:00Z">
    <div class="single dw-game-single">
        <p><strong>نسخه FitGirl (Deluxe Edition v302256.17280) اضافه شد</strong></p>
        <a><i class="icon-download-to-folder"></i> نسخه FitGirl
            <span>حجم فایل ها : 118.13 گیگابایت</span></a>
        <a><i class="icon-download-to-folder"></i> نسخه DODI
            <span>حجم فایل ها : 143.35 گیگابایت</span></a>
        <a href="/part.zip">حجم فایل ۲ گیگابایت</a>
    </div>"""
    state = {}
    http = Responses("", markup, detail, detail, detail, "", httpx.Response(304), detail)
    items = list(listings(http, "par30games", state))
    assert len(items) == 6
    first, second = items[:2]
    assert first["external_id"] == second["external_id"] == "0"
    assert first["published"] == "2026-12-22"
    assert (first["release"], first["version"], first["size"]) == (
        "FitGirl",
        "302256.17280",
        "118.13 GB",
    )
    assert (second["release"], second["version"], second["size"]) == ("DODI", None, "143.35 GB")
    assert len(list(listings(http, "par30games", state))) == 2
    assert not state["pending"]
    assert all(not kwargs["follow_redirects"] and ".zip" not in url for url, kwargs in http.calls)


def test_disallowed_permalink_uses_public_preview():
    markup = """
    <article class="post">
        <h2><a href="/42/download-title-for-pc/">دانلود بازی Title برای PC</a></h2>
        <span>دوشنبه 30 آذر 1405</span><li>حجم : ۲۴ گیگابایت</li>
    </article>"""
    http = Responses("User-agent: *\nDisallow: /*/download*", markup)
    (item,) = listings(http, "par30games", {})
    assert item["published"] == "2026-12-21"
    assert item["size"] == "24 GB"
    assert len(http.calls) == 2
