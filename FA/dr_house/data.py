from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def timestamp(value: str) -> datetime:
    return local_timestamp(value).astimezone(timezone.utc)


def local_timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Timestamps must be ISO 8601 strings with a time zone")
    clean = value.strip()
    result = datetime.fromisoformat(clean[:-1] + "+00:00" if clean.endswith("Z") else clean)
    if result.tzinfo is None:
        raise ValueError(f"Time zone required: {value}")
    return result


def probability(value: Any, label: str) -> float:
    result = finite_number(value, label)
    if not math.isfinite(result) or not 0 <= result <= 1:
        raise ValueError(f"{label} must be between 0 and 1")
    return result


def finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a number")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} must be a number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def scalar(value: Any) -> Any:
    if not isinstance(value, str):
        if value is not None and type(value) not in (bool, int, float):
            raise ValueError("Event fields must be strings, numbers, booleans or null")
        if type(value) is float and not math.isfinite(value):
            raise ValueError("Event fields must be finite")
        return value
    stripped = value.strip()
    if not stripped:
        return None
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        return stripped
    if isinstance(parsed, float) and not math.isfinite(parsed):
        raise ValueError(f"Non-finite value: {value}")
    return parsed if isinstance(parsed, (bool, int, float)) else stripped


@dataclass(frozen=True)
class Event:
    id: str
    at: datetime
    kind: str
    source: str
    reliability: float
    fields: dict

    def value(self, field: str) -> Any:
        if field in {"id", "kind", "source", "reliability"}:
            return getattr(self, field)
        return self.fields.get(field)

    def evidence(self) -> dict:
        return {"id": self.id, "at": self.at.isoformat(), "kind": self.kind,
                "source": self.source, "reliability": self.reliability,
                "fields": self.fields}


@dataclass(frozen=True)
class Incident:
    at: datetime
    line: str
    symptoms: dict[str, float]
    fields: dict
    starting_hypothesis: str | None

    @classmethod
    def from_dict(cls, data: dict) -> Incident:
        if not isinstance(data, dict):
            raise ValueError("incident must be an object")
        symptoms = data.get("symptoms", {})
        if isinstance(symptoms, list):
            if any(not isinstance(name, str) for name in symptoms):
                raise ValueError("Symptom IDs must be strings")
            symptoms = dict.fromkeys(symptoms, 1)
        if not isinstance(symptoms, dict) or any(not isinstance(key, str) or not key.strip() for key in symptoms):
            raise ValueError("symptoms must contain non-empty symptom IDs")
        weights = {key: finite_number(value, f"Weight for {key}") for key, value in symptoms.items()}
        if not weights or any(w <= 0 for w in weights.values()):
            raise ValueError("Provide at least one symptom with a positive weight")
        line = identifier(data.get("line"), "Incident line")
        if not line:
            raise ValueError("Incident line is required")
        local_time = local_timestamp(data.get("at"))
        context = {**data, "local_hour": local_time.hour, "weekday": local_time.isoweekday()}
        context["product"] = identifier(data.get("product"), "Incident product")
        starting = identifier(data.get("starting_hypothesis"), "Starting hypothesis")
        return cls(local_time.astimezone(timezone.utc), line, weights, context, starting)


def identifier(value: Any, label: str) -> str | None:
    if value is None:
        return None
    if type(value) not in (str, int):
        raise ValueError(f"{label} must be text or an integer identifier")
    return str(value).strip() or None


def parse_events(rows: list[dict]) -> list[Event]:
    events = []
    ids = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each event must be an object")
        event_id = identifier(row.get("id"), "Event ID")
        kind = identifier(row.get("kind"), "Event kind")
        source = identifier(row.get("source"), "Event source")
        if not event_id or not kind or not source or event_id in ids:
            raise ValueError(f"Each event needs a unique id, kind and source: {event_id!r}")
        ids.add(event_id)
        fields = {}
        for key, value in row.items():
            if key in {"id", "at", "kind", "source", "reliability"}:
                continue
            fields[key] = identifier(value, key) if key in {
                "line", "lot", "asset", "zone", "episode", "product", "mode", "recipe"
            } else scalar(value)
        if kind == "quality" and fields.get("produced") is not None and fields.get("scrap") is not None:
            produced, scrap = fields["produced"], fields["scrap"]
            if type(produced) is not int or type(scrap) is not int or not 0 <= scrap <= produced or produced == 0:
                raise ValueError(f"Invalid produced/scrap counts for {event_id}")
            fields["value"] = 100 * scrap / produced
        if kind == "quality" and fields.get("value") is not None:
            fields["value"] = finite_number(fields["value"], f"Scrap percentage for {event_id}")
            if not 0 <= fields["value"] <= 100:
                raise ValueError(f"Scrap percentage for {event_id} must be between 0 and 100")
        reliability = row.get("reliability")
        events.append(Event(event_id, timestamp(row.get("at")), kind, source,
                            probability(1 if reliability in (None, "") else reliability,
                                        f"Reliability for {event_id}"), fields))
    return sorted(events, key=lambda event: (event.at, event.id))


def read_csv_files(paths: list[Path]) -> list[dict]:
    rows = []
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            header = reader.fieldnames or []
            if len(set(header)) != len(header) or any(not name.strip() for name in header):
                raise ValueError(f"{path}: CSV column names must be unique and non-empty")
            if not {"id", "at", "kind", "source"}.issubset(header):
                raise ValueError(f"{path}: CSV needs id, at, kind and source columns")
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f"{path}:{reader.line_num}: CSV row has the wrong number of fields")
                rows.append(row)
    return rows


def read_config(path: Path) -> dict:
    content = path.read_text(encoding="utf-8-sig")
    try:
        result = json.loads(content)
    except json.JSONDecodeError as exc:
        if path.suffix.lower() not in {".yml", ".yaml"}:
            raise
        try:
            import yaml
        except ImportError:
            raise ValueError("Install PyYAML for block-style YAML, or use the bundled JSON-style YAML") from exc
        result = yaml.safe_load(content)
    if not isinstance(result, dict):
        raise ValueError(f"{path}: expected an object")
    return result
