from __future__ import annotations

import unittest
from copy import deepcopy

from dr_house.api import analyze
from dr_house.catalog import DEFAULT_CATALOG, validate_catalog
from dr_house.data import Incident, parse_events, read_config
from dr_house.diagnosis import Diagnosis


INCIDENT = {"line": "L3", "product": "P17", "at": "2026-11-23T12:00:00Z",
            "symptoms": {"high_scrap": 2}, "starting_hypothesis": "lot_change:B17"}


def event(event_id, at, kind, line, **fields):
    source = {"material_use": "mes", "quality": "quality_system"}.get(kind, "scada")
    return {"id": event_id, "at": f"2026-11-23T{at}:00Z", "kind": kind,
            "line": line, "source": source, "product": "P17", **fields}


def exchange(stays=False):
    return [
        event("feed-b17-a", "08:30", "material_use", "L3", lot="B17"),
        event("feed-old-b", "08:35", "material_use", "L2", lot="OLD"),
        event("bad-a", "09:50", "quality", "L3", lot="B17", value=9),
        event("good-b", "09:51", "quality", "L2", lot="OLD", value=1.8),
        event("feed-old-a", "10:45", "material_use", "L3", lot="OLD"),
        event("feed-b17-b", "10:48", "material_use", "L2", lot="B17"),
        event("after-a", "11:20", "quality", "L3", lot="OLD", value=8.5 if stays else 1.4),
        event("after-b", "11:24", "quality", "L2", lot="B17", value=1.6 if stays else 8.6),
    ]


class HypothesisTestingTest(unittest.TestCase):
    def setUp(self):
        self.catalog = validate_catalog(read_config(DEFAULT_CATALOG))

    def diagnose(self, rows, top=1, incident=None):
        return analyze("diagnose", {"incident": incident or INCIDENT, "events": rows, "top": top}, self.catalog)

    def assessment(self, result, candidate):
        return next(item for item in result["alternative_assessments"] if item["id"] == candidate)

    def test_defect_follows_the_lot_and_lower_ranked_line_is_still_tested(self):
        result = self.diagnose(exchange())
        self.assertEqual((result["status"], result["top_causes"][0]["id"]), ("supported", "lot_change:B17"))
        line = self.assessment(result, "line_specific")
        self.assertGreater(line["rank"], 1)
        self.assertEqual(line["status"], "contradicted")
        winner = result["top_causes"][0]
        test = next(item for item in winner["hypothesis_tests"] if item["id"] == "lot_crossover")
        self.assertEqual(test["outcome"], "follows_lot")
        self.assertEqual(set(test["event_ids"]), {item["id"] for item in exchange()})
        self.assertEqual(test["observations"], {"affected_before": 9, "affected_after": 1.4,
                                               "comparison_before": 1.8, "comparison_after": 8.6})
        self.assertEqual(len(result["top_causes"]), 1)

    def test_line_can_become_first_despite_material_starting_hypothesis(self):
        result = self.diagnose(exchange(stays=True))
        self.assertEqual((result["status"], result["top_causes"][0]["id"]), ("supported", "line_specific"))
        self.assertEqual(result["starting_hypothesis"]["status"], "contradicted")
        material = self.assessment(result, "lot_change:B17")
        self.assertEqual(material["status"], "contradicted")
        self.assertEqual(next(test for test in material["hypothesis_tests"] if test["id"] == "lot_crossover")["outcome"], "stays_on_line")

    def test_missing_switch_is_inconclusive_and_key_evidence_is_recomputed(self):
        rows = [row for row in exchange() if row["id"] != "feed-b17-b"]
        result = self.diagnose(rows)
        self.assertEqual(result["status"], "provisional")
        self.assertEqual(self.assessment(result, "line_specific")["hypothesis_tests"][0]["status"], "inconclusive")
        complete = self.diagnose(exchange())
        self.assertTrue(complete["key_evidence"])
        self.assertIn(complete["key_evidence"]["removed_event_id"], {event["id"] for event in exchange()})

    def test_weak_and_future_quality_do_not_decide_the_test(self):
        for changes in ({"reliability": .15}, {"at": "2026-11-23T12:05:00Z"}, {"recipe": "Wrong recipe"}):
            with self.subTest(changes=changes):
                rows = exchange()
                next(row for row in rows if row["id"] == "after-b").update(changes)
                next(row for row in rows if row["id"] == "good-b")["recipe"] = "R1"
                result = self.diagnose(rows)
                check = self.assessment(result, "line_specific")["hypothesis_tests"][0]
                self.assertEqual(check["status"], "inconclusive")

    def test_concurrent_change_prevents_a_causal_claim(self):
        rows = exchange() + [event("setting-switch", "10:45", "setting_change", "L3", metric="speed")]
        result = self.diagnose(rows)
        check = self.assessment(result, "line_specific")["hypothesis_tests"][0]
        self.assertEqual(check["outcome"], "concurrent_process_change")
        self.assertEqual(check["status"], "inconclusive")

    def test_missing_anchors_and_hard_refutations_are_reported(self):
        rows = exchange() + [event("staff", "11:56", "staffing", "L3", trainees=0, covers_incident=True)]
        result = self.diagnose(rows)
        self.assertEqual(self.assessment(result, "shared_resource")["status"], "not_instantiated")
        self.assertEqual(self.assessment(result, "trainee")["status"], "refuted")
        self.assertEqual(self.assessment(result, "trainee")["conditions"][0]["evidence"]["id"], "staff")

    def test_equal_time_conflicting_staff_records_do_not_refute(self):
        rows = exchange() + [event("zero", "11:57", "staffing", "L3", trainees=0, covers_incident=True),
                             event("two", "11:57", "staffing", "L3", trainees=2, covers_incident=True)]
        result = self.diagnose(rows)
        trainee = self.assessment(result, "trainee")
        self.assertEqual(trainee["status"], "missing_required_data")
        self.assertEqual(len(trainee["conditions"][0]["conflicting_records"]), 2)

    def test_prediction_for_weak_restart_candidate_reports_missing_and_conflicting_inputs(self):
        rows = exchange() + [event("restart", "11:47", "restart", "L3", asset="M3"),
                             event("good-setup", "11:50", "setup_check", "L3", asset="M3", complete=True)]
        result = self.diagnose(rows)
        test = self.assessment(result, "restart_setup:M3")["hypothesis_tests"][0]
        self.assertEqual((test["status"], test["event_ids"]), ("contradicted", ["good-setup"]))
        rows.append(event("other-setup", "11:52", "setup_check", "L3", asset="M3", complete=False))
        test = self.assessment(self.diagnose(rows), "restart_setup:M3")["hypothesis_tests"][0]
        self.assertEqual(test["status"], "inconclusive")
        self.assertEqual(set(test["event_ids"]), {"good-setup", "other-setup"})

    def test_parallel_and_sequential_evaluations_match(self):
        rows = parse_events(list(reversed(exchange())))
        engine = Diagnosis(deepcopy(self.catalog), Incident.from_dict(INCIDENT), rows)
        self.assertEqual(engine.rank(), engine.rank(parallel=False))
