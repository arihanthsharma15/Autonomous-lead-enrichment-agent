"""Headless browser fetching with robots.txt, retries and bot-block detection."""
import asyncio
import logging
import re
from urllib.robotparser import RobotFileParser

from playwright.async_api import BrowserContext, Error as PlaywrightError
from playwright.async_api import Page as PlaywrightPage

from .navigator import next_urls
from .preprocess import Page, parse, pick_subpages
from .schemas import Usage

log = logging.getLogger(__name__)
BLOCK_MARKERS = ("just a moment", "attention required", "verify you are human", "access denied")
FALLBACK_PATHS = ("/about", "/company", "/team", "/contact", "/pricing")


class FetchError(Exception):
    pass


async def load_robots(ctx: BrowserContext, domain: str) -> RobotFileParser:
    robots = RobotFileParser()
    lines: list[str] = []
    try:
        response = await ctx.request.get(f"https://{domain}/robots.txt", timeout=10_000)
        if response.ok:
            lines = (await response.text()).splitlines()
    except PlaywrightError:
        pass
    robots.parse(lines)
    return robots


async def expand(page: PlaywrightPage, max_clicks: int = 3) -> None:
    """Trigger lazy loading and click 'load more' style buttons a few times."""
    button = page.get_by_role("button", name=re.compile(r"^(load|show|see|view) more", re.I)).first
    try:
        for _ in range(8):
            await page.mouse.wheel(0, 2000)
            await page.wait_for_timeout(250)
        for _ in range(max_clicks):
            if not await button.is_visible():
                break
            await button.click(timeout=3_000)
            await page.wait_for_timeout(1_000)
    except PlaywrightError:
        pass  # best effort: keep whatever has already rendered


async def fetch(ctx: BrowserContext, url: str, retries: int = 1) -> Page:
    for attempt in range(retries + 1):
        page = await ctx.new_page()
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=25_000)
            try:  # let client-side rendering finish; some sites never go idle
                await page.wait_for_load_state("networkidle", timeout=6_000)
            except PlaywrightError:
                pass
            status = response.status if response else 0
            title = (await page.title()).lower()
            if status in (403, 429, 503) or any(m in title for m in BLOCK_MARKERS):
                raise FetchError(f"blocked (HTTP {status})")
            if status >= 400:
                raise FetchError(f"HTTP {status}")
            await expand(page)
            return parse(page.url, await page.content())
        except (PlaywrightError, FetchError) as exc:
            if attempt == retries or str(exc) == "HTTP 404":
                raise FetchError(str(exc).splitlines()[0]) from exc
            await asyncio.sleep(2 * (attempt + 1))
        finally:
            await page.close()
    raise FetchError("unreachable")


async def crawl(ctx: BrowserContext, domain: str, usage: Usage, errors: list[str]) -> list[Page]:
    robots = await load_robots(ctx, domain)
    pages: list[Page] = []
    tried: set[str] = set()

    async def visit(url: str) -> None:
        tried.add(url.rstrip("/"))
        if not robots.can_fetch("*", url):
            errors.append(f"{url}: disallowed by robots.txt")
            return
        try:
            page = await fetch(ctx, url)
            if page.url.rstrip("/") not in {p.url.rstrip("/") for p in pages}:
                pages.append(page)
                tried.add(page.url.rstrip("/"))
        except FetchError as exc:
            errors.append(f"{url}: {exc}")
        await asyncio.sleep(1)  # be polite

    await visit(f"https://{domain}/")
    links = pages[0].links if pages else []
    # Rules guarantee the obvious pages; the LLM then explores further in two rounds
    for url in pick_subpages(domain, links, limit=3) or [f"https://{domain}{p}" for p in FALLBACK_PATHS]:
        await visit(url)
    for _ in range(2):
        chosen = await next_urls(domain, pages, tried, usage, errors)
        if not chosen:
            break
        for url in chosen:
            await visit(url)
    log.info("%s: scraped %d pages", domain, len(pages))
    return pages
