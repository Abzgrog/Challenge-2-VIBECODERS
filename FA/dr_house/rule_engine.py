from __future__ import annotations

import operator
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from .data import Event, Incident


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


def reference(value, variables):
    if isinstance(value, str) and value.startswith("$"):
        return variables.get(value[1:])
    return value


def compare(actual, operation, expected) -> bool:
    if actual is None or expected is None:
        return False
    if operation != "in" and (isinstance(actual, bool) != isinstance(expected, bool)):
        return False
    try:
        return OPERATORS[operation](actual, expected)
    except TypeError:
        return False


class EventIndex:
    """Chronological lookups shared by all evaluation models."""

    def __init__(self, events):
        self.by_kind = {}
        for event in sorted(events, key=lambda item: (item.at, item.id)):
            self.by_kind.setdefault(event.kind, []).append(event)
        self.times = {kind: [event.at for event in values] for kind, values in self.by_kind.items()}

    def window(self, kind, start, end):
        times = self.times.get(kind, ())
        begin, finish = bisect_left(times, start), bisect_right(times, end)
        return self.by_kind.get(kind, ())[begin:finish]


class RuleEngine:
    def __init__(self, incident: Incident, minimum_reliability: float):
        self.incident = incident
        self.minimum_reliability = minimum_reliability
        self.variables = {f"incident.{name}": value for name, value in incident.fields.items()}
        self.variables["incident.line"] = incident.line

    def matches(self, selector: dict, indexed: EventIndex, candidate: Candidate | None = None) -> list[Event]:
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
        for event in indexed.window(selector["kind"], start, min(end, self.incident.at)):
            if event.reliability < self.minimum_reliability:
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
                if not selector.get("verify_lot_assignment") or self.material_assignment(indexed, event):
                    matches.append(event)
        return matches

    def material_assignment(self, indexed: EventIndex, observation: Event) -> Event | None:
        line, product, lot = (observation.value(field) for field in ("line", "product", "lot"))
        if not line or not product or not lot:
            return None
        matched = None
        for event in reversed(indexed.window("material_use", datetime.min.replace(tzinfo=timezone.utc), observation.at)):
            if matched and event.at < matched.at:
                break
            if (event.reliability < self.minimum_reliability or event.value("line") != line
                    or event.value("product") != product):
                continue
            if event.value("lot") != lot:
                return None
            matched = event
        return matched

    def join(self, candidate: Candidate, indexed: EventIndex) -> list[Candidate]:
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

    def candidates(self, templates: list[dict], indexed: EventIndex) -> list[Candidate]:
        results = []
        for template in templates:
            if "anchor" not in template:
                results.append(Candidate(template, {}, None))
                continue
            seen = set()
            next_anchor = None
            for anchor in reversed(self.matches(template["anchor"], indexed)):
                bindings = {name: anchor.value(field) for name, field in template["bind"].items()}
                if any(value is None for value in bindings.values()):
                    next_anchor = anchor
                    continue
                candidate = Candidate(template, bindings, anchor, next_anchor)
                for expanded in self.join(candidate, indexed):
                    if expanded.id not in seen:
                        results.append(expanded)
                        seen.add(expanded.id)
                next_anchor = anchor
        return results
