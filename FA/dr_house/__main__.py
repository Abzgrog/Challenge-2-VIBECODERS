"""Dr. House command line: ``diagnose``, ``forecast`` and the ``serve`` JSON API.

The HTTP helpers here (:class:`JSONRequestHandler`, :func:`run_server`) are
shared with ``local_workspace.py``, which serves the browser workspace.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .data import Incident, parse_events, probability, read_config, read_csv_files
from .diagnosis import MODELS, OPERATORS, Diagnosis
from .forecast import forecast


DEFAULT_CATALOG = Path(__file__).with_name("catalog.yaml")


def validate_catalog(data: dict) -> dict:
    """Check a loaded catalog for structural mistakes and normalize settings.

    Raises ``ValueError`` (or ``KeyError`` for missing fields) on bad input and
    returns the same dict so it can be used inline.
    """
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
    """Run ``"diagnose"`` or ``"forecast"`` on a request payload.

    ``payload["events"]`` is a list of event objects (CSV field names); a
    diagnosis also needs ``incident`` and optional ``top``, a forecast needs
    ``request``.
    """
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


class HTTPError(Exception):
    """An error that should be answered with a specific HTTP status and message."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


#: Exceptions caused by bad input; they become ``400`` responses.
CLIENT_ERRORS = (ValueError, TypeError, KeyError, AttributeError, OverflowError)


def error_message(exc: BaseException) -> str:
    """Turn an input error into a short, readable message."""
    if type(exc) is KeyError and exc.args:
        return f"Missing field: {exc.args[0]}"
    return str(exc) or type(exc).__name__


class JSONRequestHandler(BaseHTTPRequestHandler):
    """Base handler: every response is JSON ``{"error": ...}`` or a result body.

    Subclasses implement ``handle_get(path)`` / ``handle_post(path)`` and may
    override ``allow_request()`` to reject requests before routing.  Input
    errors become 400, :class:`HTTPError` its own status, and anything else is
    logged to stderr and answered with 500 instead of dropping the connection.
    """

    max_body = 16 * 1024 * 1024
    too_large_message = "JSON body exceeds 16 MiB"
    require_json_type = False
    server_version = "DrHouse/1.0"

    def send_body(self, status: int, content_type: str, body: bytes) -> None:
        """Send a complete response with no-cache and no-sniff headers."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)
        self._responded = True

    def send_json(self, status: int, value: object) -> None:
        """Serialize ``value`` as strict JSON (no NaN) and send it."""
        body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_body(status, "application/json; charset=utf-8", body)

    def send_error_json(self, status: int, message: str) -> None:
        """Send the standard ``{"error": message}`` body."""
        self.send_json(status, {"error": message})

    def read_json(self) -> dict:
        """Read the request body as a JSON object, enforcing size and type."""
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise HTTPError(400, "Invalid Content-Length header") from None
        if size < 1:
            raise HTTPError(400, "Send a JSON request body")
        if size > self.max_body:
            raise HTTPError(413, self.too_large_message)
        if self.require_json_type and self.headers.get_content_type() != "application/json":
            raise HTTPError(415, "Expected JSON input.")
        payload = json.loads(self.rfile.read(size))
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object.")
        return payload

    def allow_request(self) -> bool:
        """Return False after sending a response to stop the request early."""
        return True

    def handle_get(self, path: str) -> None:
        raise HTTPError(404, "Unknown endpoint")

    def handle_post(self, path: str) -> None:
        raise HTTPError(404, "Unknown endpoint")

    def _dispatch(self, method) -> None:
        self._responded = False
        try:
            if self.allow_request():
                method(urlsplit(self.path).path)
        except HTTPError as exc:
            self._fail(exc.status, str(exc))
        except CLIENT_ERRORS as exc:
            self._fail(400, error_message(exc))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            sys.stderr.write(f"Unhandled error in {self.command} {self.path}:\n")
            traceback.print_exc(file=sys.stderr)
            self._fail(500, "Internal server error.")

    def _fail(self, status: int, message: str) -> None:
        if self._responded:  # headers already sent; the body cannot be replaced
            self.close_connection = True
            return
        try:
            self.send_error_json(status, message)
        except OSError:
            self.close_connection = True

    def do_GET(self) -> None:
        self._dispatch(self.handle_get)

    def do_POST(self) -> None:
        self._dispatch(self.handle_post)

    def log_message(self, *_) -> None:
        """Keep the console quiet; errors are reported by ``_dispatch``."""


def make_api_handler(catalog: dict) -> type[JSONRequestHandler]:
    """Build the handler for the headless API (``/health``, ``/diagnose``, ``/forecast``)."""

    class ApiHandler(JSONRequestHandler):
        def handle_get(self, path: str) -> None:
            if path != "/health":
                raise HTTPError(404, "Unknown endpoint")
            self.send_json(200, {"status": "ok", "templates": len(catalog["templates"])})

        def handle_post(self, path: str) -> None:
            if path not in {"/diagnose", "/forecast"}:
                raise HTTPError(404, "Unknown endpoint")
            self.send_json(200, analyze(path[1:], self.read_json(), catalog))

    return ApiHandler


def run_server(server: ThreadingHTTPServer, banner: str) -> None:
    """Print ``banner`` and serve until Ctrl+C, then close the socket cleanly."""
    print(banner, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.", flush=True)
    finally:
        server.server_close()


def serve(host: str, port: int, catalog: dict) -> None:
    """Run the headless JSON API until interrupted."""
    server = ThreadingHTTPServer((host, port), make_api_handler(catalog))
    run_server(server, f"Dr. House API at http://{host}:{server.server_port}  (Ctrl+C to stop)")


def main() -> None:
    """Parse arguments and run the requested subcommand."""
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
    except (*CLIENT_ERRORS, OSError) as exc:
        parser.exit(2, f"Error: {error_message(exc)}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
