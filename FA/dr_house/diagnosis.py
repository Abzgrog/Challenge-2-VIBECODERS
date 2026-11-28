from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

from .alternative_checks import CrossoverTests
from .data import Event, Incident, probability
from .evidence import MODELS, EvidenceEvaluator
from .ranking import decision, format_top
from .rule_engine import EventIndex, OPERATORS, RuleEngine


class Diagnosis:
    def __init__(self, catalog: dict, incident: Incident, events: list[Event]):
        self.catalog = catalog
        self.incident = incident
        self.settings = catalog.get("diagnosis", {})
        self.minimum_reliability = probability(self.settings.get("minimum_reliability", .5),
                                               "Minimum source reliability")
        self.templates = [template for template in catalog["templates"]
                          if not template.get("symptoms")
                          or set(template["symptoms"]) & incident.symptoms.keys()]
        self.events = [event for event in events if event.kind != "past_case" and event.at <= incident.at]
        self.prior_counts = {}
        for event in events:
            if (event.kind == "past_case" and event.at < incident.at
                    and event.reliability >= self.minimum_reliability
                    and event.value("confirmed") is True
                    and event.value("product") == incident.fields.get("product")):
                cause = event.value("cause")
                self.prior_counts[cause] = self.prior_counts.get(cause, 0) + event.reliability
        self.rules = RuleEngine(incident, self.minimum_reliability)
        self.evidence = EvidenceEvaluator(self.rules)
        largest_weight = max(incident.symptoms.values())
        self.symptom_weights = {name: weight / largest_weight for name, weight in incident.symptoms.items()}
        self.total_symptom_weight = math.fsum(self.symptom_weights.values())

    def rank(self, removed: str | None = None, parallel: bool = True) -> tuple[list[dict], list[dict]]:
        indexed = EventIndex(event for event in self.events if event.id != removed)
        candidates = self.rules.candidates(self.templates, indexed)
        conditions = {candidate.id: self.evidence.validate(candidate, indexed) for candidate in candidates}
        test_options = self.settings.get("lot_crossover")
        crossover = (CrossoverTests(self.incident, indexed, test_options, self.minimum_reliability)
                     if test_options and any(item.template.get("crossover_role") for item in candidates) else None)
        checks = {item.id: crossover.check(item) for item in candidates} if crossover else {}
        predictions = {item.id: self.evidence.test_predictions(item, indexed) for item in candidates}
        active = [candidate for candidate in candidates
                  if all(item["status"] != "refuted" for item in conditions[candidate.id])]
        active_ids = {item.id for item in active}
        rejected = [{"id": item.id, "template": item.template["id"], "label": item.label,
                     "conditions": conditions[item.id],
                     "hypothesis_tests": predictions[item.id][0] +
                     ([checks[item.id].as_dict()] if checks.get(item.id) else [])}
                    for item in candidates if item.id not in active_ids]
        if parallel:
            with ThreadPoolExecutor(max_workers=len(MODELS)) as executor:
                evaluations = list(executor.map(lambda model: self.evidence.evaluate_model(model, active, indexed), MODELS))
        else:
            evaluations = [self.evidence.evaluate_model(model, active, indexed) for model in MODELS]
        result = []
        for candidate in active:
            hits = self.evidence.deduplicate([hit for output in evaluations for hit in output[candidate.id]])
            link = self.evidence.cross_link(candidate, hits)
            reports, prediction_hits = predictions[candidate.id]
            hits = self.evidence.deduplicate(hits + prediction_hits)
            if link:
                hits.append(link)
            check = checks.get(candidate.id)
            test_hit = check.hit(test_options.get("weight", 8)) if check else None
            if test_hit:
                ids = {event.id for event in test_hit.events}
                # A compound test supersedes overlapping observations of the same sign.
                hits = [hit for hit in hits if hit.contribution * test_hit.contribution < 0
                        or not any(event.id in ids for event in hit.events)]
                hits.append(test_hit)
            covered = {name for hit in hits if hit.contribution > 0
                       for name in hit.rule.get("covers", [])}
            residual = [name for name in self.incident.symptoms if name not in covered]
            uncovered_weight = math.fsum(self.symptom_weights[name] for name in residual)
            coverage = 1 - uncovered_weight / self.total_symptom_weight
            prior = min(.6, .2 * math.log1p(self.prior_counts.get(candidate.template["id"], 0)))
            score = sum(hit.contribution for hit in hits)
            result.append({"id": candidate.id, "template": candidate.template["id"],
                           "label": candidate.label, "score": score + prior,
                           "evidence_score": score, "historical_prior": prior,
                           "coverage": coverage, "unexplained_residual": residual,
                           "conditions": conditions[candidate.id],
                           "hypothesis_tests": reports + ([check.as_dict()] if check else []),
                           "evidence": [hit.evidence() for hit in hits],
                           "next_check": candidate.template.get("next_check", "").format(**candidate.bindings)})
        result.sort(key=lambda item: (-item["score"], item["id"]))
        return result, rejected

    def decision(self, ranking: list[dict]) -> tuple[str, list[str]]:
        return decision(ranking, self.settings)

    def key_evidence(self, ranking: list[dict], status: str) -> dict | None:
        if not ranking:
            return None
        lead = ranking[0]
        event_ids = {event["id"] for hit in lead["evidence"] if hit["contribution"] > 0
                     for event in hit["events"]}
        event_ids.update(item["evidence"]["id"] for item in lead["conditions"]
                         if item["status"] == "met" and item["evidence"])
        priorities = {event_id: 0.0 for event_id in event_ids}
        for hit in lead["evidence"]:
            if hit["contribution"] > 0:
                for event in hit["events"]:
                    priorities[event["id"]] += hit["contribution"]
        ordered = sorted(event_ids, key=lambda event_id: (-priorities[event_id], event_id))
        checked = ordered[:self.settings.get("max_key_evidence_checks", 40)]
        best = None
        best_impact = (False, False, 0)
        for event_id in checked:
            after, _ = self.rank(removed=event_id, parallel=False)
            later = next((item for item in after if item["id"] == lead["id"]), None)
            new_status, _ = self.decision(after)
            changed = not after or lead["id"] != after[0]["id"]
            downgrade = status == "supported" and new_status == "provisional"
            drop = lead["score"] - (later["score"] if later else 0)
            impact = (changed, downgrade, drop)
            if impact > best_impact or (impact == best_impact and best and event_id < best["removed_event_id"]):
                best_impact = impact
                best = {"removed_event_id": event_id, "leader_changed": changed,
                        "leader_after_removal": after[0]["id"] if after else None,
                        "leading_candidate_still_present": later is not None,
                        "score_drop": round(drop, 3), "verdict_after_removal": new_status}
        if best:
            best.update(tested_events=len(checked), available_events=len(ordered), complete=len(checked) == len(ordered))
        return best

    def run(self, top: int = 4) -> dict:
        ranking, rejected = self.rank()
        status, reasons = self.decision(ranking)
        key = self.key_evidence(ranking, status)
        match = self.incident.starting_hypothesis
        starting = None
        if match:
            possible = [item for item in ranking if match in (item["template"], item["id"])]
            ruled_out = [item for item in rejected if match in (item["template"], item["id"])]
            if possible:
                first = possible[0]
                verdict = self.assess(first, ranking.index(first) + 1)
                state = {"missing_required_data": "data_missing", "contradicted": "contradicted"}.get(verdict["status"], "ranked")
                starting = {"id": first["id"], "status": state, "rank": ranking.index(first) + 1,
                            "conditions": first["conditions"], "hypothesis_tests": first["hypothesis_tests"]}
            elif ruled_out:
                starting = {"id": match, "status": "refuted", "candidates": ruled_out}
            else:
                starting = {"id": match, "status": "not_instantiated"}
        top_items, other_share = format_top(ranking, top)
        assessments = [self.assess(item, rank) for rank, item in enumerate(ranking, 1)]
        assessments.extend(self.assess(item, None) for item in rejected)
        instantiated = {item["template"] for item in assessments}
        assessments.extend({"id": template["id"], "template": template["id"], "rank": None,
                            "status": "not_instantiated", "reason": "missing_applicable_anchor_or_join",
                            "hypothesis_tests": []}
                           for template in self.templates if template["id"] not in instantiated)
        return {"status": status, "provisional_reasons": reasons,
                "starting_hypothesis": starting, "candidate_count": len(ranking) + len(rejected),
                "eligible_count": len(ranking), "top_causes": top_items, "rejected": rejected,
                "alternative_assessments": assessments,
                "other_rating_share": round(other_share, 4),
                "unexplained_residual": ranking[0]["unexplained_residual"] if ranking else list(self.incident.symptoms),
                "key_evidence": key,
                "next_check": {"candidate": ranking[0]["id"],
                               "alternative": ranking[1]["id"] if len(ranking) > 1 else None,
                               "candidate_check": ranking[0]["next_check"],
                               "alternative_check": ranking[1]["next_check"] if len(ranking) > 1 else None}
                if ranking else None}

    @staticmethod
    def assess(item: dict, position: int | None) -> dict:
        tests = item["hypothesis_tests"]
        positive = [hit["rule"] for hit in item.get("evidence", []) if hit["contribution"] > 0]
        negative = [hit["rule"] for hit in item.get("evidence", []) if hit["contribution"] < 0]
        if position is None:
            status = "refuted"
        elif any(test["status"] == "contradicted" and test["priority"] == "decisive" for test in tests):
            status = "contradicted"
        elif any(test["status"] == "supported" and test["priority"] == "decisive" for test in tests):
            status = "supported_by_test"
        elif any(condition["status"] == "unknown" for condition in item["conditions"]):
            status = "missing_required_data"
        elif positive and negative:
            status = "mixed_evidence"
        elif positive:
            status = "supporting_evidence"
        elif negative:
            status = "conflicting_evidence"
        else:
            status = "inconclusive"
        return {"id": item["id"], "template": item["template"], "label": item["label"],
                "rank": position, "status": status, "conditions": item["conditions"],
                "evidence_score": round(item["evidence_score"], 3) if position is not None else None,
                "supporting_rules": positive, "conflicting_rules": negative, "hypothesis_tests": tests}
