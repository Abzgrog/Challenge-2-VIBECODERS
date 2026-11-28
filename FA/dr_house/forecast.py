from __future__ import annotations

import math
from datetime import timedelta

from .data import Event, timestamp


def sensor_trends(events: list[Event], cutoff, profile: dict, source_floor: float) -> dict:
    start = cutoff - timedelta(minutes=profile["lookback_min"])
    trends = {}
    for sensor, threshold in profile["rise_per_hour"].items():
        readings = {}
        for event in events:
            value = event.value("value")
            if (event.kind == "sensor" and event.value("metric") == sensor
                    and start <= event.at <= cutoff and event.reliability >= source_floor
                    and isinstance(value, (int, float)) and not isinstance(value, bool)):
                previous = readings.get(event.at)
                if previous is None or previous.reliability <= event.reliability:
                    readings[event.at] = event
        readings = sorted(readings.values(), key=lambda event: event.at)
        if len(readings) < profile.get("min_samples", 3):
            continue
        hours = [(event.at - start).total_seconds() / 3600 for event in readings]
        if hours[-1] - hours[0] < profile["lookback_min"] / 120:
            continue
        if cutoff - readings[-1].at > timedelta(minutes=profile.get("max_staleness_min", 45)):
            continue
        values = [event.value("value") for event in readings]
        average_time, average_value = sum(hours) / len(hours), sum(values) / len(values)
        slope = (sum((t - average_time) * (v - average_value) for t, v in zip(hours, values))
                 / sum((t - average_time) ** 2 for t in hours))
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


def forecast(events: list[Event], request: dict, catalog: dict) -> dict:
    cutoff = timestamp(request["at"])
    asset = str(request["asset"])
    mode = request["mode"]
    if not asset or not mode:
        raise ValueError("Forecast asset and operating mode are required")
    source_floor = catalog.get("diagnosis", {}).get("minimum_reliability", .5)
    episodes = {}
    for event in events:
        episode = event.value("episode")
        if episode is not None:
            episodes.setdefault(episode, []).append(event)
    live = [event for event in events if event.value("asset") == asset and event.value("mode") == mode
            and event.value("episode") is None]
    estimates = []
    for profile in catalog.get("forecasts", []):
        horizon = timedelta(hours=profile["horizon_hours"])
        current = sensor_trends(live, cutoff, profile, source_floor)
        known_signature = len(current) == len(profile["rise_per_hour"])
        signature = tuple(trend["rising"] for trend in current.values())
        historical = []
        last_interval_end = None
        episode_markers = [event for event in events if event.kind == "forecast_episode"
                           and event.value("asset") == asset and event.value("mode") == mode
                           and event.value("episode") is not None and event.reliability >= source_floor]
        seen_episodes = set()
        for marker in episode_markers:
            episode_id = marker.value("episode")
            end = marker.at + horizon
            start = marker.at - timedelta(minutes=profile["lookback_min"])
            if (episode_id in seen_episodes or end >= cutoff or not marker.value("observed_until")
                    or timestamp(marker.value("observed_until")) < end
                    or (last_interval_end is not None and start <= last_interval_end)):
                continue
            matching_events = [event for event in episodes[episode_id]
                               if event.value("asset") == asset and event.value("mode") == mode]
            prior = sensor_trends(matching_events, marker.at, profile, source_floor)
            if len(prior) != len(profile["rise_per_hour"]):
                continue
            failures = [event for event in matching_events if event.kind == "failure"
                        and event.value("failure_type") == profile["failure_type"]
                        and marker.at < event.at <= end]
            if any(event.reliability < source_floor for event in failures):
                continue
            historical.append((tuple(trend["rising"] for trend in prior.values()), bool(failures)))
            seen_episodes.add(episode_id)
            last_interval_end = end
        comparable = [failed for pattern, failed in historical if known_signature and pattern == signature]
        count, failures = len(comparable), sum(comparable)
        minimum = profile.get("min_history", 10)
        risk = failures / count if count >= minimum else None
        baseline = (sum(failed for _, failed in historical) / len(historical)
                    if len(historical) >= minimum else None)
        if not known_signature:
            status = "missing_sensor_data"
        elif risk is None:
            status = "insufficient_history"
        elif risk >= profile.get("alert_rate", .4):
            status = "elevated_risk"
        else:
            status = "no_elevated_risk_detected"
        estimates.append({"failure_type": profile["failure_type"], "status": status,
                          "horizon_hours": profile["horizon_hours"], "sensor_trends": current,
                          "comparable_incidents": count, "failures_after_comparable_incidents": failures,
                          "historical_frequency": round(risk, 4) if risk is not None else None,
                          "frequency_interval_95": interval(failures, count) if risk is not None else None,
                          "baseline_frequency": round(baseline, 4) if baseline is not None else None,
                          "history_size": len(historical)})
    return {"asset": asset, "mode": mode, "as_of": cutoff.isoformat(), "forecasts": estimates}
