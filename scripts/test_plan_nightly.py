"""Run with: python -m unittest discover -s scripts"""
import unittest
from datetime import datetime, timedelta, timezone

from plan_nightly import pick_oldest

NOW = datetime(2026, 12, 26, 13, 0, tzinfo=timezone.utc)


def ago(**k):
    return NOW - timedelta(**k)


class PickOldest(unittest.TestCase):
    def setUp(self):
        self.pub = {f"S{i}": ago(days=i) for i in range(1, 11)}

    def pick(self, results=None, daily=5, **k):
        return pick_oldest(self.pub, results or {}, NOW, daily, **k)

    def test_oldest_first(self):
        self.assertEqual(self.pick(), ["S10", "S9", "S8", "S7", "S6"])

    def test_limit_is_per_day_not_per_run(self):
        for t in ("S10", "S9", "S8"):
            self.pub[t] = ago(hours=2)
        self.assertEqual(self.pick(), ["S7", "S6"])
        for t in ("S7", "S6"):
            self.pub[t] = ago(hours=1)
        self.assertEqual(self.pick(), [])

    def test_day_is_counted_in_india_time(self):
        # 18:29 UTC on the 25th is still the 25th in India; 18:30 is the 26th.
        self.pub["S1"] = datetime(2026, 12, 25, 18, 29, tzinfo=timezone.utc)
        self.assertEqual(len(self.pick()), 5)
        self.pub["S1"] = datetime(2026, 12, 25, 18, 30, tzinfo=timezone.utc)
        self.assertEqual(len(self.pick()), 4)

    def test_results_refreshes_count_towards_the_day(self):
        self.assertEqual(self.pick(planned=3, skip={"S10"}), ["S9", "S8"])
        self.assertEqual(self.pick(planned=7), [])

    def test_waits_for_results_window(self):
        self.assertNotIn("S10", self.pick({"S10": ago(days=1)}))
        self.assertIn("S10", self.pick({"S10": ago(days=4)}))

    def test_skip_unknown_date_and_off(self):
        self.pub["NEVER"] = None
        self.assertEqual(self.pick(skip={"S10"})[:2], ["NEVER", "S9"])
        self.assertEqual(self.pick(daily=0), [])


if __name__ == "__main__":
    unittest.main()
