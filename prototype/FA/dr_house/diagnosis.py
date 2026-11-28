from __future__ import annotations

import math
import operator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import timedelta
from urllib.parse import quote

from .data import Event, Incident, probability


MODELS = ("equipment", "shift", "environment_materials")
OPERATORS = {"eq": operator.eq, "ne": operator.ne, "gt": operator.gt,
             "gte": operator.ge, "lt": operator.lt, "lte": operator.le,
             "in": lambda value, choices: value in choices}


@dataclass(frozen=True)
class Candidate:
    template: dict
    bindings: dict
    anchor: Event | None
    next_anchor: Event | None = None
    joins: dict[str, Event] = field(default_factory=dict)

    @property
    def id(self) -> str:
        suffix = "/".join(quote(str(value), safe="") for value in self.bindings.values())
        return f"{self.template['id']}:{suffix}" if suffix else self.template["id"]

    @property
    def label(self) -> str:
        return self.template["label"].format(**self.bindings)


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


def reference(value, variables):
    if isinstance(value, str) and value.startswith("$"):
        return variables.get(value[1:])
    return value


def compare(actual, operation, expected) -> bool:
    if actual is None or expected is None:
        return False
    try:
        return OPERATORS[operation](actual, expected)
    except TypeError:
        return False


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
        self.events = [event for event in events if event.kind != "past_case"]
        self.prior_counts = {}
        for event in events:
            if (event.kind == "past_case" and event.at < incident.at
                    and event.reliability >= self.minimum_reliability
                    and event.value("confirmed") is True
                    and event.value("product") == incident.fields.get("product")):
                cause = event.value("cause")
                self.prior_counts[cause] = self.prior_counts.get(cause, 0) + event.reliability
        self.variables = {f"incident.{name}": value for name, value in incident.fields.items()}
        self.variables["incident.line"] = incident.line

    def matches(self, selector: dict, indexed: dict, candidate: Candidate | None = None) -> list[Event]:
        variables = self.variables.copy()
        origin = self.incident.at
        if candidate is not None:
            variables.update(candidate.bindings)
            for name, joined in candidate.joins.items():
                variables.update({f"{name}.{key}": value for key, value in joined.fields.items()})
                variables[f"{name}.id"] = joined.id
                if selector.get("relative_to") == name:
                    origin = joined.at
            if candidate.anchor:
                if selector.get("relative_to") == "anchor":
                    origin = candidate.anchor.at
                variables.update({f"anchor.{key}": value for key, value in candidate.anchor.fields.items()})
                variables["anchor.id"] = candidate.anchor.id
        start = origin + timedelta(minutes=selector.get("from_min", -1440))
        end = origin + timedelta(minutes=selector.get("to_min", 0))
        matches = []
        for event in indexed.get(selector["kind"], []):
            if (event.reliability < self.minimum_reliability
                    or event.at < start or event.at > end
                    or event.at > self.incident.at):
                continue
            if (candidate and candidate.next_anchor and selector.get("during_anchor")
                    and event.at >= candidate.next_anchor.at):
                continue
            if (candidate and candidate.anchor and selector.get("before_anchor")
                    and event.at >= candidate.anchor.at):
                continue
            if all(compare(event.value(field), operation, reference(expected, variables))
                   for field, operation, expected in selector.get("where", [])) and all(
                       compare(reference(actual, variables), operation, reference(expected, variables))
                       for actual, operation, expected in selector.get("context", [])):
                matches.append(event)
        return matches

    def join(self, candidate: Candidate, indexed: dict) -> list[Candidate]:
        expanded = [candidate]
        for join in candidate.template.get("joins", []):
            combinations = []
            for item in expanded:
                for event in reversed(self.matches(join["select"], indexed, item)):
                    bound = {name: event.value(field) for name, field in join.get("bind", {}).items()}
                    if all(value is not None for value in bound.values()):
                        combinations.append(replace(item, bindings={**item.bindings, **bound},
                                                    joins={**item.joins, join["id"]: event}))
            expanded = combinations
        return expanded

    def candidates(self, indexed: dict) -> list[Candidate]:
        results = []
        for template in self.templates:
            if "anchor" not in template:
                results.append(Candidate(template, {}, None))
                continue
            seen = set()
            next_anchor = None
            for anchor in reversed(self.matches(template["anchor"], indexed)):
                bindings = {name: anchor.value(field) for name, field in template["bind"].items()}
                if any(value is None for value in bindings.values()):
                    continue
                candidate = Candidate(template, bindings, anchor, next_anchor)
                for expanded in self.join(candidate, indexed):
                    if expanded.id not in seen:
                        results.append(expanded)
                        seen.add(expanded.id)
                next_anchor = anchor
        return results

    def validate(self, candidate: Candidate, indexed: dict) -> list[dict]:
        conditions = []
        for requirement in candidate.template.get("requires", []):
            matches = self.matches(requirement["select"], indexed, candidate)
            event = matches[-1] if matches else None
            field, operation, expected = requirement["assert"]
            actual = event.value(field) if event else None
            if actual is None:
                status = "unknown"
            else:
                try:
                    status = "met" if OPERATORS[operation](actual, expected) else "refuted"
                except TypeError:
                    status = "unknown"
            conditions.append({"condition": requirement["description"], "status": status,
                               "evidence": event.evidence() if event else None})
        return conditions

    def evaluate_model(self, model: str, candidates: list[Candidate], indexed: dict) -> dict:
        found = {}
        for candidate in candidates:
            hits = []
            for rule in candidate.template.get("rules", []):
                if rule["model"] != model:
                    continue
                matches = self.matches(rule["select"], indexed, candidate)
                if matches:
                    best = max(matches, key=lambda event: (event.reliability, event.at, event.id))
                    hits.append(Hit(rule, model, (best,), rule["weight"] * best.reliability))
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

    def rank(self, removed: str | None = None, parallel: bool = True) -> tuple[list[dict], list[dict]]:
        indexed = {}
        for event in self.events:
            if event.id != removed:
                indexed.setdefault(event.kind, []).append(event)
        candidates = self.candidates(indexed)
        conditions = {candidate.id: self.validate(candidate, indexed) for candidate in candidates}
        active = [candidate for candidate in candidates
                  if all(item["status"] != "refuted" for item in conditions[candidate.id])]
        rejected = [{"id": item.id, "template": item.template["id"], "label": item.label,
                     "conditions": conditions[item.id]} for item in candidates if item not in active]
        if parallel:
            with ThreadPoolExecutor(max_workers=len(MODELS)) as executor:
                evaluations = list(executor.map(lambda model: self.evaluate_model(model, active, indexed), MODELS))
        else:
            evaluations = [self.evaluate_model(model, active, indexed) for model in MODELS]
        result = []
        for candidate in active:
            hits = self.deduplicate([hit for output in evaluations for hit in output[candidate.id]])
            link = self.cross_link(candidate, hits)
            if link:
                hits.append(link)
            covered = {name for hit in hits if hit.contribution > 0
                       for name in hit.rule.get("covers", [])}
            residual = [name for name in self.incident.symptoms if name not in covered]
            uncovered_weight = sum(self.incident.symptoms[name] for name in residual)
            coverage = 1 - uncovered_weight / sum(self.incident.symptoms.values())
            prior = min(.6, .2 * math.log1p(self.prior_counts.get(candidate.template["id"], 0)))
            score = sum(hit.contribution for hit in hits)
            result.append({"id": candidate.id, "template": candidate.template["id"],
                           "label": candidate.label, "score": score + prior,
                           "evidence_score": score, "historical_prior": prior,
                           "coverage": coverage, "unexplained_residual": residual,
                           "conditions": conditions[candidate.id],
                           "evidence": [hit.evidence() for hit in hits],
                           "next_check": candidate.template.get("next_check", "").format(**candidate.bindings)})
        result.sort(key=lambda item: (-item["score"], item["id"]))
        return result, rejected

    def decision(self, ranking: list[dict]) -> tuple[str, list[str]]:
        if not ranking:
            return "provisional", ["no_eligible_candidates"]
        lead = ranking[0]
        reasons = []
        if lead["evidence_score"] < self.settings.get("minimum_evidence_score", 3):
            reasons.append("weak_evidence")
        if lead["coverage"] < self.settings.get("minimum_coverage", .7):
            reasons.append("unexplained_observations")
        if any(r["status"] == "unknown" for r in lead["conditions"]):
            reasons.append("required_data_missing")
        if len(ranking) > 1 and lead["score"] - ranking[1]["score"] < self.settings.get("minimum_margin", 1):
            reasons.append("close_alternatives")
        return ("provisional" if reasons else "supported"), reasons

    def key_evidence(self, ranking: list[dict], status: str) -> dict | None:
        if not ranking:
            return None
        lead = ranking[0]
        event_ids = {event["id"] for hit in lead["evidence"] if hit["contribution"] > 0
                     for event in hit["events"]}
        event_ids.update(item["evidence"]["id"] for item in lead["conditions"]
                         if item["status"] == "met" and item["evidence"])
        best = None
        best_impact = (False, False, 0)
        for event_id in sorted(event_ids):
            after, _ = self.rank(removed=event_id, parallel=False)
            later = next((item for item in after if item["id"] == lead["id"]), None)
            new_status, _ = self.decision(after)
            changed = not after or lead["id"] != after[0]["id"]
            downgrade = status == "supported" and new_status == "provisional"
            drop = lead["score"] - (later["score"] if later else 0)
            impact = (changed, downgrade, drop)
            if impact > best_impact:
                best_impact = impact
                best = {"removed_event_id": event_id, "leader_changed": changed,
                        "leader_after_removal": after[0]["id"] if after else None,
                        "leading_candidate_still_present": later is not None,
                        "score_drop": round(drop, 3), "verdict_after_removal": new_status}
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
                state = "data_missing" if any(c["status"] == "unknown" for c in first["conditions"]) else "ranked"
                starting = {"id": first["id"], "status": state, "rank": ranking.index(first) + 1,
                            "conditions": first["conditions"]}
            elif ruled_out:
                starting = {"id": match, "status": "refuted", "candidates": ruled_out}
            else:
                starting = {"id": match, "status": "not_instantiated"}
        top_items = ranking[:top]
        other_share = 0
        if ranking:
            peak = ranking[0]["score"]
            total = sum(math.exp(item["score"] - peak) for item in ranking)
            other_share = sum(math.exp(item["score"] - peak) for item in ranking[top:]) / total
            for item in top_items:
                item["rating_share"] = round(math.exp(item["score"] - peak) / total, 4)
                for field in ("score", "evidence_score", "historical_prior", "coverage"):
                    item[field] = round(item[field], 3)
        return {"status": status, "provisional_reasons": reasons,
                "starting_hypothesis": starting, "candidate_count": len(ranking) + len(rejected),
                "eligible_count": len(ranking), "top_causes": top_items, "rejected": rejected,
                "other_rating_share": round(other_share, 4),
                "unexplained_residual": ranking[0]["unexplained_residual"] if ranking else list(self.incident.symptoms),
                "key_evidence": key,
                "next_check": {"candidate": ranking[0]["id"],
                               "alternative": ranking[1]["id"] if len(ranking) > 1 else None,
                               "candidate_check": ranking[0]["next_check"],
                               "alternative_check": ranking[1]["next_check"] if len(ranking) > 1 else None}
                if ranking else None}
