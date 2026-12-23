import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from crawl import crawl, rank
from extract import check_titles, extract, validate
from main import run

EVIDENCE = dict(pages=[dict(url="https://example.org", text="Asha Lee, CEO")],
                profiles={}, emails=["info@example.org"], errors=[])
RAW = dict(overview="They build tools. Developers use them.", audience="Developers",
           emails=["info@example.org"], confidence=0.7,
           leadership=[dict(name="Asha Lee", title="CEO", linkedin=None)])


class AgentTests(unittest.TestCase):
    def test_title_evidence(self):
        lead = validate(RAW, EVIDENCE)
        lead.leadership[0].title = "Platform Lead"
        self.assertEqual(check_titles(lead, EVIDENCE), 1)
        self.assertEqual(lead.leadership, [])
        lead = validate(RAW, EVIDENCE)
        lead.leadership[0].title = "Co-founder"
        self.assertEqual(check_titles(lead, {"pages": [{"text": "Founders include Asha Lee"}]}), 0)

    @patch.dict("os.environ", GEMINI_API_KEY="test", INPUT_PER_M="0", OUTPUT_PER_M="0")
    @patch("extract.generate")
    def test_gemini(self, generate):
        generate.return_value = {
            "candidates": [{"content": {"parts": [{"text": json.dumps(RAW)}]}}],
            "usageMetadata": {"promptTokenCount": 20, "candidatesTokenCount": 8,
                              "thoughtsTokenCount": 4},
        }
        lead, usage = extract("example.org", EVIDENCE, False)
        self.assertEqual(lead.overview, RAW["overview"])
        self.assertEqual(usage["output_tokens"], 12)
        self.assertEqual(usage["estimated_usd"], 0)
        self.assertIn("responseJsonSchema", generate.call_args.args[2]["generationConfig"])

    def test_links(self):
        self.assertLess(rank("example.org", "https://www.example.org/about"), 99)
        for url in ["https://example.org.evil.org/team", "http://example.org/team",
                    "https://example.org/logout"]:
            self.assertEqual(rank("example.org", url), 99)

    def test_schema(self):
        self.assertEqual(validate(RAW, EVIDENCE).confidence, .7)
        for changes in [dict(confidence=1.5), dict(overview="Only one."),
                        dict(emails=["invented@example.org"]),
                        dict(leadership=[dict(RAW["leadership"][0], linkedin="fake")]),
                        dict(leadership=[dict(RAW["leadership"][0], name="Someone Else")])]:
            with self.assertRaises(ValueError):
                validate({**RAW, **changes}, EVIDENCE)

    @patch("crawl.time.sleep")
    def test_retries(self, sleep):
        browser = MagicMock()
        page = browser.new_context.return_value.new_page.return_value
        page.goto.side_effect = [MagicMock(status=429, headers={}), MagicMock(status=404, ok=False)]
        result = crawl(browser, "example.org")
        sleep.assert_called_once()
        self.assertIn("404", result["errors"][0])

    def test_timeout(self):
        browser = MagicMock()
        browser.new_context.return_value.new_page.return_value.goto.side_effect = TimeoutError("timeout")
        self.assertIn("timeout", crawl(browser, "example.org")["errors"][0])

    def test_continuation(self):
        with patch("main.save") as write, patch.object(Path, "read_text",
                side_effect=[FileNotFoundError("missing"), json.dumps(EVIDENCE)]):
            with patch("main.extract", return_value=(validate(RAW, EVIDENCE), {})):
                rows = run(["missing.org", "example.org"], "cached", Path("out.json"))
            self.assertEqual([r["status"] for r in rows], ["failed", "ok"])
            self.assertEqual(write.call_count, 2)
