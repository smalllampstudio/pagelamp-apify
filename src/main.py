"""Apify Actor: read a website, or a list of pages and files, as Markdown with PageLamp."""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from apify import Actor
from apify.request_loaders import ApifyRequestList
from pagelamp import Reader, Settings
from pagelamp.site import build_llms_full_txt, build_llms_txt

from .crawl import Crawl, read_all, same, within

EVENT = "page-read"  # one page or file, whatever it took to read it
MAX_ITEM = 8_000_000  # Apify refuses a dataset item over 9 MB
MAX_FULL = 50_000_000  # characters in llms-full.txt
SPARE = 40  # seconds kept back to save the results before the run's time limit

# Added to the last status message when there is more to say than the number of pages.
COST = " Stopped at the cost limit you set."
TIME = " Stopped before the run's time limit; raise Timeout to read more."
LIMIT = " Stopped at {} pages; raise Most pages to read more."
FAILING = " Stopped because most addresses could not be read."
ONE = " Nothing below this address was found. To read a whole section, start at its folder."


# What PageLamp tells the people who run it on their own computer. Nobody can do that here.
_AT_HOME = re.compile(
    r"; (?:run `pagelamp setup|you can save it in your browser|add --user-agent|start PageLamp with).*?(?=; |$)"
    r"|, run `pagelamp setup` once and read it again| \((?:run `pagelamp setup|use --allow-private)[^)]*\)"
    r"|(?<=expect some wrong letters)\. If it is nonsense.*?(?=; |$)", re.S)


async def start_urls(inp: dict) -> list[str]:
    """Addresses from startUrls: text, {"url": …}, or {"requestsFromUrl": …} for a file with addresses."""
    given = inp.get("startUrls") or []
    found = []
    for item in [given] if isinstance(given, (str, dict)) else given:
        if isinstance(item, dict) and item.get("requestsFromUrl"):
            requests = await ApifyRequestList.open(request_list_sources_input=[item])
            while request := await requests.fetch_next_request():
                found.append(request.url)
        else:
            found.append(item.get("url") if isinstance(item, dict) else item)
    found = [u.strip() for u in found if isinstance(u, str) and u.strip()]
    return list(dict.fromkeys(u if "://" in u else "https://" + u for u in found))


def as_item(page, most: int | None = None) -> dict:
    """One dataset row. The text is cut here and not while reading: a cut page would lose its links."""
    d = page.to_dict()
    for key in ("links", "start", "next_start", "total_chars", "truncated"):
        d.pop(key, None)
    text = d["markdown"] if d["ok"] else ""  # the body of an error page is not content
    cut = text[:most] if most else text
    if len(cut.encode()) > MAX_ITEM:
        cut = cut.encode()[:MAX_ITEM].decode("utf-8", "ignore")
    if len(cut) < len(text):
        d["note"] = "; ".join(filter(None, [d["note"], f"cut at {len(cut):,} of {len(text):,} characters"]))
    d["markdown"], d["chars"] = cut, len(cut)
    for key in ("note", "error"):
        if d.get(key):
            d[key] = _AT_HOME.sub("", d[key])
    return d


def seconds_left(timeout_at: datetime | None) -> float | None:
    if timeout_at is None:
        return None
    if timeout_at.tzinfo is None:
        timeout_at = timeout_at.replace(tzinfo=timezone.utc)
    return (timeout_at - datetime.now(timezone.utc)).total_seconds()


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        urls = await start_urls(inp)
        if not urls:
            await Actor.fail(status_message="Start URLs has no address that can be used. Add at least one.")
            return
        follow = bool(inp.get("followLinks", True))
        max_pages = int(inp.get("maxPages") or 50)
        max_chars = int(inp.get("maxCharsPerPage") or 0) or None
        skip = [g.get("glob", "") if isinstance(g, dict) else str(g) for g in inp.get("excludeUrlGlobs") or []]
        opts = {"raw": bool(inp.get("fullPage"))}
        left = seconds_left(Actor.configuration.timeout_at)
        deadline = time.monotonic() + max(5, left - SPARE) if left is not None else None

        done: list = []
        failed: list = []
        have: set[str] = set()
        note = ""

        async def keep(pages) -> bool:
            """Store pages, each one once. Only pages that were read are charged. False = stop."""
            for page in pages:
                if same(page.url) in have:
                    continue
                have.add(same(page.url))
                if not page.ok:
                    failed.append(page)
                    await Actor.push_data(as_item(page))
                    continue
                item = as_item(page, max_chars)
                page.markdown = item["markdown"]  # llms-full.txt gets the same text as the dataset
                result = await Actor.push_data(item, charged_event_name=EVENT)
                done.append(page)
                if len(done) % 10 == 0:
                    await Actor.set_status_message(f"{len(done)} pages read")
                if result and result.event_charge_limit_reached:
                    return False
            return True

        settings = Settings(per_host_delay=0.25, max_concurrent=8, allow_private_hosts=False)
        async with Reader(settings) as reader:
            if follow:
                # Several start addresses take turns, so that the first one cannot use up all pages.
                crawls = [Crawl(reader, url, files=bool(inp.get("readFiles", True)), skip=skip,
                                deadline=deadline) for url in urls]
                while crawls and not note:
                    for crawl in list(crawls):
                        room = max_pages - len(done)
                        if room <= 0:
                            note = LIMIT.format(max_pages)
                        elif len(failed) > 2 * max_pages + 20:
                            note = FAILING
                        elif not await keep(await crawl.step(room, **opts)):
                            note = COST
                        elif crawl.out_of_time:
                            note = TIME
                        if note:
                            break
                        if crawl.finished:
                            crawls.remove(crawl)
            else:
                for i in range(0, len(urls), 8):
                    pages = await within(read_all(reader, urls[i:i + 8], **opts), deadline)
                    if pages is None:
                        note = TIME
                    elif not await keep(pages):
                        note = COST
                    if note:
                        break
        if (follow and not note and len(done) == len(urls) == 1 and not failed
                and done[0].mode in ("http", "browser", "markdown") and urlsplit(urls[0]).path.strip("/")):
            note = ONE
        elif not done and failed:
            note = f" {as_item(failed[0])['error']}."

        if follow and done:
            name = done[0].site_name or done[0].title or urlsplit(urls[0]).netloc
            await Actor.set_value("llms.txt", build_llms_txt(name, urls[0], done), content_type="text/plain")
            full = build_llms_full_txt(name, done)
            if len(full) <= MAX_FULL:
                await Actor.set_value("llms-full.txt", full, content_type="text/plain")
            else:
                Actor.log.warning(f"llms-full.txt left out: {len(full):,} characters is too long for one file. "
                                  "The dataset has every page.")
        await Actor.set_status_message(
            f"{len(done)} pages read, {len(failed)} could not be read (not charged).{note}", is_terminal=True)


if __name__ == "__main__":
    asyncio.run(main())
