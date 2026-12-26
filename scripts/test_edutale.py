"""Run with: python -m unittest discover -s scripts"""
import unittest
from datetime import datetime, timezone

from edutale import is_due, live_explainers, next_topic, problems

XML = """<urlset><url><loc>https://www.tickertales.in/education</loc></url>
<url><loc>https://www.tickertales.in/education/what-is-a-kra</loc><lastmod>2026-12-06T01:47:26.214Z</lastmod></url>
<url><loc>https://www.tickertales.in/stories/dixon</loc><lastmod>2026-12-26T01:47:26.214Z</lastmod></url></urlset>"""

GOOD = {
    "slug": "what-is-x", "title": "What Is X?", "description": "d", "meta_title": "m", "meta_description": "md",
    "body_markdown": "\n\n".join(f"## Part {i}\n\n" + "word " * 150 for i in range(3)),
    "sources": ["https://a", "https://b"],
}


class Edutale(unittest.TestCase):
    def test_reads_only_explainers(self):
        self.assertEqual(list(live_explainers(XML)), ["what-is-a-kra"])

    def test_empty_sitemap_is_an_error_not_an_empty_site(self):
        with self.assertRaises(RuntimeError):
            live_explainers("<urlset></urlset>")

    def test_due_after_five_quiet_days(self):
        live = live_explainers(XML)
        self.assertTrue(is_due(live, datetime(2026, 12, 13, tzinfo=timezone.utc)))
        self.assertFalse(is_due(live, datetime(2026, 12, 9, tzinfo=timezone.utc)))

    def test_skips_published_topics(self):
        topics = [{"slug": "what-is-a-kra"}, {"slug": "next"}]
        self.assertEqual(next_topic(topics, live_explainers(XML))["slug"], "next")
        self.assertIsNone(next_topic(topics[:1], live_explainers(XML)))

    def test_good_one_passes(self):
        self.assertEqual(problems(GOOD), [])

    def test_catches_bad_ones(self):
        body = GOOD["body_markdown"]
        for change in ({"title": ""}, {"meta_title": "x" * 71}, {"body_markdown": "## A\n\nshort"},
                       {"body_markdown": body + " [x](https://y)"}, {"body_markdown": body + " the GMP was high"},
                       {"body_markdown": body + " you should buy it"}, {"sources": []}, {"slug": "Bad Slug"}):
            self.assertTrue(problems({**GOOD, **change}), change)


if __name__ == "__main__":
    unittest.main()
