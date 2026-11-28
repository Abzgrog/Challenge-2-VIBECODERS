from __future__ import annotations

from dataclasses import dataclass

from .data import Event
from .rule_engine import Candidate, EventIndex, OPERATORS, RuleEngine, reference


MODELS = ("equipment", "shift", "environment_materials")


@dataclass(frozen=True)
class Hit:
    rule: dict
    model: str
    events: tuple[Event, ...]
    contribution: float

    def evidence(self) -> dict:
        return {"rule": self.rule["id"], "model": self.model,
                "description": self.rule["description"],
                "contribution": round(self.contribution, 3),
                "covers": self.rule.get("covers", []),
                "events": [event.evidence() for event in self.events]}


class EvidenceEvaluator:
    def __init__(self, rules: RuleEngine):
        self.rules = rules

    def validate(self, candidate: Candidate, indexed: EventIndex) -> list[dict]:
        conditions = []
        for requirement in candidate.template.get("requires", []):
            matches = self.rules.matches(requirement["select"], indexed, candidate)
            event = matches[-1] if matches else None
            field, operation, expected = requirement["assert"]
            actual = event.value(field) if event else None
            simultaneous = [item for item in matches if event and item.at == event.at]
            conflicting = any(item.value(field) is not None and actual is not None
                              and (type(item.value(field)) is not type(actual) or item.value(field) != actual)
                              for item in simultaneous)
            outcome = observed_condition(actual, operation, expected)
            if conflicting or outcome is None:
                status = "unknown"
            else:
                status = "met" if outcome else "refuted"
            result = {"condition": requirement["description"], "status": status,
                      "evidence": event.evidence() if event else None}
            if conflicting:
                result["conflicting_records"] = [item.evidence() for item in simultaneous]
            conditions.append(result)
        return conditions

    def test_predictions(self, candidate: Candidate, indexed: EventIndex) -> tuple[list[dict], list[Hit]]:
        reports, hits = [], []
        variables = {**self.rules.variables, **candidate.bindings}
        for test in candidate.template.get("tests", []):
            field, operation, target = test["assert"]
            expected = reference(target, variables)
            outcomes = {True: [], False: []}
            for event in self.rules.matches(test["select"], indexed, candidate):
                result = observed_condition(event.value(field), operation, expected)
                if result is not None:
                    outcomes[result].append(event)
            supporting, opposing = outcomes[True], outcomes[False]
            chosen = []
            if supporting and opposing:
                status = "inconclusive"
                reason = "Comparable observations disagree on the prediction."
                chosen = [max(items, key=event_strength) for items in (supporting, opposing)]
            elif supporting or opposing:
                status = "supported" if supporting else "contradicted"
                chosen = [max(supporting or opposing, key=event_strength)]
                reason = test.get(status + "_reason", "Observed values " +
                                  ("match the prediction." if supporting else "contradict the prediction."))
                weight = test.get("weight", 0)
                if weight:
                    rule = {"id": test["id"], "description": reason, "covers": test.get("covers", []) if supporting else []}
                    hits.append(Hit(rule, "hypothesis_test", tuple(chosen),
                                    weight * chosen[0].reliability * (1 if supporting else -1)))
            else:
                status, reason = "inconclusive", "No comparable observation could test the prediction."
            reports.append({"id": test["id"], "prediction": test["description"], "status": status,
                            "reason": reason, "event_ids": [event.id for event in chosen],
                            "observations": [{"event_id": event.id, "value": event.value(field)} for event in chosen],
                            "priority": "decisive" if test.get("decisive") else "contextual"})
        return reports, hits

    def evaluate_model(self, model: str, candidates: list[Candidate], indexed: EventIndex) -> dict:
        found = {}
        for candidate in candidates:
            hits = []
            for rule in candidate.template.get("rules", []):
                if rule["model"] != model:
                    continue
                matches = self.rules.matches(rule["select"], indexed, candidate)
                if matches:
                    best = max(matches, key=event_strength)
                    assignment = (self.rules.material_assignment(indexed, best)
                                  if rule["select"].get("verify_lot_assignment") else None)
                    events = (best, assignment) if assignment else (best,)
                    hits.append(Hit(rule, model, events, rule["weight"] * min(event.reliability for event in events)))
            found[candidate.id] = hits
        return found

    @staticmethod
    def deduplicate(hits: list[Hit]) -> list[Hit]:
        selected = {1: set(), -1: set()}
        groups = {1: set(), -1: set()}
        result = []
        for hit in sorted(hits, key=lambda item: (-abs(item.contribution), item.rule["id"])):
            sign = 1 if hit.contribution >= 0 else -1
            ids = {event.id for event in hit.events}
            group = hit.rule.get("group")
            if selected[sign] & ids or (group and group in groups[sign]):
                continue
            result.append(hit)
            selected[sign].update(ids)
            if group:
                groups[sign].add(group)
        return result

    @staticmethod
    def cross_link(candidate: Candidate, hits: list[Hit]) -> Hit | None:
        by_rule = {hit.rule["id"]: hit for hit in hits if hit.contribution > 0}
        possible = []
        for link in candidate.template.get("cross_links", []):
            if not all(rule_id in by_rule for rule_id in link["requires"]):
                continue
            linked = [by_rule[rule_id] for rule_id in link["requires"]]
            events = tuple({event.id: event for hit in linked for event in hit.events}.values())
            if len({hit.model for hit in linked}) < 2 or len({event.source for event in events}) < 2:
                continue
            possible.append(Hit(link, "cross_link", events,
                                link["weight"] * min(event.reliability for event in events)))
        return max(possible, key=lambda hit: (hit.contribution, hit.rule["id"]), default=None)


def event_strength(event: Event) -> tuple:
    return event.reliability, event.at, event.id


def observed_condition(actual, operation, expected) -> bool | None:
    if (actual is None or expected is None
            or (operation != "in" and isinstance(actual, bool) != isinstance(expected, bool))):
        return None
    if operation in {"eq", "ne"} and type(actual) is not type(expected) and not (
            type(actual) in (int, float) and type(expected) in (int, float)):
        return None
    try:
        return OPERATORS[operation](actual, expected)
    except TypeError:
        return None
