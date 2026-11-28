from __future__ import annotations

import unittest
from copy import deepcopy
from pathlib import Path

from dr_house.__main__ import DEFAULT_CATALOG, validate_catalog
from dr_house.data import parse_events, read_config, read_csv_files
from dr_house.forecast import forecast, interval

DEMO = Path(__file__).resolve().parents[1] / "demo"


class ForecastTest(unittest.TestCase):
    def setUp(self):
        self.catalog = validate_catalog(read_config(DEFAULT_CATALOG))
        self.request = read_config(DEMO / "forecast.json")
        self.rows = read_csv_files([DEMO / "drive-history.csv"])

    def predict(self, rows, events=None, request=None):
        events = parse_events(rows) if events is None else events
        return forecast(events, request or self.request, self.catalog)["forecasts"][0]

    def test_demo_rising_trend(self):
        result = self.predict(self.rows)
        self.assertEqual(result["status"], "elevated_risk")
        self.assertEqual((result["failures_after_comparable_incidents"], result["comparable_incidents"]), (6, 10))
        self.assertEqual(result["historical_frequency"], .6)
        self.assertEqual(result["frequency_interval_95"], [.3127, .8318])
        self.assertEqual((result["baseline_frequency"], result["history_size"]), (.35, 20))
        self.assertEqual({name: trend["rising"] for name, trend in result["sensor_trends"].items()},
                         {"vibration": True, "current": True})
        self.assertAlmostEqual(result["sensor_trends"]["vibration"]["slope_per_hour"], .5)

    def test_stable_live_readings_switch_comparison_group(self):
        rows = deepcopy(self.rows)
        for row in rows:
            if row["id"].startswith("live-"):
                row["value"] = "2" if row["metric"] == "vibration" else "8"
        result = self.predict(rows)
        self.assertEqual(result["status"], "no_elevated_risk_detected")
        self.assertEqual((result["failures_after_comparable_incidents"], result["comparable_incidents"]), (1, 10))
        self.assertEqual(result["baseline_frequency"], .35)
        self.assertFalse(any(trend["rising"] for trend in result["sensor_trends"].values()))

    def test_missing_live_series(self):
        rows = [row for row in self.rows if not row["id"].startswith("live-current-")]
        result = self.predict(rows)
        self.assertEqual(result["status"], "missing_sensor_data")
        self.assertNotIn("current", result["sensor_trends"])
        self.assertEqual(result["comparable_incidents"], 0)
        self.assertIsNone(result["historical_frequency"])
        self.assertIsNone(result["frequency_interval_95"])

    def test_stale_or_unreliable_live_series_counts_as_missing(self):
        rows = deepcopy(self.rows)
        for row in rows:
            if row["id"].startswith("live-vibration-"):
                row["reliability"] = "0.2"
        self.assertEqual(self.predict(rows)["status"], "missing_sensor_data")
        later = dict(self.request, at="2026-11-23T11:00:00Z")
        self.assertEqual(self.predict(self.rows, request=later)["status"], "missing_sensor_data")

    def test_historical_episode_missing_sensor_is_excluded(self):
        rows = [row for row in self.rows if not row["id"].startswith("history-0-current-")]
        result = self.predict(rows)
        self.assertEqual((result["comparable_incidents"], result["history_size"]), (9, 19))

    def test_insufficient_history(self):
        rows = [row for row in self.rows if row.get("episode") not in {"history-0", "history-1", "history-2"}]
        result = self.predict(rows)
        self.assertEqual(result["status"], "insufficient_history")
        self.assertIsNone(result["frequency_interval_95"])

    def test_unreliable_failure_label_drops_episode(self):
        rows = deepcopy(self.rows)
        next(row for row in rows if row["id"] == "history-0-failure")["reliability"] = "0.1"
        self.assertEqual(self.predict(rows)["history_size"], 19)

    def test_incomplete_label_coverage_drops_episode(self):
        rows = deepcopy(self.rows)
        next(row for row in rows if row["id"] == "history-0-marker")["observed_until"] = "2026-11-01T13:00:00Z"
        self.assertEqual(self.predict(rows)["history_size"], 19)

    def test_overlapping_episodes_counted_once_regardless_of_order(self):
        rows = deepcopy(self.rows)
        # Move history-1 onto history-0's window (shift all its events by -1 day).
        for row in rows:
            if row.get("episode") == "history-1":
                for key in ("at", "observed_until"):
                    if row.get(key):
                        row[key] = row[key].replace("2026-11-02", "2026-11-01")
        events = parse_events(rows)
        forward = self.predict(rows, events=events)
        backward = self.predict(rows, events=list(reversed(events)))
        self.assertEqual(forward["history_size"], 19)
        self.assertEqual(backward, forward)

    def test_episodes_ending_after_cutoff_are_ignored(self):
        early = dict(self.request, at="2026-11-11T12:00:00Z")
        # Live readings are 12 days later, so the live trend is missing; history is what matters.
        self.assertEqual(self.predict(self.rows, request=early)["history_size"], 10)

    def test_request_validation(self):
        with self.assertRaises(ValueError):
            forecast([], {"at": "2026-11-23T10:00:00Z", "mode": "steady"}, self.catalog)
        with self.assertRaises(ValueError):
            forecast([], {"asset": "M3", "mode": "steady"}, self.catalog)

    def test_wilson_interval(self):
        self.assertIsNone(interval(0, 0))
        low, high = interval(0, 10)
        self.assertEqual(low, 0)
        self.assertAlmostEqual(high, .2775, places=4)
        low, high = interval(10, 10)
        self.assertAlmostEqual(low, .7225, places=4)
        self.assertEqual(high, 1)
        self.assertEqual(interval(7, 20), [.1812, .5671])


if __name__ == "__main__":
    unittest.main()
