# Autonomous lead enrichment

Turn a list of public company domains into source-linked JSON records. Each result includes a two-sentence overview, audience, public emails, people and roles, nullable LinkedIn profiles, a confidence estimate, and token/cost usage metadata.

## Reproduce the sample in under a minute

Run from the repository root with Python 3.12. In Windows PowerShell use the following commands:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install "pydantic>=2.10,<3"
python main.py --mode replay --output replay.json
python -m unittest -v
```

On Linux or macOS activate the environment with `source .venv/bin/activate`. Replay works without an API key or `.env` file. If you create `.env`, install `python-dotenv` too.

**Sample provenance.** `output.json` was generated live with Playwright Chromium and the Gemini API (`gemini-3.1-flash-lite`), including live token counts and estimated USD cost. The crawl combines homepage discovery with optional first-party URLs in `seeds.json`. Replay mode (`samples/`) validates saved model responses offline against captured evidence excerpts without sending network or API requests.

## Run autonomously

Install dependencies and Playwright's bundled Chromium (works on Windows, macOS, and Linux):

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
Copy-Item .env.example .env
```

On macOS or Linux, use `cp .env.example .env`. Skip the copy if you already have a local `.env`. Set `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/apikey) and keep it private. The default model is `gemini-3.1-flash-lite`. Use a free-tier project for free usage and check [pricing](https://ai.google.dev/gemini-api/docs/pricing) before running. The rates in `.env.example` are cost estimates only and do not control billing. Only send public content suitable for the service.

Leave `BROWSER_CHANNEL` empty to use Playwright's bundled Chromium. On Windows, you can optionally skip the Chromium download by setting `BROWSER_CHANNEL` to `edge-cdp`, `chrome` (falls back to Brave if missing), or `brave` to launch a local Chromium browser via CDP.

```powershell
python main.py postman.com supabase.com vapi.ai --output output.json
```

Omitting domains selects those three targets. Usage includes prompt, output, and thinking tokens when reported by Gemini. `INPUT_PER_M` and `OUTPUT_PER_M` specify estimated USD per million tokens.

To debug collection without paying for inference, then reuse the local cache with a configured API key, run:

```powershell
python main.py --mode collect --output crawl-report.json
python main.py --mode cached --output enriched.json
```

## Design and QA

- **main.py** accepts a domain list, isolates exceptions per domain, and atomically replaces the output after each record. A failed domain sets a nonzero final exit code. Use a distinct output filename to preserve earlier results.
- **crawl.py** renders the homepage, follows ranked HTTPS links on the exact domain or `www` host, and tries at most seven unique URLs. Only matching entries from `seeds.json` are added. Remove that file for discovery alone. Optional local Windows CDP browser support lives in `browser.py`.
- **Preprocessing** collects `mailto` links and profile URLs separately. It removes scripts, styles, menus, and graphics, de-duplicates lines across pages, and caps each page at 5,500 characters. Contact and profile lists are also bounded.
- **extract.py** sends evidence as untrusted user data. Gemini receives the Pydantic schema with strict output enabled. Validation checks two sentences, confidence bounds, exact names, emails, and profile membership. One corrective retry handles validation errors. Review roles and person-to-profile associations manually before use.
- **Failure policy** skips inaccessible pages and challenges. Transient HTTP errors receive one bounded retry. Long `Retry-After` values cause a skip where exposed by Playwright. Windows CDP uses a fixed delay. Partial records retain warnings. Empty evidence or failed extraction yields null data. Never treat missing fields as proof of absence.
- **Confidence** is the model's judgment of completeness and direct support, not a calibrated probability. Generic inboxes can be purpose-specific. Respect their stated use.
- **QA** covers URL scope, invalid schema values, unsupported names and contact details, `429` followed by `404`, timeout, and continuation after a failed company. Inspect sources and warnings after a live run.

Use only trusted public input domains. This local CLI is not hardened for arbitrary untrusted URLs or private-network isolation. Follow site terms and access restrictions. Live extraction sends cleaned public content to Gemini. Cache files stay local and are ignored by Git.

In the live `output.json` run, `postman.com` and `vapi.ai` completed cleanly (`ok`), while `supabase.com` logged a homepage render timeout (`partial`) and still recovered six remaining pages, five emails, and three leaders. In offline `--mode replay` (`samples/`), `vapi.ai` reproduces a partial record where one unsupported staff title was excluded by the conservative word-overlap heuristic and logged as a warning.
