from __future__ import annotations

import unittest
from copy import deepcopy
from pathlib import Path

from dr_house.__main__ import DEFAULT_CATALOG, analyze, validate_catalog
from dr_house.data import read_config, read_csv_files


DEMO = Path(__file__).resolve().parents[1] / "demo"


class BackendTest(unittest.TestCase):
    def setUp(self):
        self.catalog = validate_catalog(read_config(DEFAULT_CATALOG))
        self.incident = read_config(DEMO / "incident.json")
        self.operations = read_csv_files([DEMO / "operations.csv", DEMO / "materials.csv"])
        self.request = read_config(DEMO / "forecast.json")
        self.history = read_csv_files([DEMO / "drive-history.csv"])

    def diagnose(self, rows):
        return analyze("diagnose", {"incident": self.incident, "events": rows, "top": 20}, self.catalog)

    def predict(self, rows):
        return analyze("forecast", {"request": self.request, "events": rows}, self.catalog)["forecasts"][0]

    def test_cross_domain_investigation(self):
        result = self.diagnose(self.operations)
        lead = result["top_causes"][0]
        self.assertEqual(result["status"], "supported")
        self.assertEqual(result["starting_hypothesis"]["status"], "refuted")
        self.assertEqual(lead["id"], "lot_change:B17")
        self.assertEqual(result["unexplained_residual"], [])
        link = next(item for item in lead["evidence"] if item["model"] == "cross_link")
        self.assertEqual({event["id"] for event in link["events"]}, {"lot-feed", "cycle-1", "quality-l2"})
        self.assertEqual(result["key_evidence"]["removed_event_id"], "lot-feed")
        self.assertTrue(result["key_evidence"]["leader_changed"])
        restart = next(item for item in result["top_causes"] if item["template"] == "restart_setup")
        self.assertGreater(restart["historical_prior"], 0)
        self.assertLessEqual(restart["historical_prior"], .6)
        old = next(item for item in result["top_causes"] if item["id"] == "lot_change:OLD-44")
        self.assertNotIn("machine_response", {item["rule"] for item in old["evidence"]})

    def test_absent_data_and_new_entity(self):
        partial = [row for row in self.operations if row["id"] not in {"lot-feed", "staffing-1"}]
        result = self.diagnose(partial)
        self.assertEqual(result["status"], "provisional")
        self.assertEqual(result["starting_hypothesis"]["status"], "data_missing")
        self.assertIn("high_scrap", result["unexplained_residual"])
        rows = deepcopy(self.operations)
        for row in rows:
            if row.get("lot") == "B17":
                row["lot"] = "NEW-835"
        self.assertEqual(self.diagnose(rows)["top_causes"][0]["id"], "lot_change:NEW-835")

    def test_pressure_must_precede_incident(self):
        rows = deepcopy(self.operations)
        self.assertTrue(all(item["template"] != "shared_resource" for item in self.diagnose(rows)["top_causes"]))
        next(row for row in rows if row["id"] == "pressure-after")["at"] = "2026-11-23T09:55:00Z"
        rows.append({"id": "other-stop", "at": "2026-11-23T09:59:00Z", "kind": "production_stop",
                     "source": "mes", "line": "L1", "asset": "COMP-1"})
        cause = next(item for item in self.diagnose(rows)["top_causes"] if item["template"] == "shared_resource")
        self.assertIn("shared_resource_join", {item["rule"] for item in cause["evidence"]})

    def test_forecast_changes_with_live_trends_and_has_a_data_gate(self):
        result = self.predict(self.history)
        self.assertEqual((result["status"], result["historical_frequency"], result["history_size"]),
                         ("elevated_risk", .6, 20))
        self.assertEqual(result["baseline_frequency"], .35)
        modified = deepcopy(self.history)
        for row in modified:
            if row["id"].startswith("live-"):
                row["value"] = "2"
        stable = self.predict(modified)
        self.assertEqual((stable["status"], stable["historical_frequency"]), ("no_elevated_risk_detected", .1))
        missing = [row for row in self.history if not row["id"].startswith("live-current-")]
        self.assertEqual(self.predict(missing)["status"], "missing_sensor_data")
        thin = [row for row in self.history if row.get("episode") != "history-0"
                and row.get("episode") != "history-1" and row.get("episode") != "history-2"]
        self.assertEqual(self.predict(thin)["status"], "insufficient_history")


if __name__ == "__main__":
    unittest.main()
