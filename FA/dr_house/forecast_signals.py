from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta

from .data import Event


def sensor_trends(events: list[Event], cutoff: datetime, profile: dict, source_floor: float) -> dict:
    start = cutoff - timedelta(minutes=profile["lookback_min"])
    metrics = profile["rise_per_hour"]
    by_metric = defaultdict(lambda: defaultdict(list))
    for event in events:
        metric, value = event.value("metric"), event.value("value")
        if (event.kind == "sensor" and metric in metrics and start <= event.at <= cutoff
                and event.reliability >= source_floor and type(value) in (int, float)):
            by_metric[metric][event.at].append(event)
    trends = {}
    for sensor, threshold in metrics.items():
        readings = []
        for _, records in sorted(by_metric[sensor].items()):
            strongest = max(records, key=lambda event: (event.reliability, event.id))
            if all(event.value("value") == strongest.value("value") or event.reliability < strongest.reliability
                   for event in records):
                readings.append(strongest)
        if len(readings) < profile.get("min_samples", 3):
            continue
        hours = [(event.at - start).total_seconds() / 3600 for event in readings]
        if hours[-1] - hours[0] < profile["lookback_min"] / 120:
            continue
        if cutoff - readings[-1].at > timedelta(minutes=profile.get("max_staleness_min", 45)):
            continue
        values = [event.value("value") for event in readings]
        average_time, average_value = math.fsum(hours) / len(hours), math.fsum(values) / len(values)
        slope = (math.fsum((t - average_time) * (v - average_value) for t, v in zip(hours, values))
                 / math.fsum((t - average_time) ** 2 for t in hours))
        trends[sensor] = {"slope_per_hour": round(slope, 4), "rise_threshold": threshold,
                          "rising": slope >= threshold, "events": [event.id for event in readings]}
    return trends


def interval(successes: int, count: int) -> list[float] | None:
    if not count:
        return None
    z = 1.96
    p = successes / count
    center = (p + z*z/(2*count)) / (1 + z*z/count)
    margin = z * math.sqrt((p*(1-p) + z*z/(4*count)) / count) / (1 + z*z/count)
    return [round(max(0, center - margin), 4), round(min(1, center + margin), 4)]
