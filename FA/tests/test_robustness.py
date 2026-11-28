from __future__ import annotations

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from dr_house.api import analyze
from dr_house.catalog import DEFAULT_CATALOG, validate_catalog
from dr_house.data import Incident, parse_events, read_config, read_csv_files


DEMO = Path(__file__).resolve().parents[1] / "demo"


class RobustnessTest(unittest.TestCase):
    def setUp(self):
        self.raw = read_config(DEFAULT_CATALOG)
        self.catalog = validate_catalog(self.raw)
        self.operations = read_csv_files([DEMO / "operations.csv", DEMO / "materials.csv"])
        self.history = read_csv_files([DEMO / "drive-history.csv"])
        self.incident = read_config(DEMO / "incident.json")
        self.request = read_config(DEMO / "forecast.json")

    def forecast(self, rows, request=None):
        return analyze("forecast", {"request": request or self.request, "events": rows}, self.catalog)["forecasts"][0]

    def test_validation_does_not_mutate_shared_catalog(self):
        original = deepcopy(self.raw)
        self.assertEqual(self.raw, original)
        self.catalog["templates"][0]["rules"].clear()
        self.assertEqual(self.raw, original)

    def test_invalid_catalog_is_rejected_with_local_context(self):
        cases = [
            lambda cfg: cfg["templates"][0]["rules"][0].update(weight=float("nan")),
            lambda cfg: cfg["templates"][0]["rules"][0]["select"].update(relative_to="imaginary"),
            lambda cfg: cfg["templates"].append(deepcopy(cfg["templates"][0])),
            lambda cfg: cfg["diagnosis"]["lot_crossover"].update(scrap_high=1),
            lambda cfg: cfg["forecasts"][0].update(min_samples=1),
        ]
        for change in cases:
            with self.subTest(change=change):
                data = deepcopy(self.raw)
                change(data)
                with self.assertRaises(ValueError):
                    validate_catalog(data)

    def test_numeric_ids_join_across_json_and_csv_shapes(self):
        incident = Incident.from_dict({**self.incident, "product": 17, "line": 3})
        self.assertEqual((incident.fields["product"], incident.line), ("17", "3"))
        row = {"id": 0, "source": "line", "kind": "quality", "at": "2026-11-23T10:00:00+01:00",
               "lot": "001", "product": 17, "line": 3, "produced": 20, "scrap": 1}
        record = parse_events([row])[0]
        self.assertEqual((record.id, record.value("lot"), record.value("product"), record.value("value")),
                         ("0", "001", "17", 5))
        self.assertEqual(record.at.hour, 9)

    def test_quality_out_of_range_and_duplicate_csv_headers_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "between 0 and 100"):
            parse_events([{"id": "a", "source": "qc", "kind": "quality", "at": self.incident["at"], "value": 101}])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.csv"
            path.write_text("id,at,kind,source,id\na,2026-11-23T10:00:00Z,quality,qc,b\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unique"):
                read_csv_files([path])

    def test_invalid_request_and_unzoned_timestamp_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown analysis operation"):
            analyze("anything_else", {}, self.catalog)
        with self.assertRaisesRegex(ValueError, "incident must be an object"):
            analyze("diagnose", {"events": []}, self.catalog)
        with self.assertRaisesRegex(ValueError, "Time zone required"):
            Incident.from_dict({**self.incident, "at": "2026-11-23T10:00:00"})

    def test_large_finite_symptom_weights_produce_finite_coverage(self):
        incident = {**self.incident, "symptoms": {"high_scrap": 1e308, "long_cycle": 1e308}}
        result = analyze("diagnose", {"events": self.operations, "incident": incident}, self.catalog)
        self.assertEqual(result["top_causes"][0]["coverage"], 1)

    def test_diagnosis_preserves_expected_api_output_shape(self):
        self.assertIn("line_specific", {item["id"] for item in self.catalog["templates"]})
        result = analyze("diagnose", {"events": self.operations, "incident": self.incident}, self.catalog)
        self.assertTrue({"top_causes", "starting_hypothesis", "key_evidence", "next_check",
                         "alternative_assessments", "unexplained_residual"} <= result.keys())

    def test_key_evidence_limit_is_explicit_in_the_response(self):
        self.catalog["diagnosis"]["max_key_evidence_checks"] = 1
        result = analyze("diagnose", {"events": self.operations, "incident": self.incident}, self.catalog)
        audit = result["key_evidence"]
        self.assertEqual(audit["tested_events"], 1)
        self.assertGreater(audit["available_events"], 1)
        self.assertFalse(audit["complete"])

    def test_forecast_excludes_invalid_followup_without_failing_request(self):
        rows = deepcopy(self.history)
        marker = next(row for row in rows if row["kind"] == "forecast_episode")
        marker["observed_until"] = "invalid"
        result = self.forecast(rows)
        self.assertEqual(result["history_size"], 19)
        self.assertEqual(result["excluded_episodes"]["invalid_follow_up"], 1)

    def test_forecast_ignores_conflicting_tied_readings_and_future_samples(self):
        rows = deepcopy(self.history)
        live = next(row for row in rows if row["id"].startswith("live-current-"))
        rows += [{**live, "id": "conflicting-current", "value": "999"},
                 {**live, "id": "future-current", "at": "2026-11-23T10:01:00Z", "value": "999"}]
        result = self.forecast(rows)
        self.assertEqual(result["status"], "missing_sensor_data")
        self.assertEqual(result["missing_sensors"], ["current"])

    def test_forecast_counts_reliable_failure_despite_an_unreliable_duplicate(self):
        rows = deepcopy(self.history)
        failure = next(row for row in rows if row["kind"] == "failure")
        rows.append({**failure, "id": "secondary-report", "reliability": .1})
        result = self.forecast(rows)
        self.assertEqual(result["history_size"], 20)
        self.assertEqual(result["historical_frequency"], .6)

    def test_forecast_accepts_complete_horizon_at_cutoff(self):
        last = [row for row in self.history if row["kind"] == "forecast_episode"][-1]
        request = {**self.request, "at": last["observed_until"]}
        result = self.forecast(self.history, request)
        self.assertEqual(result["history_size"], 20)
