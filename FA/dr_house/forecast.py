from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from .data import Event, identifier, timestamp
from .forecast_signals import interval, sensor_trends


def historical_sample(episodes: dict[str, list[Event]], cutoff: datetime,
                      profile: dict, source_floor: float) -> tuple[list[tuple[tuple[bool, ...], bool]], dict]:
    horizon = timedelta(hours=profile["horizon_hours"])
    lookback = timedelta(minutes=profile["lookback_min"])
    markers = sorted(
        (event for events in episodes.values() for event in events if event.kind == "forecast_episode"),
        key=lambda event: (event.at, -event.reliability, event.id),
    )
    samples = []
    excluded = Counter()
    used = set()
    last_used_end = None
    for marker in markers:
        episode_id = marker.value("episode")
        end = marker.at + horizon
        if end > cutoff:
            excluded["horizon_not_complete"] += 1
            continue
        if marker.reliability < source_floor:
            excluded["unreliable_episode_marker"] += 1
            continue
        if episode_id in used:
            excluded["duplicate_episode"] += 1
            continue
        if last_used_end is not None and marker.at - lookback <= last_used_end:
            excluded["overlapping_episode"] += 1
            continue
        try:
            if timestamp(marker.value("observed_until")) < end:
                excluded["incomplete_follow_up"] += 1
                continue
        except (ValueError, TypeError, OverflowError):
            excluded["invalid_follow_up"] += 1
            continue
        events = episodes[episode_id]
        trends = sensor_trends(events, marker.at, profile, source_floor)
        if len(trends) != len(profile["rise_per_hour"]):
            excluded["insufficient_sensor_data"] += 1
            continue
        failures = [event for event in events if event.kind == "failure"
                    and event.value("failure_type") == profile["failure_type"]
                    and marker.at < event.at <= end]
        confirmed = any(event.reliability >= source_floor for event in failures)
        if failures and not confirmed:
            excluded["uncertain_outcome"] += 1
            continue
        samples.append((signature(trends, profile), confirmed))
        used.add(episode_id)
        last_used_end = end
    return samples, dict(excluded)


def signature(trends: dict, profile: dict) -> tuple[bool, ...]:
    return tuple(trends[name]["rising"] for name in profile["rise_per_hour"])


def summarize(profile: dict, live: list[Event], episodes: dict, cutoff: datetime, floor: float) -> dict:
    trends = sensor_trends(live, cutoff, profile, floor)
    missing = sorted(set(profile["rise_per_hour"]) - trends.keys())
    historical, excluded = historical_sample(episodes, cutoff, profile, floor)
    comparable = []
    if not missing:
        current = signature(trends, profile)
        comparable = [failed for pattern, failed in historical if pattern == current]
    count, failures = len(comparable), sum(comparable)
    minimum = profile.get("min_history", 10)
    risk = failures / count if count >= minimum else None
    baseline = sum(failed for _, failed in historical) / len(historical) if len(historical) >= minimum else None
    if missing:
        status = "missing_sensor_data"
    elif risk is None:
        status = "insufficient_history"
    elif risk >= profile.get("alert_rate", .4):
        status = "elevated_risk"
    else:
        status = "no_elevated_risk_detected"
    return {
        "failure_type": profile["failure_type"], "status": status, "horizon_hours": profile["horizon_hours"],
        "sensor_trends": trends, "missing_sensors": missing, "comparable_incidents": count,
        "failures_after_comparable_incidents": failures,
        "historical_frequency": round(risk, 4) if risk is not None else None,
        "frequency_interval_95": interval(failures, count) if risk is not None else None,
        "baseline_frequency": round(baseline, 4) if baseline is not None else None,
        "history_size": len(historical), "excluded_episodes": excluded,
    }


def forecast(events: list[Event], request: dict, catalog: dict) -> dict:
    if not isinstance(request, dict):
        raise ValueError("request must be an object")
    cutoff = timestamp(request.get("at"))
    asset = identifier(request.get("asset"), "Forecast asset")
    mode = identifier(request.get("mode"), "Operating mode")
    if not asset or not mode:
        raise ValueError("Forecast asset and operating mode are required")
    floor = catalog.get("diagnosis", {}).get("minimum_reliability", .5)
    episodes = defaultdict(list)
    live = []
    for event in events:
        if event.at > cutoff or event.value("asset") != asset or event.value("mode") != mode:
            continue
        episode = event.value("episode")
        if episode is None:
            live.append(event)
        else:
            episodes[episode].append(event)
    forecasts = [summarize(profile, live, episodes, cutoff, floor)
                 for profile in catalog.get("forecasts", [])]
    return {"asset": asset, "mode": mode, "as_of": cutoff.isoformat(), "forecasts": forecasts}
