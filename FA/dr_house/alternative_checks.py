"""Test predictions that distinguish material-linked and line-linked explanations."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

from .data import Event, Incident
from .evidence import Hit
from .rule_engine import Candidate, EventIndex


@dataclass(frozen=True)
class Crossover:
    lot: str
    comparison_line: str
    outcome: str
    observations: dict[str, float]
    events: tuple[Event, ...]
    latest_switch: datetime


@dataclass(frozen=True)
class Check:
    expected: str
    status: str
    reason: str
    crossover: Crossover | None = None
    requires_follow_up: bool = False

    def as_dict(self) -> dict:
        result = {"id": "lot_crossover", "prediction": self.expected,
                  "status": self.status, "reason": self.reason, "priority": "decisive",
                  "requires_follow_up": self.requires_follow_up}
        if self.crossover:
            result.update(lot=self.crossover.lot, comparison_line=self.crossover.comparison_line,
                          outcome=self.crossover.outcome, observations=self.crossover.observations,
                          event_ids=[event.id for event in self.crossover.events])
        return result

    def hit(self, weight: float) -> Hit | None:
        if self.status not in {"supported", "contradicted"} or self.crossover is None:
            return None
        sign = 1 if self.status == "supported" else -1
        rule = {"id": "lot_crossover", "description": self.reason,
                "covers": ["high_scrap"] if sign > 0 else []}
        confidence = min(event.reliability for event in self.crossover.events)
        return Hit(rule, "hypothesis_test", self.crossover.events, sign * weight * confidence)


class CrossoverTests:
    def __init__(self, incident: Incident, index: EventIndex, settings: dict, floor: float):
        self.floor = floor
        self.incident = incident
        self.settings = settings
        self.product = incident.fields.get("product")
        self.window = timedelta(minutes=settings.get("window_min", 180))
        self.tolerance = timedelta(minutes=settings.get("max_switch_gap_min", 90))
        self.start = incident.at - timedelta(hours=settings.get("history_hours", 48))
        self.uses = self._by_line(index, "material_use")
        self.quality = self._by_line(index, "quality")
        self.changes = defaultdict(list)
        for kind in settings.get("confounders", ("maintenance", "restart", "setting_change")):
            for event in index.window(kind, self.start, incident.at):
                if event.reliability >= floor and event.value("line"):
                    self.changes[event.value("line")].append(event)
        self.results = self._build() if self.product and "high_scrap" in incident.symptoms else []

    def _by_line(self, index: EventIndex, kind: str) -> dict[str, list[Event]]:
        result = defaultdict(list)
        for event in index.window(kind, self.start, self.incident.at):
            if (event.reliability >= self.floor and event.value("product") == self.product
                    and event.value("line") and event.value("lot")):
                result[event.value("line")].append(event)
        return result

    def _periods(self, line: str, position: int) -> tuple[list[Event], list[Event]]:
        uses = self.uses[line]
        previous, change = uses[position - 1:position + 1]
        after_end = min(change.at + self.window, self.incident.at)
        following = uses[position + 1] if position + 1 < len(uses) else None
        before = []
        after = []
        for event in self.quality[line]:
            value = event.value("value")
            if type(value) not in (int, float) or not 0 <= value <= 100:
                continue
            lot = event.value("lot")
            if max(previous.at, change.at - self.window) <= event.at < change.at and lot == previous.value("lot"):
                before.append(event)
            if change.at <= event.at <= after_end and lot == change.value("lot") and (
                    following is None or event.at < following.at):
                after.append(event)
        return before, after

    def _test_pair(self, left: int, line: str, right: int) -> Crossover:
        target = self.incident.line
        a_before, a_after = self._periods(target, left)
        b_before, b_after = self._periods(line, right)
        periods = (a_before, a_after, b_before, b_after)
        names = ("affected_before", "affected_after", "comparison_before", "comparison_after")
        observations = {name: median(event.value("value") for event in events)
                        for name, events in zip(names, periods) if events}
        assignments = self.uses[target][left-1:left+1] + self.uses[line][right-1:right+1]
        samples = [event for events in periods for event in events]
        events = tuple(assignments + samples)
        outcome = self._classify(periods, observations, target, line)
        return Crossover(assignments[0].value("lot"), line, outcome, observations, events,
                         max(assignments[1].at, assignments[3].at))

    def _classify(self, periods, observations, target, line) -> str:
        if any(len(events) < self.settings.get("min_samples", 1) for events in periods):
            return "missing_comparable_quality"
        samples = [event for events in periods for event in events]
        for field in ("recipe", "mode"):
            known = {event.value(field) for event in samples if event.value(field) is not None}
            if len(known) > 1:
                return "different_operating_conditions"
        for check_line, before, after in ((target, periods[0], periods[1]), (line, periods[2], periods[3])):
            if any(before[0].at <= event.at <= after[-1].at for event in self.changes[check_line]):
                return "concurrent_process_change"
        a0, a1, b0, b1 = observations.values()
        high = self.settings.get("scrap_high", 5)
        low = self.settings.get("scrap_normal", 2)
        if a0 < high or b0 > low:
            return "baseline_not_distinguishable"
        if a1 <= low and b1 >= high:
            return "follows_lot"
        if a1 >= high and b1 <= low:
            return "stays_on_line"
        return "mixed_observations"

    def _switches(self, line: str):
        for position, (previous, current) in enumerate(zip(self.uses[line], self.uses[line][1:]), 1):
            if previous.at < current.at and previous.value("lot") != current.value("lot"):
                yield position, previous, current

    def _build(self) -> list[Crossover]:
        results = []
        target = self.incident.line
        reversed_swaps = defaultdict(list)
        for line in self.uses:
            if line != target:
                for position, previous, current in self._switches(line):
                    reversed_swaps[current.value("lot"), previous.value("lot")].append((line, position, current.at))
        for left, before, after in self._switches(target):
            matched_lines = set()
            for line, right, at in reversed_swaps[before.value("lot"), after.value("lot")]:
                if abs(at - after.at) <= self.tolerance:
                    results.append(self._test_pair(left, line, right))
                    matched_lines.add(line)
            for line, observations in self.quality.items():
                if line == target or line in matched_lines:
                    continue
                untraced = next((event for event in observations if event.value("lot") == before.value("lot")
                                 and after.at <= event.at <= after.at + self.window), None)
                if untraced:
                    results.append(Crossover(before.value("lot"), line, "missing_receiving_assignment",
                                             {}, (before, after, untraced), after.at))
        return results

    def check(self, candidate: Candidate) -> Check | None:
        role = candidate.template.get("crossover_role")
        if role is None:
            return None
        expected = "follows_lot" if role == "material" else "stays_on_line"
        matches = [test for test in self.results if role != "material" or candidate.bindings.get("lot") == test.lot]
        if not matches:
            return Check(expected, "inconclusive", "No comparable lot exchange with both production lines was found.")
        decisive = {test.outcome for test in matches} & {"follows_lot", "stays_on_line"}
        if len(decisive) > 1:
            return Check(expected, "inconclusive", "Comparable exchanges produced conflicting outcomes.", requires_follow_up=True)
        best = max(matches, key=lambda test: (test.outcome in decisive, test.latest_switch, test.comparison_line))
        if not decisive:
            reason = best.outcome.replace("_", " ")
            return Check(expected, "inconclusive", f"The exchange could not distinguish the causes: {reason}.", best, True)
        follows = best.outcome == "follows_lot"
        reason = (f"After the exchange, high scrap followed lot {best.lot} from {self.incident.line} to {best.comparison_line}."
                  if follows else f"After the exchange, high scrap stayed on {self.incident.line} while lot {best.lot} ran normally on {best.comparison_line}.")
        return Check(expected, "supported" if best.outcome == expected else "contradicted", reason, best)
