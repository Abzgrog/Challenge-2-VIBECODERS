from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Timestamps must be ISO 8601 strings with a time zone")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError(f"Time zone required: {value}")
    return result.astimezone(timezone.utc)


def probability(value: Any, label: str) -> float:
    result = float(value)
    if not math.isfinite(result) or not 0 <= result <= 1:
        raise ValueError(f"{label} must be between 0 and 1")
    return result


def scalar(value: Any) -> Any:
    if not isinstance(value, str):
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
        symptoms = data.get("symptoms", {})
        if isinstance(symptoms, list):
            symptoms = dict.fromkeys(symptoms, 1)
        weights = {key: float(value) for key, value in symptoms.items()}
        if not weights or any(not math.isfinite(w) or w <= 0 for w in weights.values()):
            raise ValueError("Provide at least one symptom with a positive weight")
        if not data.get("line"):
            raise ValueError("Incident line is required")
        local_time = datetime.fromisoformat(data["at"].replace("Z", "+00:00"))
        context = {**data, "local_hour": local_time.hour, "weekday": local_time.isoweekday()}
        return cls(timestamp(data["at"]), str(data["line"]), weights, context,
                   data.get("starting_hypothesis"))


def parse_events(rows: list[dict]) -> list[Event]:
    events = []
    ids = set()
    for row in rows:
        event_id = str(row.get("id") or "").strip()
        kind = str(row.get("kind") or "").strip()
        source = str(row.get("source") or "").strip()
        if not event_id or not kind or not source or event_id in ids:
            raise ValueError(f"Each event needs a unique id, kind and source: {event_id!r}")
        ids.add(event_id)
        fields = {}
        for key, value in row.items():
            if key in {"id", "at", "kind", "source", "reliability"}:
                continue
            fields[key] = (str(value).strip() or None) if (
                key in {"line", "lot", "asset", "zone", "episode", "product"} and value is not None
            ) else scalar(value)
        if kind == "quality" and fields.get("produced") is not None and fields.get("scrap") is not None:
            produced, scrap = fields["produced"], fields["scrap"]
            if type(produced) is not int or type(scrap) is not int or not 0 <= scrap <= produced or produced == 0:
                raise ValueError(f"Invalid produced/scrap counts for {event_id}")
            fields["value"] = 100 * scrap / produced
        reliability = row.get("reliability")
        events.append(Event(event_id, timestamp(row["at"]), kind, source,
                            probability(1 if reliability in (None, "") else reliability,
                                        f"Reliability for {event_id}"), fields))
    return sorted(events, key=lambda event: (event.at, event.id))


def read_csv_files(paths: list[Path]) -> list[dict]:
    rows = []
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            if not {"id", "at", "kind", "source"}.issubset(reader.fieldnames or []):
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
