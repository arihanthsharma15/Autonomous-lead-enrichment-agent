"""Turn raw HTML into compact markdown, keeping emails and links as evidence."""
import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from markdownify import markdownify

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ASSET_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")
PLACEHOLDER_HOSTS = ("example.com", "email.com", "domain.com", "yourcompany.com")
PRIORITY = ("about", "team", "company", "leadership", "contact", "pricing")


@dataclass
class Page:
    url: str
    markdown: str
    emails: set[str]
    links: list[str]


def _decode_cfemail(encoded: str) -> str:
    """Decode Cloudflare's XOR email obfuscation."""
    raw = bytes.fromhex(encoded)
    return "".join(chr(b ^ raw[0]) for b in raw[1:])


def _valid_email(email: str) -> bool:
    return not (email.endswith(ASSET_SUFFIXES) or email.split("@")[1] in PLACEHOLDER_HOSTS)


def parse(url: str, html: str) -> Page:
    soup = BeautifulSoup(html, "html.parser")
    emails: set[str] = set()
    for tag in soup.select("[data-cfemail]"):
        try:
            emails.add(_decode_cfemail(tag["data-cfemail"]).lower())
        except (ValueError, IndexError):
            pass

    links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        try:
            full = urljoin(url, href).split("#")[0]
        except ValueError:
            continue
        links.append(full)
        if href.lower().startswith("mailto:"):
            emails.update(e.lower() for e in EMAIL_RE.findall(href))
        elif "linkedin.com/" in full:
            # Icon-only links would vanish in markdown; keep them next to the person
            a.string = f" [LinkedIn: {full}] "
            del a["href"]

    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    emails.update(e.lower() for e in EMAIL_RE.findall(soup.get_text(" ")))

    for tag in soup(["svg", "img", "video", "iframe", "form", "button", "nav", "footer"]):
        if not tag.decomposed:
            tag.decompose()
    body = soup.body or soup
    markdown = markdownify(str(body), strip=["a"], heading_style="ATX")
    markdown = re.sub(r"\n\s*\n+", "\n", markdown).strip()
    return Page(url, markdown, {e for e in emails if _valid_email(e)}, links)


def pick_subpages(domain: str, links: list[str], limit: int = 5) -> list[str]:
    """Best same-site link per keyword, shortest path first."""
    hosts = {domain, f"www.{domain}"}
    internal = sorted(
        {l.rstrip("/") for l in links if urlsplit(l).netloc.lower() in hosts},
        key=lambda l: (len(urlsplit(l).path), l),
    )
    chosen: list[str] = []
    for word in PRIORITY:
        match = next((l for l in internal if word in urlsplit(l).path.lower() and l not in chosen), None)
        if match:
            chosen.append(match)
    return chosen[:limit]


def build_context(pages: list[Page], max_chars: int) -> str:
    """Dedupe repeated lines and share the budget so one long page cannot use it all."""
    seen: set[str] = set()
    blocks: list[str] = []
    remaining = max_chars
    for i, page in enumerate(pages):
        lines = []
        for line in page.markdown.splitlines():
            key = line.strip().lower()
            if key and (key not in seen or len(key) < 40):
                lines.append(line)
                seen.add(key)
        block = f"### PAGE: {page.url}\n" + "\n".join(lines)
        block = block[: remaining // (len(pages) - i)]
        remaining -= len(block)
        blocks.append(block)
    return "\n\n".join(blocks)
