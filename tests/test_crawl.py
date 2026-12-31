import asyncio
import time

import pytest
from aiohttp import web
from pagelamp import Reader, Settings
from pagelamp.core import Page

from src.crawl import NO_VIDEOS, Crawl, Scope, is_video_site, links_of, read_all, same
from src.main import as_item, seconds_left, start_urls

WORDS = "This paragraph is long enough to be the text of the page, and says so in plain words. " * 4


def html(title, *links):
    items = "".join(f'<li><a href="{u}">{u}</a></li>' for u in links)
    return web.Response(content_type="text/html", text=(
        f"<html><head><title>{title}</title></head><body><main><h1>{title}</h1><p>{WORDS}</p>"
        f"<ul>{items}</ul></main></body></html>"))


@pytest.fixture
async def site():
    """docs/ links to a, b and a file; b redirects to a; c is only in the sitemap; /blog is outside."""
    base = {}

    async def page(request):
        p = request.path
        if p in ("/docs/", "/docs"):
            return html("Start", "/docs/a", "/docs/b", "/blog/x", "/files/guide.txt", "/files/data.pdf")
        if p == "/docs/b":
            raise web.HTTPFound(base.get("b", "/docs/a"))
        if p == "/list.txt" and base.get("list"):
            return web.Response(text=base["list"])
        if p in ("/docs/a", "/docs/c", "/blog/x"):
            return html(p, "/docs/")
        if p == "/old/":
            raise web.HTTPFound("/docs/")
        if p == "/robots.txt" and base.get("wrong"):
            return web.Response(text="User-agent: *\nDisallow: //[lang]/\n")
        if p == "/robots.txt" and base.get("delay"):
            return web.Response(text=f"User-agent: *\nCrawl-delay: {base['delay']}\n")
        if p == "/sitemap.xml" and base.get("folder"):
            return web.Response(content_type="application/xml", text=(
                f"<urlset><url><loc>{base['url']}/docs/a</loc></url>"
                f"<url><loc>{base['url']}/guide/x</loc></url></urlset>"))
        if p == "/guide/x":
            return html(p)
        if p == "/sitemap.xml":
            return web.Response(content_type="application/xml", text=(
                f"<urlset><url><loc>{base['url']}/docs/c</loc></url>"
                f"<url><loc>{base['url']}/blog/x</loc></url></urlset>"))
        raise web.HTTPNotFound()

    app = web.Application()
    app.router.add_get("/{p:.*}", page)
    runner = web.AppRunner(app)
    await runner.setup()
    server = web.TCPSite(runner, "127.0.0.1", 0)
    await server.start()
    base["url"] = "http://127.0.0.1:%d" % server._server.sockets[0].getsockname()[1]
    site.base = base
    yield base["url"]
    await runner.cleanup()


async def run(start, **kw):
    got = []
    async with Reader(Settings(per_host_delay=0, allow_private_hosts=True)) as reader:
        crawl = Crawl(reader, start, **kw)
        while not crawl.finished:
            got += await crawl.step(50)
    return (crawl, sorted(p.url.split("/", 3)[3] for p in got if p.ok),
            [p.url.split("/", 3)[3] for p in got if not p.ok])


async def test_stays_in_the_folder_and_reads_each_page_once(site):
    _, ok, bad = await run(site + "/docs/")
    assert ok == ["docs/", "docs/a", "docs/c"]  # c comes from the sitemap
    assert bad == ["files/data.pdf"]  # a 404 here; the file was tried although it is outside docs/


async def test_the_folder_works_without_its_slash(site):
    assert (await run(site + "/docs"))[1] == ["docs", "docs/a", "docs/c"]


async def test_files_can_be_left_out(site):
    assert (await run(site + "/docs/", files=False))[2] == []


async def test_a_start_address_that_moved_is_followed(site):
    assert (await run(site + "/old/"))[1] == ["docs/", "docs/a", "docs/c"]


async def test_a_start_address_that_fails_reads_nothing_else(site):
    assert (await run(site + "/docs/nope"))[1:] == ([], ["docs/nope"])


async def test_a_folder_without_a_page_of_its_own(site):
    globals()["site"].base["folder"] = True
    assert (await run(site + "/guide/"))[1:] == (["guide/x"], ["guide/"])


async def test_one_article_stays_one_article(site):
    assert (await run(site + "/docs/a"))[1] == ["docs/a"]


async def test_an_address_with_a_query_is_one_page(site):
    assert (await run(site + "/docs/?id=1"))[1] == ["docs/?id=1"]
    assert (await run(site + "/docs/?utm_source=mail"))[1][1:] == ["docs/a", "docs/c"]


async def test_links_that_lead_outside_are_left_out(site):
    globals()["site"].base["b"] = "/blog/x"
    assert (await run(site + "/docs/"))[1] == ["docs/", "docs/a", "docs/c"]


async def test_time_is_up(site):
    crawl, ok, _ = await run(site + "/docs/", deadline=0.001)
    assert crawl.out_of_time and not ok


async def test_the_pace_robots_txt_asks_for_is_kept(site):
    globals()["site"].base["delay"] = 1
    started = time.monotonic()
    assert len((await run(site + "/docs/", files=False))[1]) == 3
    assert time.monotonic() - started > 2


async def test_a_robots_txt_with_a_mistake_stops_nothing(site):
    globals()["site"].base["wrong"] = True
    assert (await run(site + "/docs/"))[1] == ["docs/", "docs/a", "docs/c"]


async def test_files_are_read_one_at_a_time_and_stay_in_order():
    class Fake:
        now = most = 0

        async def read(self, url, **_):
            self.now += 1
            self.most = max(self.most, self.now)
            await asyncio.sleep(0.01)
            self.now -= 1
            return Page(url=url, ok=True)

        async def read_many(self, urls, **_):
            return [Page(url=u, ok=True) for u in urls]

    urls = ["https://x.com/a.pdf", "https://x.com/b", "https://x.com/pdf/1706", "https://x.com/c.docx", "https://x.com/d"]
    reader = Fake()
    assert [p.url for p in await read_all(reader, urls)] == urls and reader.most == 1


def test_scope():
    s = Scope("https://x.com/docs/")
    assert "https://x.com/docs/a.md" in s and "https://x.com/assets/a.pdf" in s and "https://x.com/docs" in s
    assert "https://x.com/blog" not in s and "https://x.com/docs-old/" not in s and "https://y.com/docs/a.pdf" not in s
    other = Scope("https://docs.x.com/", "https://x.com/docs")
    assert "https://x.com/docs/a" in other and "https://x.com/pricing" not in other
    assert "https://x.com/pricing" not in Scope("https://x.com/docs/removed", "https://x.com/")
    assert "https://x.com/pricing" in Scope("https://x.com/", "https://x.com/en")
    moved = Scope("https://x.com/docs?utm_source=a", "https://www.x.com/docs/intro")
    assert "https://www.x.com/docs/other" in moved and "https://www.x.com/" not in moved


def test_one_key_for_one_page():
    assert len({same(u) for u in ("https://x.com/docs/", "https://x.com/docs", "https://x.com/docs.md",
                                  "https://x.com/docs/index.html", "https://x.com/docs/index.md#a")}) == 1
    assert same("https://x.com/") == same("https://x.com/index.html")
    assert same("https://x.com/a?p=1&utm_source=x&gclid=2") == same("https://x.com/a?p=1")
    assert same("https://x.com/a?p=1") != same("https://x.com/a?p=2")


def test_skip_patterns():
    s = Scope("https://x.com/docs/", skip=["https://x.com/docs/old/*", "*.pdf"])
    assert "https://x.com/docs/new" in s
    assert "https://x.com/docs/old/a" not in s and "https://x.com/b.pdf" not in s


def test_markdown_pages_have_links():
    class P:
        links, mode, url = [], "markdown", "https://x.com/docs/"
        markdown = "[a](a.md) ![no](pic.png) [b](https://x.com/docs/b \"title\") [mail](mailto:x@x.com)"

    assert links_of(P) == ["https://x.com/docs/a.md", "https://x.com/docs/b"]


async def test_input():
    assert await start_urls({"startUrls": [{"url": " x.com "}, "https://y.com", {"url": "x.com"}, {}, None]}) == [
        "https://x.com", "https://y.com"]
    assert await start_urls({"startUrls": "y.com"}) == ["https://y.com"]
    assert await start_urls({}) == []


async def test_a_file_with_addresses(site):
    globals()["site"].base["list"] = "https://x.com/a\nhttps://x.com/b\n"
    assert await start_urls({"startUrls": [{"requestsFromUrl": site + "/list.txt"}]}) == [
        "https://x.com/a", "https://x.com/b"]


def test_rows():
    page = Page(url="u", ok=True, markdown="é" * 5_000_000)
    assert len(as_item(page)["markdown"]) == 4_000_000 and "of 5,000,000" in as_item(page)["note"]
    assert as_item(page, 10)["chars"] == 10
    assert as_item(Page(url="u", ok=False, markdown="<html>", chars=6, error="HTTP 404"))["markdown"] == ""


def test_seconds_left():
    from datetime import datetime, timedelta, timezone
    assert seconds_left(None) is None
    assert 50 < seconds_left(datetime.now(timezone.utc) + timedelta(seconds=60)) <= 60


def test_no_advice_for_the_command_line():
    """Whatever PageLamp says about `pagelamp setup` or its options helps nobody on Apify."""
    import inspect
    import re

    from pagelamp import browser, core, pdf
    said = [core.ROBOTS_ERROR, core.COOKIES_FIRST, core.FAKE_IP_ERROR, pdf.SCANNED, browser.NO_BROWSER,
            core.PRIVATE_ERROR + " (use --allow-private for your own machine)",
            core.NO_CONTENT + "; run `pagelamp setup` once and read it again with the headless browser",
            "if something is missing, run `pagelamp setup` once and read it again",
            "the site asks automated readers to say who they are; add --user-agent \"Your Name you@example.com\"",
            "only the first 10,000 of 12,000 pages were read; a picture fills this page. If that is a scan, its "
            "text is missing here; run `pagelamp setup --ocr` once to read it"]
    for text in said:
        for page in (Page(url="u", ok=False, error=text), Page(url="u", ok=True, markdown="x", note=text)):
            row = as_item(page)
            left = row["error"] or row["note"]
            assert len(left) > 20 and not re.search(r"pagelamp |--|`|PAGELAMP", left), left
    assert "the site asks automated readers to say who they are; " in inspect.getsource(core)  # still said this way


async def test_youtube_is_not_read(site):
    async with Reader(Settings(per_host_delay=0, allow_private_hosts=True)) as reader:
        videos = ["https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ"]
        pages = await read_all(reader, [videos[0], site + "/docs/a", videos[1]])
        assert [p.ok for p in pages] == [False, True, False] and pages[0].error == NO_VIDEOS
    assert is_video_site("https://m.youtube.com/@x") and not is_video_site("https://notyoutube.com/")


def test_the_note_of_a_cut_page_is_kept():
    assert as_item(Page(url="u", ok=True, markdown="abcdef", note="a word"), 3)["note"] == "a word; cut at 3 of 6 characters"
