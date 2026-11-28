from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .data import Incident, parse_events
from .diagnosis import Diagnosis
from .forecast import forecast


def analyze(operation: str, payload: dict, catalog: dict) -> dict:
    if operation not in {"diagnose", "forecast"}:
        raise ValueError(f"Unknown analysis operation: {operation}")
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    rows = payload.get("events")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("events must be an array of objects")
    events = parse_events(rows)
    if operation == "diagnose":
        top = payload.get("top", 4)
        if type(top) is not int or top < 1:
            raise ValueError("top must be a positive integer")
        return Diagnosis(catalog, Incident.from_dict(payload.get("incident")), events).run(top)
    return forecast(events, payload.get("request"), catalog)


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
            if urlsplit(self.path).path == "/health":
                self.reply(200, {"status": "ok", "templates": len(catalog["templates"])})
            else:
                self.reply(404, {"error": "Unknown endpoint"})

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            if path not in {"/diagnose", "/forecast"}:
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
                result = analyze(path[1:], payload, catalog)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
                self.reply(400, {"error": str(exc)})
                return
            self.reply(200, result)

    with ThreadingHTTPServer((host, port), Handler) as server:
        print(f"Dr. House API at http://{host}:{server.server_port}", flush=True)
        server.serve_forever()
