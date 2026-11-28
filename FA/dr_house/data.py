"""Reading plant exports (CSV, JSON/YAML config) and turning rows into events.

Plants hand us whatever their MES/SCADA/Excel produces, so the CSV reader is
deliberately forgiving about format (BOM, ``;`` or tab delimiters, Windows-1250
encoding, padded headers, blank rows, decimal commas in ``;`` files) and strict
about content (unique IDs, time-zoned timestamps, reliability in 0..1).  Every
error names the file and row it came from.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CORE_COLUMNS = ("id", "at", "kind", "source", "reliability")
REQUIRED_COLUMNS = ("id", "at", "kind", "source")
TEXT_FIELDS = {"line", "lot", "asset", "zone", "episode", "product"}
DELIMITERS = (",", ";", "\t")
ENCODINGS = ("utf-8-sig", "cp1250")
DECIMAL_COMMA = re.compile(r"[+-]?\d+,\d+")
TIMESTAMP_HINT = "use ISO 8601 with a time zone, e.g. 2026-11-23T08:45:00Z or 2026-11-23T09:45:00+01:00"


class Row(dict):
    """A CSV row: a plain dict that also remembers where it came from."""

    origin: str = ""

    @classmethod
    def located(cls, data: dict, origin: str) -> Row:
        row = cls(data)
        row.origin = origin
        return row


def _origin(row: dict, index: int) -> str:
    return getattr(row, "origin", "") or f"event #{index}"


def timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        result = value
    else:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Timestamp is missing: {TIMESTAMP_HINT}")
        text = value.strip()
        if text[-1:] in "zZ":
            text = text[:-1] + "+00:00"
        try:
            result = datetime.fromisoformat(text)
        except ValueError:
            raise ValueError(f"Unreadable timestamp {value!r}: {TIMESTAMP_HINT}") from None
    if result.tzinfo is None:
        raise ValueError(f"Timestamp {value!r} has no time zone: {TIMESTAMP_HINT}")
    return result.astimezone(timezone.utc)


def _number(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, str):
        text = value.strip()
        if DECIMAL_COMMA.fullmatch(text):
            text = text.replace(",", ".")
        if text.endswith("%"):
            return float(text[:-1].strip()) / 100
        return float(text)
    return float(value)


def probability(value: Any, label: str) -> float:
    try:
        result = _number(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number between 0 and 1, got {value!r}") from None
    if not math.isfinite(result) or not 0 <= result <= 1:
        hint = " (percentages need a % sign, e.g. 95%)" if math.isfinite(result) and 1 < result <= 100 else ""
        raise ValueError(f"{label} must be between 0 and 1, got {value!r}{hint}")
    return result


def scalar(value: Any) -> Any:
    if not isinstance(value, str):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"Non-finite value: {value}")
        return value
    stripped = value.strip()
    if not stripped:
        return None
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        lowered = stripped.lower()
        if lowered in {"true", "false"}:  # Excel writes TRUE/FALSE
            return lowered == "true"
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
            raise ValueError("Incident must be an object")
        symptoms = data.get("symptoms", {})
        if isinstance(symptoms, list):
            symptoms = dict.fromkeys(symptoms, 1)
        if not isinstance(symptoms, dict):
            raise ValueError("Incident symptoms must be a list or a mapping to weights")
        try:
            weights = {str(key).strip(): _number(value) for key, value in symptoms.items()}
        except (TypeError, ValueError):
            raise ValueError("Incident symptom weights must be numbers") from None
        if not weights or any(not key or not math.isfinite(w) or w <= 0 for key, w in weights.items()):
            raise ValueError("Provide at least one symptom with a positive weight")
        line = str(data.get("line") or "").strip()
        if not line:
            raise ValueError("Incident line is required")
        try:
            at = timestamp(data.get("at"))
        except ValueError as exc:
            raise ValueError(f"Incident at: {exc}") from None
        text = str(data["at"]).strip()
        local_time = datetime.fromisoformat(text[:-1] + "+00:00" if text[-1:] in "zZ" else text)
        context = {**data, "line": line, "local_hour": local_time.hour, "weekday": local_time.isoweekday()}
        hypothesis = data.get("starting_hypothesis")
        hypothesis = (str(hypothesis).strip() or None) if hypothesis is not None else None
        return cls(at, line, weights, context, hypothesis)


def parse_events(rows: list[dict]) -> list[Event]:
    events = []
    seen: dict[str, str] = {}
    for index, raw in enumerate(rows, 1):
        where = _origin(raw, index)
        if not isinstance(raw, dict):
            raise ValueError(f"{where}: event must be an object")
        row = {str(key).strip(): value for key, value in raw.items()}
        event_id, kind, source = (str(row.get(name) or "").strip() for name in ("id", "kind", "source"))
        missing = [name for name, value in (("id", event_id), ("kind", kind), ("source", source)) if not value]
        if missing:
            raise ValueError(f"{where}: event {event_id or '(no id)'} is missing {', '.join(missing)}")
        if event_id in seen:
            raise ValueError(f"{where}: duplicate event id {event_id!r} (first seen at {seen[event_id]})")
        seen[event_id] = where
        try:
            at = timestamp(row.get("at"))
            fields = {}
            for key, value in row.items():
                if key in CORE_COLUMNS or not key:
                    continue
                if key in TEXT_FIELDS:
                    fields[key] = None if value is None else (str(value).strip() or None)
                else:
                    fields[key] = scalar(value)
            if kind == "quality" and fields.get("produced") is not None and fields.get("scrap") is not None:
                produced, scrap = fields["produced"], fields["scrap"]
                if type(produced) is not int or type(scrap) is not int or not 0 <= scrap <= produced or produced == 0:
                    raise ValueError(f"invalid produced/scrap counts ({produced!r}/{scrap!r}): "
                                     "need whole numbers with 0 <= scrap <= produced and produced > 0")
                fields["value"] = 100 * scrap / produced
            reliability = row.get("reliability")
            if isinstance(reliability, str):
                reliability = reliability.strip()
            reliability = probability(1 if reliability in (None, "") else reliability, "reliability")
        except ValueError as exc:
            raise ValueError(f"{where}: event {event_id}: {exc}") from None
        events.append(Event(event_id, at, kind, source, reliability, fields))
    return sorted(events, key=lambda event: (event.at, event.id))


def _decode(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"{path}: file is not UTF-8 or Windows-1250 text; re-export it as CSV UTF-8")


def _delimiter(text: str) -> str:
    header = next((line for line in text.splitlines() if line.strip()), "")
    counts = {delimiter: header.count(delimiter) for delimiter in DELIMITERS}
    best = max(DELIMITERS, key=lambda delimiter: counts[delimiter])
    return best if counts[best] else ","


def _header(path: Path, names: list[str]) -> list[str]:
    header = [name.strip().lstrip("﻿").strip() for name in names]
    header = [name.lower() if name.lower() in CORE_COLUMNS else name for name in header]
    named = [name for name in header if name]
    duplicates = sorted({name for name in named if named.count(name) > 1})
    if duplicates:
        raise ValueError(f"{path}: row 1: duplicate column(s) {', '.join(duplicates)}")
    missing = [name for name in REQUIRED_COLUMNS if name not in named]
    if missing:
        raise ValueError(f"{path}: row 1: missing column(s) {', '.join(missing)}; "
                         f"every CSV needs {', '.join(REQUIRED_COLUMNS)} (found: {', '.join(named) or 'nothing'})")
    return header


def read_csv_files(paths: list[Path]) -> list[dict]:
    rows: list[dict] = []
    seen: dict[str, str] = {}
    for path in map(Path, paths):
        text = _decode(path)
        delimiter = _delimiter(text)
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, skipinitialspace=True)
        header = None
        for record in reader:
            if not any(cell.strip() for cell in record):
                continue  # blank line, or Excel's ";;;;" filler
            if header is None:
                header = _header(path, record)
                continue
            where = f"{path}: row {reader.line_num}"
            cells = [cell.strip() for cell in record]
            while len(cells) > len(header) and not cells[-1]:
                cells.pop()  # trailing delimiters
            if len(cells) != len(header):
                raise ValueError(f"{where}: expected {len(header)} fields like the header, got {len(cells)}")
            row = Row.located({}, where)
            for name, cell in zip(header, cells):
                if not name:
                    if cell:
                        raise ValueError(f"{where}: value {cell!r} is in a column without a header")
                    continue
                if delimiter != "," and name not in REQUIRED_COLUMNS and name not in TEXT_FIELDS \
                        and DECIMAL_COMMA.fullmatch(cell):
                    cell = cell.replace(",", ".")
                row[name] = cell
            event_id = row["id"]
            if event_id in seen:
                raise ValueError(f"{where}: duplicate event id {event_id!r} (first seen at {seen[event_id]})")
            if event_id:
                seen[event_id] = where
            rows.append(row)
        if header is None:
            raise ValueError(f"{path}: row 1: file is empty; every CSV needs {', '.join(REQUIRED_COLUMNS)} columns")
    return rows


def read_config(path: Path) -> dict:
    path = Path(path)
    content = _decode(path)
    try:
        result = json.loads(content)
    except json.JSONDecodeError as exc:
        if path.suffix.lower() not in {".yml", ".yaml"}:
            raise ValueError(f"{path}: invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}") from None
        try:
            import yaml
        except ImportError:
            raise ValueError(f"{path}: invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg} "
                             "(install PyYAML to read block-style YAML)") from None
        try:
            result = yaml.safe_load(content)
        except yaml.YAMLError as yaml_exc:
            raise ValueError(f"{path}: invalid YAML: {yaml_exc}") from None
    if not isinstance(result, dict):
        raise ValueError(f"{path}: expected an object at the top level")
    return result
