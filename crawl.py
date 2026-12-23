"""Bounded breadth-first discovery on rendered, public pages."""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING
import re
import time
from urllib.parse import urljoin, urlsplit

if TYPE_CHECKING:
    from playwright.sync_api import Browser

PRIORITY = ["about", "team", "leadership", "company", "contact", "pricing", "careers"]
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}")
DOM = r"""
() => {
  const links = Array.from(document.links, a => [a.href, a.innerText.trim().slice(0,80)]);
  const body = document.body.cloneNode(true);
  body.querySelectorAll('script,style,svg,noscript,iframe,nav,header nav,footer,form,[hidden],[role=navigation],[aria-hidden=true]').forEach(e=>e.remove());
  const lines = [...body.querySelectorAll('h1,h2,h3,h4,h5,p,li,article > div,span,div')]
    .filter(e=>!e.querySelector('h1,h2,h3,h4,p,li,div') && !(e.matches('span') && e.closest('p,li,h1,h2,h3,h4')))
    .map(e=>e.textContent.replace(/\s+/g,' ').trim()).filter(s=>s.length>2 && s.length<1000);
  return {links, lines:[...new Set(lines)], text:document.body.innerText};
}
"""


def rank(domain: str, url: str) -> int:
    p = urlsplit(url)
    if p.scheme != "https" or p.netloc not in (domain, "www." + domain):
        return 99
    return next((i for i, key in enumerate(PRIORITY)
                 if re.fullmatch(fr"/(?:company/)?{key}(?:-us)?/?", p.path)), 99)


def crawl(browser: Browser, domain: str) -> dict:
    ctx = browser.new_context(service_workers="block")
    ctx.route("**/*", lambda r: r.abort() if r.request.resource_type in
              {"image", "font", "media"} else r.continue_())
    page = ctx.new_page()
    try:
        return collect_pages(page, domain)
    finally:
        ctx.close()


def collect_pages(page, domain: str) -> dict:
    pending = {f"https://{domain}/": -1}
    seeds = Path("seeds.json")
    if seeds.exists():
        for url in json.loads(seeds.read_text(encoding="utf8")).get(domain, []):
            parsed = urlsplit(url)
            if parsed.scheme == "https" and parsed.netloc in (domain, "www." + domain):
                pending[url] = 0
    seen, lines, emails, profiles = set(), set(), set(), {}
    pages, errors = [], []
    while pending and len(seen) < 7:
        url = min(pending, key=pending.get)
        pending.pop(url)
        if url in seen:
            continue
        seen.add(url)
        print("  GET", url, flush=True)
        try:
            for attempt in range(2):
                response = page.goto(url, wait_until="commit", timeout=35000)
                if response and response.status in (429, 502, 503, 504) and not attempt:
                    delay = response.headers.get("retry-after", "2")
                    if delay.isdigit() and int(delay) <= 8:
                        time.sleep(int(delay))
                        continue
                break
            if not response or not response.ok:
                raise ValueError(f"HTTP {response.status if response else 'empty'}")
            if page.url.split('/')[2] not in (domain, "www." + domain):
                raise ValueError("external redirect")
            page.wait_for_function("document.body?.innerText.length > 100", timeout=7000)
            page.wait_for_timeout(1200)
            data = page.evaluate(DOM)
            if re.search("just a moment|verify you are human|access denied|captcha challenge",
                         page.title() + data["text"][:250], re.I):
                raise ValueError("possible bot challenge")
            emails.update(EMAIL.findall(data["text"]))
            for href, label in data["links"]:
                if href.startswith("mailto:"):
                    emails.update(EMAIL.findall(href.split("?")[0]))
                if re.match(r"https://(www\.)?linkedin\.com/in/[\w%-]+", href):
                    profiles[href.split("?")[0]] = label
                link = urljoin(page.url, href).split("?")[0].split("#")[0]
                if link not in seen and rank(domain, link) < 99:
                    pending[link] = rank(domain, link)
            fresh = [s for s in data["lines"] if s not in lines]
            lines.update(fresh)
            if fresh:
                pages.append({"url": page.url, "text": "\n".join(fresh)[:5500]})
        except Exception as exc:
            errors.append(f"{url} {str(exc).splitlines()[0][:150]}")
    return dict(pages=pages, emails=sorted(emails)[:40],
                profiles=dict(list(profiles.items())[:60]), errors=errors)

