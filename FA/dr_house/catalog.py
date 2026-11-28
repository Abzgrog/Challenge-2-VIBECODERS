from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from .data import finite_number, probability
from .evidence import MODELS
from .rule_engine import OPERATORS


DEFAULT_CATALOG = Path(__file__).with_name("catalog.yaml")


def validate_catalog(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Catalog must be an object")
    data = deepcopy(data)
    templates = data.get("templates")
    if not isinstance(templates, list) or not templates:
        raise ValueError("The catalog needs at least one hypothesis template")
    unique_ids(templates, "Hypothesis templates")
    settings = data.setdefault("diagnosis", {})
    if not isinstance(settings, dict):
        raise ValueError("diagnosis settings must be an object")
    for name in ("minimum_reliability", "minimum_coverage"):
        if name in settings:
            settings[name] = probability(settings[name], name)
    for name in ("minimum_evidence_score", "minimum_margin"):
        if name in settings:
            settings[name] = bounded(settings[name], name, 0)
    integer(settings.get("max_key_evidence_checks", 40), "Key evidence checks", 1)
    if "lot_crossover" in settings:
        validate_crossover(settings["lot_crossover"])
    for template in templates:
        validate_template(template)
    profiles = data.get("forecasts", [])
    unique_ids(profiles, "Forecast profiles", key="failure_type")
    for profile in profiles:
        validate_forecast(profile)
    return data


def unique_ids(items, label: str, key: str = "id") -> set[str]:
    if not isinstance(items, list):
        raise ValueError(f"{label} must be a list")
    ids = set()
    for item in items:
        value = item.get(key) if isinstance(item, dict) else None
        if not isinstance(value, str) or not value.strip() or value in ids:
            raise ValueError(f"{label} must have unique, non-empty {key} values")
        ids.add(value)
    return ids


def bounded(value, label: str, minimum: float, maximum: float | None = None) -> float:
    number = finite_number(value, label)
    if number < minimum or (maximum is not None and number > maximum):
        raise ValueError(f"{label} is outside its allowed range")
    return number


def integer(value, label: str, minimum: int) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{label} must be an integer of at least {minimum}")


def validate_crossover(settings: dict) -> None:
    if not isinstance(settings, dict):
        raise ValueError("lot_crossover must be an object")
    for key in ("history_hours", "window_min", "max_switch_gap_min", "weight"):
        if key in settings:
            settings[key] = bounded(settings[key], key, 0.001)
    integer(settings.get("min_samples", 1), "Crossover minimum samples", 1)
    normal = bounded(settings.get("scrap_normal", 2), "Normal scrap percentage", 0, 100)
    high = bounded(settings.get("scrap_high", 5), "High scrap percentage", 0, 100)
    if normal >= high:
        raise ValueError("High scrap threshold must exceed the normal scrap threshold")
    settings.update(scrap_normal=normal, scrap_high=high)
    if "confounders" in settings and (not isinstance(settings["confounders"], list)
            or any(not isinstance(kind, str) or not kind for kind in settings["confounders"])):
        raise ValueError("Crossover confounders must be a list of event kinds")


def comparison(value, label: str) -> None:
    if (not isinstance(value, (list, tuple)) or len(value) != 3
            or not isinstance(value[0], str) or not isinstance(value[1], str) or value[1] not in OPERATORS):
        raise ValueError(f"Invalid comparison in {label}")
    if value[1] == "in" and not isinstance(value[2], (list, tuple, str)):
        raise ValueError(f"The 'in' comparison needs a collection in {label}")


def validate_selector(selector, origins: set[str], label: str) -> None:
    if not isinstance(selector, dict) or not isinstance(selector.get("kind"), str) or not selector["kind"]:
        raise ValueError(f"Missing selector kind in {label}")
    if selector.get("relative_to", "incident") not in origins:
        raise ValueError(f"Unknown time reference in {label}")
    start = finite_number(selector.get("from_min", -1440), label)
    end = finite_number(selector.get("to_min", 0), label)
    if start > end:
        raise ValueError(f"Inverted time window in {label}")
    for field in ("from_min", "to_min"):
        if field in selector:
            selector[field] = float(selector[field])
    for key in ("where", "context"):
        checks = selector.get(key, [])
        if not isinstance(checks, list):
            raise ValueError(f"{key} comparisons must be a list in {label}")
        for check in checks:
            comparison(check, label)


def validate_template(template: dict) -> None:
    label = template["id"]
    if not isinstance(template.get("label"), str):
        raise ValueError(f"Missing label for {label}")
    role = template.get("crossover_role")
    if role not in (None, "material", "line"):
        raise ValueError(f"Unknown crossover role in {label}")
    rules = template.get("rules", [])
    links = template.get("cross_links", [])
    joins = template.get("joins", [])
    tests = template.get("tests", [])
    ids = unique_ids(rules, f"Rules in {label}")
    link_ids = unique_ids(links, f"Cross-links in {label}")
    test_ids = unique_ids(tests, f"Tests in {label}")
    if ids & link_ids or (ids | link_ids) & test_ids:
        raise ValueError(f"Rule and cross-link IDs must be distinct in {label}")
    unique_ids(joins, f"Joins in {label}")
    origins = {"incident"}
    columns = template.get("bind", {})
    if "anchor" in template:
        validate_selector(template["anchor"], origins, label)
        if not isinstance(columns, dict) or not columns or not all(isinstance(field, str) for field in columns.values()):
            raise ValueError(f"Entity bindings required in {label}")
        origins.add("anchor")
    elif joins or columns:
        raise ValueError(f"Joins and bindings require an anchor in {label}")
    if role == "material" and "lot" not in columns:
        raise ValueError(f"Material crossover requires a lot binding in {label}")
    bound = set(columns)
    for join in joins:
        validate_selector(join.get("select"), origins, label)
        keys = join.get("bind", {})
        if (join["id"] in origins or not isinstance(keys, dict) or bound.intersection(keys)
                or not all(isinstance(field, str) for field in keys.values())):
            raise ValueError(f"Overlapping or invalid join bindings in {label}")
        bound.update(keys)
        origins.add(join["id"])
    for rule in rules:
        if rule.get("model") not in MODELS or not isinstance(rule.get("description"), str):
            raise ValueError(f"Unknown model or missing rule description in {label}")
        rule["weight"] = finite_number(rule.get("weight"), f"Rule weight in {label}")
        validate_selector(rule.get("select"), origins, label)
    for link in links:
        required = link.get("requires")
        if not isinstance(required, list) or not required or not set(required).issubset(ids):
            raise ValueError(f"Invalid cross-link in {label}")
        if not isinstance(link.get("description"), str):
            raise ValueError(f"Missing cross-link description in {label}")
        link["weight"] = bounded(link.get("weight"), f"Cross-link weight in {label}", 0.001)
    for condition in template.get("requires", []):
        validate_selector(condition.get("select"), origins, label)
        comparison(condition.get("assert"), label)
        if not isinstance(condition.get("description"), str):
            raise ValueError(f"Missing required-condition description in {label}")
    for test in tests:
        validate_selector(test.get("select"), origins, label)
        comparison(test.get("assert"), label)
        if not isinstance(test.get("description"), str):
            raise ValueError(f"Missing prediction description in {label}")
        test["weight"] = bounded(test.get("weight", 0), f"Test weight in {label}", 0)


def validate_forecast(profile: dict) -> None:
    for key in ("lookback_min", "horizon_hours"):
        profile[key] = bounded(profile.get(key), key, 0.001)
    profile["max_staleness_min"] = bounded(profile.get("max_staleness_min", 45), "Forecast staleness", 0)
    profile["alert_rate"] = probability(profile.get("alert_rate", .4), "Forecast alert rate")
    integer(profile.get("min_samples", 3), "Forecast sample count", 2)
    integer(profile.get("min_history", 10), "Forecast history count", 1)
    slopes = profile.get("rise_per_hour")
    if not isinstance(slopes, dict) or not slopes or any(not isinstance(key, str) or not key for key in slopes):
        raise ValueError("Forecast needs named sensor thresholds")
    profile["rise_per_hour"] = {key: finite_number(value, f"Threshold for {key}") for key, value in slopes.items()}
