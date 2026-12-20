"""Apify Actor: read pages or a whole docs site with PageLamp; charge per page read."""
from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

from apify import Actor
from pagelamp import Reader, Settings

from .site import build_llms_full_txt, build_llms_txt, canonical, in_scope, scope_of

EVENT = "page-read"  # plain request, $1 per 1,000
BROWSER_EVENT = "page-read-browser"  # needed headless Chromium, $2 per 1,000
BATCH = 3


def _item(page) -> dict:
    d = page.to_dict()
    d.pop("links", None)
    return d


async def _push(page) -> bool:
    """Store one page. Charge only for pages that were read. False = budget used up."""
    if not page.ok:
        await Actor.push_data(_item(page))
        return True
    event = BROWSER_EVENT if page.mode == "browser" else EVENT
    result = await Actor.push_data(_item(page), charged_event_name=event)
    return not (result and result.event_charge_limit_reached)


async def read_list(reader: Reader, urls: list[str], opts: dict) -> None:
    for i in range(0, len(urls), BATCH):
        pages = await reader.read_many(urls[i:i + BATCH], **opts)
        for page in pages:
            if not await _push(page):
                Actor.log.info("Spending limit reached, stopping.")
                return


async def read_site(reader: Reader, start: str, max_pages: int, opts: dict) -> None:
    scope = scope_of(start)
    queue = [canonical(start)]
    seen = set(queue)
    done: list[dict] = []
    stop = False
    while queue and len(done) < max_pages and not stop:
        batch, queue = queue[:BATCH], queue[BATCH:]
        batch = batch[: max_pages - len(done)]
        for page in await reader.read_many(batch, **opts):
            for link in page.links:
                c = canonical(link)
                if c not in seen and in_scope(c, scope):
                    seen.add(c)
                    queue.append(c)
            if not await _push(page):
                stop = True
            if page.ok:
                done.append({"url": page.url, "title": page.title, "markdown": page.markdown})
            if stop or len(done) >= max_pages:
                break
    name = (done[0]["title"] if done else "") or urlsplit(start).netloc
    await Actor.set_value("llms.txt", build_llms_txt(name, start, done), content_type="text/plain")
    await Actor.set_value("llms-full.txt", build_llms_full_txt(name, done), content_type="text/plain")
    Actor.log.info(f"Read {len(done)} pages. llms.txt and llms-full.txt are in the key-value store.")


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        urls = [u.strip() for u in inp.get("urls", []) if isinstance(u, str) and u.strip()]
        if not urls:
            await Actor.fail(status_message="Add at least one URL.")
            return
        opts = {"raw": bool(inp.get("fullPage")), "max_chars": int(inp.get("maxCharsPerPage") or 0) or None}
        async with Reader(Settings(per_host_delay=0.5, allow_private_hosts=False)) as reader:
            if inp.get("site"):
                await read_site(reader, urls[0], int(inp.get("maxPages") or 50), opts)
            else:
                await read_list(reader, urls, opts)


if __name__ == "__main__":
    asyncio.run(main())
