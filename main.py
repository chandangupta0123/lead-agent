import argparse
import json
import os
import re
from pathlib import Path

from crawl import crawl
from extract import check_titles, extract

TARGETS = ["postman.com", "supabase.com", "vapi.ai"]


def save(path: Path, value: object) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    tmp.replace(path)


def run(domains: list[str], mode: str, output: Path) -> list[dict]:
    rows = []
    for domain in domains:
        domain = domain.lower().strip()
        row = dict(domain=domain, status="failed", sources=[], warnings=[], data=None)
        try:
            if not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}", domain):
                raise ValueError("Expected a bare public domain")
            path = Path("cache") / (domain + ".json")
            if mode in ("live", "collect"):
                channel = os.getenv("BROWSER_CHANNEL", "chrome")
                if os.name == "nt" and channel in ("chrome", "brave", "edge-cdp"):
                    from browser import browser_page
                    from crawl import collect_pages
                    with browser_page(channel) as page:
                        evidence = collect_pages(page, domain)
                else:
                    from playwright.sync_api import sync_playwright
                    with sync_playwright() as pw:
                        browser = pw.chromium.launch(channel=os.getenv("BROWSER_CHANNEL") or None)
                        evidence = crawl(browser, domain)
                        browser.close()
                path.parent.mkdir(exist_ok=True)
                save(path, evidence)
            else:
                if mode == "replay":
                    path = Path("samples") / (domain + ".evidence.json")
                evidence = json.loads(path.read_text(encoding="utf8"))
            row.update(sources=[p["url"] for p in evidence["pages"]], warnings=evidence["errors"])
            if not row["sources"]:
                raise ValueError("No usable pages")
            if mode == "collect":
                row["status"] = "collected"
            else:
                lead, usage = extract(domain, evidence, mode == "replay")
                removed = check_titles(lead, evidence)
                if removed:
                    row["warnings"].append(f"Excluded {removed} unsupported staff title(s)")
                row.update(status="partial" if row["warnings"] else "ok",
                           data=lead.model_dump(), usage=usage)
        except Exception as exc:
            row["warnings"].append(str(exc)[:180] if isinstance(exc, (ValueError, FileNotFoundError))
                                   else type(exc).__name__)
        rows.append(row)
        save(output, rows)
        print(domain, row["status"], len(row["sources"]), "pages", row["warnings"], flush=True)
    return rows


if __name__ == "__main__":
    if Path(".env").exists():
        from dotenv import load_dotenv
        load_dotenv(".env")
    parser = argparse.ArgumentParser()
    parser.add_argument("domains", nargs="*", default=TARGETS)
    parser.add_argument("--mode", choices=["live", "collect", "cached", "replay"], default="live")
    parser.add_argument("--output", type=Path, default=Path("output.json"))
    args = parser.parse_args()
    raise SystemExit(int(any(r["status"] == "failed" for r in run(args.domains, args.mode, args.output))))

