"""Follow the pages of a website, a few at a time."""
from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from fnmatch import fnmatch
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from pagelamp import Reader
from pagelamp.site import canonical, in_scope, sitemap_urls

FILES = (".pdf", ".docx", ".pptx", ".xlsx", ".epub")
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


def crawl_delay(reader: Reader, url: str) -> float:
    """Seconds between requests that the site's robots.txt asks for, 10 at most; 0 when it doesn't."""
    parts = urlsplit(url)
    parser = reader._robots.get(f"{parts.scheme}://{parts.netloc}", (0, None))[1]
    return min(10.0, float(parser.crawl_delay(reader._robots_token) or 0)) if parser else 0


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
        pages = await within(self.reader.read_many(group, **opts), self.deadline)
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
            self.delay = max(self.usual, crawl_delay(self.reader, page.url))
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
