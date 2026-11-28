from __future__ import annotations

import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from dr_house.__main__ import DEFAULT_CATALOG, analyze, validate_catalog
from dr_house.data import Event, Incident, parse_events, read_config, read_csv_files
from dr_house.diagnosis import Diagnosis, Hit


DEMO = Path(__file__).resolve().parents[1] / "demo"


class DiagnosisDemoTest(unittest.TestCase):
    """The Line 3 demo: trainees are blamed, lot B17 is the real cause."""

    @classmethod
    def setUpClass(cls):
        cls.catalog = validate_catalog(read_config(DEFAULT_CATALOG))
        cls.incident = read_config(DEMO / "incident.json")
        cls.rows = read_csv_files([DEMO / "operations.csv", DEMO / "materials.csv"])
        cls.result = cls.diagnose(cls.rows)

    @classmethod
    def diagnose(cls, rows, **incident):
        payload = {"incident": {**cls.incident, **incident}, "events": deepcopy(rows), "top": 20}
        return analyze("diagnose", payload, cls.catalog)

    def without(self, *ids):
        return [row for row in self.rows if row["id"] not in ids]

    def test_trainees_ruled_out(self):
        starting = self.result["starting_hypothesis"]
        self.assertEqual(starting["status"], "refuted")
        condition = starting["candidates"][0]["conditions"][0]
        self.assertEqual(condition["status"], "refuted")
        self.assertEqual(condition["evidence"]["id"], "staffing-1")
        self.assertNotIn("trainee", {item["template"] for item in self.result["top_causes"]})
        self.assertIn("trainee", {item["id"] for item in self.result["rejected"]})

    def test_lot_b17_leads_and_is_supported(self):
        lead = self.result["top_causes"][0]
        self.assertEqual(self.result["status"], "supported")
        self.assertEqual(self.result["provisional_reasons"], [])
        self.assertEqual(lead["id"], "lot_change:B17")
        self.assertEqual(lead["coverage"], 1)
        self.assertGreaterEqual(lead["score"] - self.result["top_causes"][1]["score"], 1)
        self.assertEqual(self.result["next_check"]["candidate"], "lot_change:B17")
        shares = sum(item["rating_share"] for item in self.result["top_causes"])
        self.assertAlmostEqual(shares + self.result["other_rating_share"], 1, places=3)

    def test_deterministic(self):
        self.assertEqual(self.diagnose(self.rows), self.result)
        self.assertEqual(self.diagnose(list(reversed(self.rows))), self.result)

    def test_removing_lot_feed_makes_verdict_provisional(self):
        result = self.diagnose(self.without("lot-feed"))
        self.assertEqual(result["status"], "provisional")
        self.assertNotEqual(result["top_causes"][0]["id"], "lot_change:B17")
        self.assertNotIn("lot_change:B17", {item["id"] for item in result["top_causes"]})
        self.assertIn("weak_evidence", result["provisional_reasons"])
        self.assertEqual(result["starting_hypothesis"]["status"], "refuted")

    def test_key_evidence_is_the_lot_feed_counterfactual(self):
        key = self.result["key_evidence"]
        self.assertEqual(key["removed_event_id"], "lot-feed")
        self.assertTrue(key["leader_changed"])
        self.assertFalse(key["leading_candidate_still_present"])
        self.assertEqual(key["verdict_after_removal"], "provisional")
        after = self.diagnose(self.without("lot-feed"))
        self.assertEqual(key["leader_after_removal"], after["top_causes"][0]["id"])
        self.assertEqual(key["score_drop"], self.result["top_causes"][0]["score"])

    def test_cross_link_joins_distinct_models_and_sources(self):
        lead = self.result["top_causes"][0]
        links = [item for item in lead["evidence"] if item["model"] == "cross_link"]
        self.assertEqual(len(links), 1)
        link = links[0]
        self.assertEqual(link["rule"], "lot_machine_join")
        self.assertEqual({event["id"] for event in link["events"]}, {"lot-feed", "cycle-1", "quality-l2"})
        self.assertGreaterEqual(len({event["source"] for event in link["events"]}), 2)
        self.assertGreater(link["contribution"], 0)
        # Without the machine response the link cannot form.
        result = self.diagnose(self.without("cycle-1"))
        lot = next(item for item in result["top_causes"] if item["id"] == "lot_change:B17")
        self.assertNotIn("cross_link", {item["model"] for item in lot["evidence"]})

    def test_missing_staffing_is_unknown_not_refuted(self):
        result = self.diagnose(self.without("staffing-1"))
        self.assertEqual(result["starting_hypothesis"]["status"], "data_missing")
        self.assertEqual(result["top_causes"][0]["id"], "lot_change:B17")

    def test_blank_trainee_field_does_not_hide_an_earlier_record(self):
        rows = deepcopy(self.rows)
        rows.append({**next(row for row in rows if row["id"] == "staffing-1"),
                     "id": "staffing-blank", "at": "2026-11-23T09:55:00Z", "trainees": ""})
        condition = self.diagnose(rows)["starting_hypothesis"]["candidates"][0]["conditions"][0]
        self.assertEqual((condition["status"], condition["evidence"]["id"]), ("refuted", "staffing-1"))


class DiagnosisEdgeCaseTest(unittest.TestCase):
    def setUp(self):
        self.catalog = validate_catalog(read_config(DEFAULT_CATALOG))
        self.incident = Incident.from_dict(read_config(DEMO / "incident.json"))

    def test_no_events(self):
        result = Diagnosis(self.catalog, self.incident, []).run()
        self.assertEqual(result["status"], "provisional")
        self.assertIn("weak_evidence", result["provisional_reasons"])
        self.assertEqual(result["starting_hypothesis"]["status"], "data_missing")
        self.assertEqual(set(result["unexplained_residual"]), set(self.incident.symptoms))

    def test_no_eligible_candidates(self):
        catalog = {"diagnosis": {}, "templates": [{
            "id": "only", "label": "Only", "rules": [],
            "requires": [{"description": "flag set", "assert": ["flag", "eq", True],
                          "select": {"kind": "flag"}}]}]}
        events = parse_events([{"id": "f", "at": "2026-11-23T09:00:00Z", "kind": "flag",
                                "source": "s", "flag": "false"}])
        result = Diagnosis(catalog, self.incident, events).run()
        self.assertEqual((result["status"], result["provisional_reasons"]),
                         ("provisional", ["no_eligible_candidates"]))
        self.assertIsNone(result["key_evidence"])
        self.assertIsNone(result["next_check"])
        self.assertEqual(result["rejected"][0]["conditions"][0]["status"], "refuted")

    def test_tie_is_ordered_by_id_and_flagged(self):
        rule = {"id": "seen", "model": "equipment", "weight": 4, "description": "seen",
                "select": {"kind": "ping"}, "covers": ["high_scrap", "long_cycle"]}
        catalog = {"diagnosis": {}, "templates": [
            {"id": "b", "label": "B", "rules": [rule]}, {"id": "a", "label": "A", "rules": [rule]}]}
        events = parse_events([{"id": "p", "at": "2026-11-23T09:00:00Z", "kind": "ping", "source": "s"}])
        result = Diagnosis(catalog, self.incident, events).run()
        self.assertEqual([item["id"] for item in result["top_causes"]], ["a", "b"])
        self.assertIn("close_alternatives", result["provisional_reasons"])

    def test_zero_reliability_counts_for_nothing(self):
        rule = {"id": "seen", "model": "equipment", "weight": 4, "description": "seen",
                "select": {"kind": "ping"}, "covers": ["high_scrap"]}
        catalog = {"diagnosis": {"minimum_reliability": 0},
                   "templates": [{"id": "a", "label": "A", "rules": [rule]}]}
        events = parse_events([{"id": "p", "at": "2026-11-23T09:00:00Z", "kind": "ping",
                                "source": "s", "reliability": "0"}])
        lead = Diagnosis(catalog, self.incident, events).run()["top_causes"][0]
        self.assertEqual(lead["evidence"], [])
        self.assertIn("high_scrap", lead["unexplained_residual"])

    def test_negative_hit_direction_ignores_signed_zero(self):
        event = Event("e", datetime(2026, 11, 23, tzinfo=timezone.utc), "k", "s", 0.0, {})
        hit = Hit({"id": "r", "weight": -3, "description": ""}, "equipment", (event,), -3 * 0.0)
        self.assertEqual(hit.sign, -1)

    def test_past_cases_need_a_product(self):
        incident = Incident.from_dict({"at": "2026-11-23T10:00:00Z", "line": "L3",
                                       "symptoms": ["high_scrap"]})
        events = parse_events([{"id": "past", "at": "2026-11-01T00:00:00Z", "kind": "past_case",
                                "source": "q", "confirmed": "true", "cause": "overload"}])
        self.assertEqual(Diagnosis(self.catalog, incident, events).prior_counts, {})


if __name__ == "__main__":
    unittest.main()
