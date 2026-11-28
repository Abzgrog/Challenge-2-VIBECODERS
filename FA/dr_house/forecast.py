"""Equipment failure forecast from comparable historical episodes.

The live sensor trend of an asset is reduced to a pattern of rising / not rising
sensors. Completed historical episodes for the same asset and operating mode are
reduced the same way at the moment their marker was set. The forecast is the
failure frequency within the horizon among episodes with the same pattern,
with a Wilson 95 % interval for that sample.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from .data import Event, timestamp

WILSON_Z = 1.96  # two-sided 95 %


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _ols_slope(xs: list[float], ys: list[float]) -> float:
    """Least-squares slope of ys over xs. Caller guarantees xs are not all equal."""
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    return (sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
            / sum((x - mean_x) ** 2 for x in xs))


def sensor_trends(events: list[Event], cutoff: datetime, profile: dict, source_floor: float) -> dict:
    """Linear trend per profile sensor over ``lookback_min`` minutes before ``cutoff``.

    Only numeric ``sensor`` readings at or above ``source_floor`` reliability count.
    For duplicate timestamps the most reliable reading wins. A sensor is left out
    of the result (treated as missing) when it has fewer than ``min_samples``
    readings, they span less than half the lookback window, or the newest one is
    older than ``max_staleness_min``. Callers pre-filter ``events`` by asset/mode.
    """
    lookback = timedelta(minutes=profile["lookback_min"])
    start = cutoff - lookback
    max_staleness = timedelta(minutes=profile.get("max_staleness_min", 45))
    trends = {}
    for sensor, threshold in profile["rise_per_hour"].items():
        by_time: dict[datetime, Event] = {}
        for event in events:
            if (event.kind == "sensor" and event.value("metric") == sensor
                    and start <= event.at <= cutoff and event.reliability >= source_floor
                    and _is_number(event.value("value"))):
                previous = by_time.get(event.at)
                if previous is None or previous.reliability <= event.reliability:
                    by_time[event.at] = event
        readings = sorted(by_time.values(), key=lambda event: event.at)
        if len(readings) < profile.get("min_samples", 3):
            continue
        if readings[-1].at - readings[0].at < lookback / 2:
            continue  # also guarantees distinct timestamps, so the slope is defined
        if cutoff - readings[-1].at > max_staleness:
            continue
        hours = [(event.at - start).total_seconds() / 3600 for event in readings]
        slope = _ols_slope(hours, [event.value("value") for event in readings])
        trends[sensor] = {"slope_per_hour": round(slope, 4), "rise_threshold": threshold,
                          "rising": slope >= threshold, "events": [event.id for event in readings]}
    return trends


def interval(successes: int, count: int) -> list[float] | None:
    """Wilson score 95 % interval for ``successes`` out of ``count``; ``None`` for no sample."""
    if count <= 0:
        return None
    z2 = WILSON_Z ** 2
    p = successes / count
    denominator = 1 + z2 / count
    center = (p + z2 / (2 * count)) / denominator
    margin = WILSON_Z * math.sqrt(p * (1 - p) / count + z2 / (4 * count ** 2)) / denominator
    return [round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4)]


def _pattern(trends: dict, profile: dict) -> tuple[bool, ...] | None:
    """Rising flags in profile sensor order, or ``None`` if any sensor is missing."""
    if any(sensor not in trends for sensor in profile["rise_per_hour"]):
        return None
    return tuple(trends[sensor]["rising"] for sensor in profile["rise_per_hour"])


def _history(markers: list[Event], episodes: dict[str, list[Event]], cutoff: datetime,
             profile: dict, source_floor: float) -> list[tuple[tuple[bool, ...], bool]]:
    """(pattern, failed) for each usable historical episode.

    An episode is usable when its horizon ended before ``cutoff``, ``observed_until``
    covers the whole horizon, all profile sensors have a trend at the marker, any
    target failure in the horizon is reliable, and its window
    ``[marker - lookback, marker + horizon]`` does not overlap an earlier accepted
    episode. Markers are processed in time order, so the selection is greedy.
    """
    lookback = timedelta(minutes=profile["lookback_min"])
    horizon = timedelta(hours=profile["horizon_hours"])
    history = []
    seen: set[str] = set()
    last_end = None
    for marker in markers:
        episode_id = marker.value("episode")
        end = marker.at + horizon
        observed_until = marker.value("observed_until")
        if (episode_id in seen or end >= cutoff or not observed_until
                or timestamp(str(observed_until)) < end
                or (last_end is not None and marker.at - lookback <= last_end)):
            continue
        members = episodes.get(episode_id, [])
        pattern = _pattern(sensor_trends(members, marker.at, profile, source_floor), profile)
        if pattern is None:
            continue
        failures = [event for event in members if event.kind == "failure"
                    and event.value("failure_type") == profile["failure_type"]
                    and marker.at < event.at <= end]
        if any(event.reliability < source_floor for event in failures):
            continue  # uncertain label
        history.append((pattern, bool(failures)))
        seen.add(episode_id)
        last_end = end
    return history


def _status(pattern, risk: float | None, profile: dict) -> str:
    if pattern is None:
        return "missing_sensor_data"
    if risk is None:
        return "insufficient_history"
    return "elevated_risk" if risk >= profile.get("alert_rate", .4) else "no_elevated_risk_detected"


def forecast(events: list[Event], request: dict, catalog: dict) -> dict:
    """Failure forecast for ``request`` (``at``, ``asset``, ``mode``) per catalog profile.

    Live readings are events of the asset/mode without an ``episode``; historical
    ones carry an ``episode`` id shared with a ``forecast_episode`` marker.
    ``historical_frequency`` and its interval are reported only when at least
    ``min_history`` comparable episodes exist; ``baseline_frequency`` uses all
    usable episodes regardless of pattern.
    """
    asset, mode = request.get("asset"), request.get("mode")
    if asset in (None, "") or mode in (None, ""):
        raise ValueError("Forecast asset and operating mode are required")
    cutoff = timestamp(request.get("at"))
    asset, mode = str(asset), str(mode)
    source_floor = catalog.get("diagnosis", {}).get("minimum_reliability", .5)

    scoped = [event for event in events
              if str(event.value("asset")) == asset and str(event.value("mode")) == mode]
    live = [event for event in scoped if event.value("episode") is None]
    episodes: dict[str, list[Event]] = {}
    for event in scoped:
        if event.value("episode") is not None:
            episodes.setdefault(event.value("episode"), []).append(event)
    markers = sorted((event for event in scoped if event.kind == "forecast_episode"
                      and event.value("episode") is not None and event.reliability >= source_floor),
                     key=lambda event: (event.at, event.id))

    estimates = []
    for profile in catalog.get("forecasts", []):
        current = sensor_trends(live, cutoff, profile, source_floor)
        pattern = _pattern(current, profile)
        history = _history(markers, episodes, cutoff, profile, source_floor)
        comparable = [failed for past, failed in history if pattern is not None and past == pattern]
        count, failures = len(comparable), sum(comparable)
        minimum = profile.get("min_history", 10)
        risk = failures / count if count >= minimum else None
        baseline = sum(failed for _, failed in history) / len(history) if len(history) >= minimum else None
        estimates.append({"failure_type": profile["failure_type"], "status": _status(pattern, risk, profile),
                          "horizon_hours": profile["horizon_hours"], "sensor_trends": current,
                          "comparable_incidents": count, "failures_after_comparable_incidents": failures,
                          "historical_frequency": round(risk, 4) if risk is not None else None,
                          "frequency_interval_95": interval(failures, count) if risk is not None else None,
                          "baseline_frequency": round(baseline, 4) if baseline is not None else None,
                          "history_size": len(history)})
    return {"asset": asset, "mode": mode, "as_of": cutoff.isoformat(), "forecasts": estimates}
