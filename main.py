"""CLI: python main.py postman.com supabase.com vapi.ai"""
import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from playwright.async_api import Browser, async_playwright

from agent.crawler import crawl
from agent.llm import extract, ground
from agent.preprocess import build_context
from agent.schemas import Result
from agent.search import fill_linkedin, find_founders, verify_people

log = logging.getLogger("lead-agent")
DEFAULT_DOMAINS = ["postman.com", "supabase.com", "vapi.ai"]


def normalise(raw: str) -> str:
    host = urlsplit(raw if "//" in raw else f"//{raw}").netloc.lower()
    return host.removeprefix("www.")


async def enrich(browser: Browser, result: Result, max_chars: int) -> None:
    ctx = await browser.new_context(locale="en-US")
    try:
        pages = await crawl(ctx, result.domain, result.usage, result.errors)
        result.pages_scraped = [p.url for p in pages]
        if not pages:
            result.errors.append("no pages could be retrieved")
            return
        context = build_context(pages, max_chars)
        data = await extract(result.domain, context, result.usage)
        result.data = ground(data, pages, result.domain.split(".")[0])
        await fill_linkedin(result.data.key_people, result.domain.split(".")[0], result.errors)
        result.data.key_people, result.unverified_people = await verify_people(
            result.data.key_people, result.domain, result.usage, result.errors,
            " ".join(p.markdown for p in pages if "team" in urlsplit(p.url).path.lower()))
        if not any("founder" in p.role.lower() for p in result.data.key_people):
            result.founders_from_search = await find_founders(result.domain, result.usage, result.errors)
            await fill_linkedin(result.founders_from_search, result.domain.split(".")[0], result.errors)
            # the site itself did not name a founder, so the record is less complete
            result.data.confidence = round(max(result.data.confidence - 0.15, 0.0), 2)
        result.status = "partial" if result.errors else "ok"
    finally:
        await ctx.close()


async def run(domains: list[str], output: Path, max_chars: int) -> None:
    results: list[Result] = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        for domain in domains:
            result = Result(domain=normalise(domain))
            try:
                await asyncio.wait_for(enrich(browser, result, max_chars), timeout=600)
            except Exception as exc:  # one bad site must never stop the batch
                result.errors.append(f"{type(exc).__name__}: {exc}")
                if not browser.is_connected():
                    browser = await pw.chromium.launch()
            results.append(result)
            output.write_text(json.dumps([r.model_dump() for r in results], indent=2, ensure_ascii=False).replace("\u2011", "-").replace("\u202f", " "), encoding="utf-8")
            u = result.usage
            log.info("%s: %s | %d in / %d out tokens | $%.5f", result.domain, result.status,
                     u.input_tokens, u.output_tokens, u.estimated_cost_usd)
        await browser.close()
    log.info("Total estimated cost: $%.5f -> %s",
             sum(r.usage.estimated_cost_usd for r in results), output)


if __name__ == "__main__":
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description="Lead enrichment agent")
    parser.add_argument("domains", nargs="*", default=DEFAULT_DOMAINS)
    parser.add_argument("--output", type=Path, default=Path("output.json"))
    parser.add_argument("--max-chars", type=int, default=16_000, help="context budget per domain")
    args = parser.parse_args()
    if not os.getenv("GROQ_API_KEY"):
        parser.error("GROQ_API_KEY is not set (copy .env.example to .env)")
    asyncio.run(run(args.domains, args.output, args.max_chars))
