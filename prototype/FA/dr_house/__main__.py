from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .data import Incident, parse_events, probability, read_config, read_csv_files
from .diagnosis import MODELS, OPERATORS, Diagnosis
from .forecast import forecast


DEFAULT_CATALOG = Path(__file__).with_name("catalog.yaml")


def validate_catalog(data: dict) -> dict:
    templates = data["templates"]
    if not isinstance(templates, list) or not templates:
        raise ValueError("The catalog needs at least one hypothesis template")
    identifiers = [template["id"] for template in templates]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Template IDs must be unique")
    settings = data.setdefault("diagnosis", {})
    for name in ("minimum_reliability", "minimum_coverage"):
        if name in settings:
            settings[name] = probability(settings[name], name)
    for template in templates:
        rules = template.get("rules", [])
        ids = {rule["id"] for rule in rules}
        if len(ids) != len(rules) or any(rule["model"] not in MODELS for rule in rules):
            raise ValueError(f"Duplicate rule IDs or unknown model in {template['id']}")
        for link in template.get("cross_links", []):
            if not set(link["requires"]).issubset(ids) or not link["requires"] or link["weight"] <= 0:
                raise ValueError(f"Invalid cross-link in {template['id']}")
        selectors = [item["select"] for item in rules + template.get("requires", []) + template.get("joins", [])]
        if "anchor" in template:
            selectors.append(template["anchor"])
            if not template.get("bind"):
                raise ValueError(f"Entity bindings required in {template['id']}")
        for selector in selectors:
            if selector.get("from_min", -1440) > selector.get("to_min", 0):
                raise ValueError(f"Inverted time window in {template['id']}")
            for _, operation, _ in selector.get("where", []) + selector.get("context", []):
                if operation not in OPERATORS:
                    raise ValueError(f"Unknown comparison: {operation}")
        for condition in template.get("requires", []):
            if condition["assert"][1] not in OPERATORS:
                raise ValueError(f"Invalid required condition in {template['id']}")
    for profile in data.get("forecasts", []):
        if (profile["lookback_min"] <= 0 or profile["horizon_hours"] <= 0
                or profile.get("min_samples", 3) < 2 or profile.get("min_history", 10) < 1
                or not profile["rise_per_hour"]):
            raise ValueError(f"Invalid forecast profile for {profile['failure_type']}")
    return data


def analyze(operation: str, payload: dict, catalog: dict) -> dict:
    rows = payload["events"]
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("events must be an array of objects")
    events = parse_events(rows)
    if operation == "diagnose":
        top = payload.get("top", 4)
        if type(top) is not int or top < 1:
            raise ValueError("top must be a positive integer")
        return Diagnosis(catalog, Incident.from_dict(payload["incident"]), events).run(top)
    return forecast(events, payload["request"], catalog)


def serve(host: str, port: int, catalog: dict) -> None:
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, body: dict) -> None:
            raw = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/health":
                self.reply(200, {"status": "ok", "templates": len(catalog["templates"])})
            else:
                self.reply(404, {"error": "Unknown endpoint"})

        def do_POST(self) -> None:
            if self.path not in {"/diagnose", "/forecast"}:
                self.reply(404, {"error": "Unknown endpoint"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1:
                    raise ValueError("Send a JSON request body")
                if length > 16 * 1024 * 1024:
                    self.reply(413, {"error": "JSON body exceeds 16 MiB"})
                    return
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError("Expected a JSON object")
                result = analyze(self.path[1:], payload, catalog)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
                self.reply(400, {"error": str(exc)})
                return
            self.reply(200, result)

    with ThreadingHTTPServer((host, port), Handler) as server:
        print(f"Dr. House API at http://{host}:{server.server_port}", flush=True)
        server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="Dr. House manufacturing backend")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    commands = parser.add_subparsers(dest="command", required=True)
    diagnosis = commands.add_parser("diagnose")
    diagnosis.add_argument("--incident", type=Path, required=True)
    diagnosis.add_argument("--top", type=int, default=4)
    prediction = commands.add_parser("forecast")
    prediction.add_argument("--request", type=Path, required=True)
    for command in (diagnosis, prediction):
        command.add_argument("--csv", type=Path, nargs="+", required=True)
    api = commands.add_parser("serve")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        catalog = validate_catalog(read_config(args.catalog))
        if args.command == "serve":
            serve(args.host, args.port, catalog)
            return
        events = read_csv_files(args.csv)
        payload = {"events": events}
        if args.command == "diagnose":
            payload.update(incident=read_config(args.incident), top=args.top)
        else:
            payload["request"] = read_config(args.request)
        print(json.dumps(analyze(args.command, payload, catalog), indent=2, ensure_ascii=True, allow_nan=False))
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError) as exc:
        parser.exit(2, f"Error: {exc}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
