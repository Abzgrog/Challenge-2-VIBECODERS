"""Deterministic root-cause ranking for manufacturing incidents.

The catalog defines hypothesis templates. Each template is instantiated into
candidates (one per anchor event and join combination), required conditions
are checked (met / refuted / unknown), and rules from three parallel models add
signed, reliability-weighted contributions. The same data always produces the
same verdict: there is no randomness and no learned component in the ranking.
"""

from __future__ import annotations

import math
import operator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Callable
from urllib.parse import quote

from .data import Event, Incident, probability


MODELS = ("equipment", "shift", "environment_materials")
OPERATORS: dict[str, Callable[[Any, Any], bool]] = {
    "eq": operator.eq, "ne": operator.ne, "gt": operator.gt,
    "gte": operator.ge, "lt": operator.lt, "lte": operator.le,
    "in": lambda value, choices: value in choices,
}

Indexed = dict[str, list[Event]]


@dataclass(frozen=True)
class Candidate:
    """One concrete instance of a template, bound to an anchor and its joins."""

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
    """A rule (or cross-link) that fired for a candidate, with its signed contribution."""

    rule: dict
    model: str
    events: tuple[Event, ...]
    contribution: float

    @property
    def sign(self) -> int:
        """Direction of the evidence; taken from the rule weight so that -0.0 stays negative."""
        return 1 if self.rule["weight"] >= 0 else -1

    def evidence(self) -> dict:
        return {"rule": self.rule["id"], "model": self.model,
                "description": self.rule["description"],
                "contribution": round(self.contribution, 3),
                "covers": self.rule.get("covers", []),
                "events": [event.evidence() for event in self.events]}


def reference(value: Any, variables: dict) -> Any:
    """Resolve a ``$name`` reference against ``variables``; other values pass through."""
    if isinstance(value, str) and value.startswith("$"):
        return variables.get(value[1:])
    return value


def compare(actual: Any, operation: str, expected: Any) -> bool:
    """Apply a catalog comparison; missing values and incomparable types never match."""
    if actual is None or expected is None:
        return False
    try:
        return OPERATORS[operation](actual, expected)
    except TypeError:
        return False


def _has(item: dict, key: str) -> bool:
    return item["template"] == key or item["id"] == key


class Diagnosis:
    """Ranks candidate causes for one incident from a list of events."""

    def __init__(self, catalog: dict, incident: Incident, events: list[Event]):
        self.catalog = catalog
        self.incident = incident
        self.settings = catalog.get("diagnosis", {})
        self.minimum_reliability = probability(self.settings.get("minimum_reliability", .5),
                                               "Minimum source reliability")
        self.templates = [template for template in catalog["templates"]
                          if not template.get("symptoms")
                          or set(template["symptoms"]) & incident.symptoms.keys()]
        # Selectors rely on chronological order (latest match = last element).
        ordered = sorted(events, key=lambda event: (event.at, event.id))
        self.events = [event for event in ordered if event.kind != "past_case"]
        self.prior_counts = self._prior_counts(ordered)
        self.variables = {f"incident.{name}": value for name, value in incident.fields.items()}
        self.variables["incident.line"] = incident.line

    def _prior_counts(self, events: list[Event]) -> dict[str, float]:
        """Reliability-weighted count of confirmed past cases per template for this product."""
        product = self.incident.fields.get("product")
        counts: dict[str, float] = {}
        if product is None:
            return counts
        for event in events:
            if (event.kind == "past_case" and event.at < self.incident.at
                    and event.reliability >= self.minimum_reliability
                    and event.value("confirmed") is True
                    and event.value("product") == product):
                cause = event.value("cause")
                counts[cause] = counts.get(cause, 0) + event.reliability
        return counts

    # ------------------------------------------------------------------ selection

    def scope(self, candidate: Candidate | None) -> dict:
        """Variables visible to selectors evaluated for ``candidate``."""
        variables = self.variables.copy()
        if candidate is None:
            return variables
        variables.update(candidate.bindings)
        for name, joined in candidate.joins.items():
            variables.update({f"{name}.{key}": value for key, value in joined.fields.items()})
            variables[f"{name}.id"] = joined.id
        if candidate.anchor:
            variables.update({f"anchor.{key}": value for key, value in candidate.anchor.fields.items()})
            variables["anchor.id"] = candidate.anchor.id
        return variables

    def origin(self, selector: dict, candidate: Candidate | None) -> datetime:
        """Reference time of a selector window: the incident, the anchor or a named join."""
        relative = selector.get("relative_to")
        if candidate is not None:
            if relative == "anchor" and candidate.anchor:
                return candidate.anchor.at
            if relative in candidate.joins:
                return candidate.joins[relative].at
        return self.incident.at

    def matches(self, selector: dict, indexed: Indexed, candidate: Candidate | None = None) -> list[Event]:
        """Events of ``selector['kind']`` within its window and filters, in chronological order.

        Evidence after the incident (the diagnosis cutoff) and below the minimum
        source reliability is never returned.
        """
        variables = self.scope(candidate)
        origin = self.origin(selector, candidate)
        start = origin + timedelta(minutes=selector.get("from_min", -1440))
        end = min(origin + timedelta(minutes=selector.get("to_min", 0)), self.incident.at)
        stop = None
        if candidate is not None:
            if candidate.next_anchor and selector.get("during_anchor"):
                stop = candidate.next_anchor.at
            if candidate.anchor and selector.get("before_anchor"):
                stop = candidate.anchor.at if stop is None else min(stop, candidate.anchor.at)
        where = selector.get("where", [])
        context = selector.get("context", [])
        if not all(compare(reference(actual, variables), operation, reference(expected, variables))
                   for actual, operation, expected in context):
            return []
        return [event for event in indexed.get(selector["kind"], [])
                if event.reliability >= self.minimum_reliability
                and start <= event.at <= end
                and (stop is None or event.at < stop)
                and all(compare(event.value(name), operation, reference(expected, variables))
                        for name, operation, expected in where)]

    # ------------------------------------------------------------------ candidates

    def join(self, candidate: Candidate, indexed: Indexed) -> list[Candidate]:
        """Expand a candidate with every combination of its template joins (latest first)."""
        expanded = [candidate]
        for join in candidate.template.get("joins", []):
            combinations = []
            for item in expanded:
                for event in reversed(self.matches(join["select"], indexed, item)):
                    bound = {name: event.value(source) for name, source in join.get("bind", {}).items()}
                    if all(value is not None for value in bound.values()):
                        combinations.append(replace(item, bindings={**item.bindings, **bound},
                                                    joins={**item.joins, join["id"]: event}))
            expanded = combinations
        return expanded

    def candidates(self, indexed: Indexed) -> list[Candidate]:
        """Instantiate every template; anchored templates yield one candidate per bound entity."""
        results = []
        for template in self.templates:
            if "anchor" not in template:
                results.append(Candidate(template, {}, None))
                continue
            seen = set()
            next_anchor = None
            for anchor in reversed(self.matches(template["anchor"], indexed)):
                bindings = {name: anchor.value(source) for name, source in template["bind"].items()}
                if all(value is not None for value in bindings.values()):
                    for expanded in self.join(Candidate(template, bindings, anchor, next_anchor), indexed):
                        if expanded.id not in seen:
                            results.append(expanded)
                            seen.add(expanded.id)
                # An anchor with a missing binding (e.g. a feed with a blank lot) still
                # ends the interval of the previous anchor for `during_anchor` rules.
                next_anchor = anchor
        return results

    def validate(self, candidate: Candidate, indexed: Indexed) -> list[dict]:
        """Check required conditions.

        The latest matching event that records the asserted field decides
        ``met`` or ``refuted``. With no such event, or a value of the wrong
        type, the condition is ``unknown``: absent data never refutes.
        """
        variables = self.scope(candidate)
        conditions = []
        for requirement in candidate.template.get("requires", []):
            name, operation, expected = requirement["assert"]
            expected = reference(expected, variables)
            matches = self.matches(requirement["select"], indexed, candidate)
            recorded = [event for event in matches if event.value(name) is not None]
            event = recorded[-1] if recorded else (matches[-1] if matches else None)
            status = "unknown"
            if recorded and expected is not None:
                try:
                    status = "met" if OPERATORS[operation](event.value(name), expected) else "refuted"
                except TypeError:
                    pass
            conditions.append({"condition": requirement["description"], "status": status,
                               "evidence": event.evidence() if event else None})
        return conditions

    # ------------------------------------------------------------------ scoring

    def evaluate_model(self, model: str, candidates: list[Candidate], indexed: Indexed) -> dict[str, list[Hit]]:
        """Fire the rules of one model; each rule uses its most reliable, then latest, match."""
        found = {}
        for candidate in candidates:
            hits = []
            for rule in candidate.template.get("rules", []):
                if rule["model"] != model:
                    continue
                matches = self.matches(rule["select"], indexed, candidate)
                if matches:
                    best = max(matches, key=lambda event: (event.reliability, event.at, event.id))
                    if best.reliability > 0:
                        hits.append(Hit(rule, model, (best,), rule["weight"] * best.reliability))
            found[candidate.id] = hits
        return found

    @staticmethod
    def deduplicate(hits: list[Hit]) -> list[Hit]:
        """Count each event and each rule group at most once per direction (strongest hit wins)."""
        selected: dict[int, set] = {1: set(), -1: set()}
        groups: dict[int, set] = {1: set(), -1: set()}
        result = []
        for hit in sorted(hits, key=lambda item: (-abs(item.contribution), item.rule["id"])):
            ids = {event.id for event in hit.events}
            group = hit.rule.get("group")
            if selected[hit.sign] & ids or (group and group in groups[hit.sign]):
                continue
            result.append(hit)
            selected[hit.sign].update(ids)
            if group:
                groups[hit.sign].add(group)
        return result

    @staticmethod
    def cross_link(candidate: Candidate, hits: list[Hit]) -> Hit | None:
        """Strongest cross-domain interaction whose rules all fired from 2+ models and 2+ sources."""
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

    def score(self, candidate: Candidate, hits: list[Hit], conditions: list[dict]) -> dict:
        """Aggregate the hits of one candidate into its ranking entry."""
        covered = {name for hit in hits if hit.contribution > 0 for name in hit.rule.get("covers", [])}
        residual = [name for name in self.incident.symptoms if name not in covered]
        total_weight = sum(self.incident.symptoms.values())
        coverage = 1 - sum(self.incident.symptoms[name] for name in residual) / total_weight if total_weight else 0
        prior = min(.6, .2 * math.log1p(self.prior_counts.get(candidate.template["id"], 0)))
        evidence_score = sum(hit.contribution for hit in hits)
        return {"id": candidate.id, "template": candidate.template["id"],
                "label": candidate.label, "score": evidence_score + prior,
                "evidence_score": evidence_score, "historical_prior": prior,
                "coverage": coverage, "unexplained_residual": residual,
                "conditions": conditions,
                "evidence": [hit.evidence() for hit in hits],
                "next_check": candidate.template.get("next_check", "").format(**candidate.bindings)}

    def rank(self, removed: str | None = None, parallel: bool = True) -> tuple[list[dict], list[dict]]:
        """Rank eligible candidates (best first) and list the refuted ones.

        ``removed`` omits one event, which ``key_evidence`` uses for counterfactuals.
        """
        indexed: Indexed = {}
        for event in self.events:
            if event.id != removed:
                indexed.setdefault(event.kind, []).append(event)
        candidates = self.candidates(indexed)
        conditions = {candidate.id: self.validate(candidate, indexed) for candidate in candidates}
        active = [candidate for candidate in candidates
                  if all(item["status"] != "refuted" for item in conditions[candidate.id])]
        active_ids = {candidate.id for candidate in active}
        rejected = [{"id": item.id, "template": item.template["id"], "label": item.label,
                     "conditions": conditions[item.id]} for item in candidates if item.id not in active_ids]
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
            result.append(self.score(candidate, hits, conditions[candidate.id]))
        result.sort(key=lambda item: (-item["score"], item["id"]))
        return result, rejected

    # ------------------------------------------------------------------ verdict

    def decision(self, ranking: list[dict]) -> tuple[str, list[str]]:
        """``supported`` only when every gate passes; otherwise ``provisional`` with reasons."""
        if not ranking:
            return "provisional", ["no_eligible_candidates"]
        lead = ranking[0]
        reasons = []
        if lead["evidence_score"] < self.settings.get("minimum_evidence_score", 3):
            reasons.append("weak_evidence")
        if lead["coverage"] < self.settings.get("minimum_coverage", .7):
            reasons.append("unexplained_observations")
        if any(item["status"] == "unknown" for item in lead["conditions"]):
            reasons.append("required_data_missing")
        if len(ranking) > 1 and lead["score"] - ranking[1]["score"] < self.settings.get("minimum_margin", 1):
            reasons.append("close_alternatives")
        return ("provisional" if reasons else "supported"), reasons

    def key_evidence(self, ranking: list[dict], status: str) -> dict | None:
        """The supporting record whose removal hurts the leading candidate most.

        Impact is ordered by (leader changes, verdict downgrades, score drop);
        ties go to the lowest event ID. Returns None when no removal matters.
        """
        if not ranking:
            return None
        lead = ranking[0]
        event_ids = {event["id"] for hit in lead["evidence"] if hit["contribution"] > 0
                     for event in hit["events"]}
        event_ids.update(item["evidence"]["id"] for item in lead["conditions"]
                         if item["status"] == "met" and item["evidence"])
        best = None
        best_impact: tuple[bool, bool, float] = (False, False, 0)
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

    def starting(self, ranking: list[dict], rejected: list[dict]) -> dict | None:
        """Report what happened to the incident's starting hypothesis, if one was given."""
        match = self.incident.starting_hypothesis
        if not match:
            return None
        possible = [item for item in ranking if _has(item, match)]
        if possible:
            first = possible[0]
            state = "data_missing" if any(c["status"] == "unknown" for c in first["conditions"]) else "ranked"
            return {"id": first["id"], "status": state, "rank": ranking.index(first) + 1,
                    "conditions": first["conditions"]}
        ruled_out = [item for item in rejected if _has(item, match)]
        if ruled_out:
            return {"id": match, "status": "refuted", "candidates": ruled_out}
        return {"id": match, "status": "not_instantiated"}

    def run(self, top: int = 4) -> dict:
        """Full diagnosis report: verdict, ranked causes, rejected ones and the key evidence."""
        ranking, rejected = self.rank()
        status, reasons = self.decision(ranking)
        key = self.key_evidence(ranking, status)
        starting = self.starting(ranking, rejected)
        top_items = ranking[:top]
        other_share = 0.0
        if ranking:
            peak = ranking[0]["score"]
            weights = [math.exp(item["score"] - peak) for item in ranking]
            total = sum(weights)
            other_share = sum(weights[top:]) / total
            for item, weight in zip(top_items, weights):
                item["rating_share"] = round(weight / total, 4)
                for name in ("score", "evidence_score", "historical_prior", "coverage"):
                    item[name] = round(item[name], 3)
        lead = ranking[0] if ranking else None
        alternative = ranking[1] if len(ranking) > 1 else None
        return {"status": status, "provisional_reasons": reasons,
                "starting_hypothesis": starting, "candidate_count": len(ranking) + len(rejected),
                "eligible_count": len(ranking), "top_causes": top_items, "rejected": rejected,
                "other_rating_share": round(other_share, 4),
                "unexplained_residual": lead["unexplained_residual"] if lead else list(self.incident.symptoms),
                "key_evidence": key,
                "next_check": {"candidate": lead["id"],
                               "alternative": alternative["id"] if alternative else None,
                               "candidate_check": lead["next_check"],
                               "alternative_check": alternative["next_check"] if alternative else None}
                if lead else None}
