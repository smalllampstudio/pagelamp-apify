"""Follow the pages of a website, a few at a time."""
from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from fnmatch import fnmatch
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from pagelamp import Reader
from pagelamp.core import Page
from pagelamp.site import canonical, in_scope, sitemap_urls

FILES = (".pdf", ".docx", ".pptx", ".xlsx", ".epub")
VIDEO_SITES = ("youtube.com", "youtu.be", "youtube-nocookie.com")
NO_VIDEOS = "YouTube pages are not read here"
BATCH = 8
GRACE = 15  # seconds the last pages may still take after the deadline
_MD_LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(<?([^)\s>]+)")
_TRACKING = re.compile(r"utm_\w+|gclid|fbclid|msclkid|mc_[ce]id", re.I)


def is_file(url: str) -> bool:
    return urlsplit(url).path.lower().endswith(FILES)


def clean(url: str) -> str:
    """The address without its #fragment and without tracking parameters."""
    parts = urlsplit(canonical(url))
    query = parts.query
    if _TRACKING.search(query):
        query = urlencode([(k, v) for k, v in parse_qsl(query, keep_blank_values=True)
                           if not _TRACKING.fullmatch(k)])
    return urlunsplit(parts._replace(query=query))


def same(url: str) -> str:
    """One key for the addresses of one page: /docs/, /docs/index.html and /docs.md."""
    parts = urlsplit(clean(url))
    path = re.sub(r"(/index)?\.md$|/index\.html?$", "", parts.path)
    return canonical(urlunsplit(parts._replace(path=path)))


def links_of(page) -> list[str]:
    """Links on the page. A site that serves its own Markdown has them in the text."""
    found = list(page.links)
    if page.mode == "markdown":
        found += [urljoin(page.url, m) for m in _MD_LINK.findall(page.markdown)]
    return [u for u in found if u.lower().startswith(("http://", "https://"))]


def below(url: str) -> tuple[str, str]:
    """Host and folder of everything below an address: /docs and /docs/ both give /docs/."""
    parts = urlsplit(same(url))
    return parts.netloc, parts.path.rstrip("/") + "/"


class Scope:
    """What to read: the start address and everything below it. When it redirects, also everything
    below the new address. Files may sit in another folder of the site (/assets/guide.pdf).
    Addresses that match a skip pattern are left out."""

    def __init__(self, start: str, final: str = "", files: bool = True, skip: list[str] | tuple = ()) -> None:
        old, new = below(start), below(final or start)
        self.parts = {old, new}
        if old[0].removeprefix("www.") == new[0].removeprefix("www."):
            self.parts.add((new[0], old[1]))
            if old[1] != new[1] and old[1].startswith(new[1]):
                self.parts.discard(new)  # a removed page that leads to the home page is not the whole site
        self.files = files
        self.skip = skip

    def __contains__(self, url: str) -> bool:
        if any(fnmatch(url, pattern) for pattern in self.skip):
            return False
        if is_file(url):
            return self.files and urlsplit(url).netloc.lower() in {host for host, _ in self.parts}
        return any(in_scope(same(url), part) for part in self.parts)


async def crawl_delay(reader: Reader, url: str) -> float:
    """Seconds between requests that the site's robots.txt asks for, 10 at most; 0 when it doesn't.
    PageLamp itself keeps only the rules about what may be read, so the file is read once more."""
    parts = urlsplit(url)
    try:
        answer, body = await reader._download(f"{parts.scheme}://{parts.netloc}/robots.txt", 10,
                                              max_bytes=512_000, retry=False)
        if answer.status_code >= 400:
            return 0
        rules = RobotFileParser()
        rules.parse(body.decode("utf-8", "replace").lstrip("\ufeff").splitlines())
        return min(10.0, float(rules.crawl_delay(reader._robots_token) or 0))
    except Exception:  # not there, not readable or written wrongly: the site asks for nothing
        return 0


def is_video_site(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == site or host.endswith("." + site) for site in VIDEO_SITES)


async def read_all(reader: Reader, urls: list[str], **opts) -> list[Page]:
    """The pages of these addresses. YouTube is left out: its terms do not allow it for a hosted service."""
    async def files() -> list[Page]:  # one after another: a PDF of 3,000 pages takes over 1 GB of memory
        return [await reader.read(u, **opts) for u in urls if kind(u) == "file"]

    def kind(url: str) -> str:
        return "video" if is_video_site(url) else "file" if is_file(url) or "/pdf/" in urlsplit(url).path else "page"

    pages, papers = await asyncio.gather(
        reader.read_many([u for u in urls if kind(u) == "page"], **opts), files())
    of = {"page": iter(pages), "file": iter(papers)}
    found = [Page(url=u, ok=False, error=NO_VIDEOS) if is_video_site(u) else next(of[kind(u)]) for u in urls]
    return [Page(url=p.url, ok=False, error=NO_VIDEOS) if p.ok and is_video_site(p.url) else p for p in found]


async def within(work, deadline: float | None):
    """The result of the work, or None when the time is up."""
    left = deadline - time.monotonic() if deadline else None
    if left is not None and left <= 0:
        work.close()
        return None
    try:
        return await asyncio.wait_for(work, left + GRACE if deadline else None)
    except TimeoutError:
        return None


class Crawl:
    """One start address. step() reads the next few pages, nearest first, and after them the pages
    of the sitemap that no link led to. `finished` is True when nothing is left to read."""

    def __init__(self, reader: Reader, start: str, *, files: bool = True, skip: list[str] | tuple = (),
                 sitemap: bool = True, deadline: float | None = None) -> None:
        self.reader, self.start, self.files, self.skip, self.deadline = reader, start, files, skip, deadline
        self.sitemap = sitemap
        self.usual = self.delay = reader.settings.per_host_delay
        self.queue = deque([start])
        self.seen = {same(start)}
        self.kept: set[str] = set()  # where the pages really were, after redirects
        self.scope: Scope | None = None
        self.finished = self.out_of_time = False

    def _add(self, urls) -> None:
        for url in urls:
            url = clean(url)
            if same(url) not in self.seen and url in self.scope:
                self.seen.add(same(url))
                self.queue.append(url)

    async def step(self, most: int, **opts) -> list:
        """Read up to `most` pages. Pages that led outside the section are left out."""
        first = self.scope is None
        group = [self.queue.popleft() for _ in range(min(1 if first else BATCH, most, len(self.queue)))]
        self.reader.settings.per_host_delay = self.delay
        pages = await within(read_all(self.reader, group, **opts), self.deadline)
        if pages is None:
            self.finished = self.out_of_time = True
            return []
        if first:
            page = pages[0]
            # Nothing to follow from a file, or from one entry such as /item?id=1: the addresses of
            # all other entries look the same.
            if is_file(page.url) or urlsplit(clean(group[0])).query:
                self.finished = True
                return pages
            # A folder without a page of its own can still have pages below it in the sitemap.
            self.start = page.url
            self.scope = Scope(group[0], page.url, self.files, self.skip)
            self.delay = max(self.usual, await crawl_delay(self.reader, page.url))
        found = []
        for page in pages:
            key = same(page.url)
            if key in self.kept or not (first or page.url in self.scope):
                continue  # a second address of a page we have, or a redirect to somewhere else
            self.kept.add(key)
            self.seen.add(key)
            self._add(links_of(page))
            found.append(page)
        if not self.queue and self.sitemap:
            self.sitemap = False
            listed = await within(sitemap_urls(self.reader, self.start), self.deadline)
            self.out_of_time = listed is None
            self._add(listed or [])
        self.finished = not self.queue
        return found
