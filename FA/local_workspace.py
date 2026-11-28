"""Serve the Dr. House browser workspace and its analysis API on localhost.

Static files come from ``workspace_ui/``; the JSON endpoints are
``GET /api/demo`` and ``POST /api/import``, ``/api/diagnose``, ``/api/forecast``.
Only requests whose Host is ``127.0.0.1:<port>`` or ``localhost:<port>`` are
answered (a guard against DNS rebinding); everything else gets 403.
"""

from __future__ import annotations

import argparse
import threading
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from dr_house.__main__ import (DEFAULT_CATALOG, HTTPError, JSONRequestHandler, analyze, run_server,
                               validate_catalog)
from dr_house.data import parse_events, read_config, read_csv_files

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "demo"
UI = ROOT / "workspace_ui"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
DEMO_CSV = ("operations.csv", "materials.csv", "drive-history.csv")
MAX_FILES = 40


def import_csv(payload: dict) -> dict:
    """Parse uploaded CSV texts ``{"files": [{"name", "text"}, ...]}`` into ``{"events": [...]}``.

    Errors are prefixed with the offending file name so the UI can show them.
    """
    files = payload["files"]
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError(f"Choose between 1 and {MAX_FILES} CSV files.")
    with TemporaryDirectory(prefix="drhouse-csv-") as folder:
        rows = []
        for index, item in enumerate(files, 1):
            if not isinstance(item, dict):
                raise ValueError(f"File {index}: expected an object with name and text.")
            name = str(item.get("name") or "CSV file")
            content = item.get("text")
            if not isinstance(content, str):
                raise ValueError(f"{name}: invalid CSV content.")
            path = Path(folder) / f"{index:02}.csv"
            path.write_bytes(content.encode("utf-8"))
            try:
                rows.extend(read_csv_files([path]))
            except ValueError as error:
                raise ValueError(f"{name}: {str(error).partition(': ')[2] or error}") from error
        parse_events(rows)
        return {"events": rows}


def make_handler(catalog: dict | None = None) -> type[JSONRequestHandler]:
    """Build the request handler class bound to a validated catalog."""
    catalog = catalog or validate_catalog(read_config(DEFAULT_CATALOG))

    class Handler(JSONRequestHandler):
        max_body = 32 * 1024 * 1024
        too_large_message = "Choose a data set smaller than 32 MB."
        require_json_type = True

        def allow_request(self) -> bool:
            port = self.server.server_port
            host = self.headers.get("Host")
            origin = self.headers.get("Origin")
            if host in {f"127.0.0.1:{port}", f"localhost:{port}"} and origin in (None, f"http://{host}"):
                return True
            self.send_error_json(403, "Open the workspace from its local launcher.")
            return False

        def handle_get(self, path: str) -> None:
            if path in ASSETS:
                filename, mime = ASSETS[path]
                self.send_body(200, mime, (UI / filename).read_bytes())
            elif path == "/api/demo":
                self.send_json(200, {
                    "events": read_csv_files([DEMO / name for name in DEMO_CSV]),
                    "incident": read_config(DEMO / "incident.json"),
                    "forecast": read_config(DEMO / "forecast.json"),
                    "templates": [item["id"] for item in catalog["templates"]],
                })
            else:
                raise HTTPError(404, "Page not found.")

        def handle_post(self, path: str) -> None:
            if path not in {"/api/import", "/api/diagnose", "/api/forecast"}:
                raise HTTPError(404, "Action not found.")
            payload = self.read_json()
            if path == "/api/import":
                result = import_csv(payload)
            else:
                result = analyze(path.rsplit("/", 1)[1], payload, catalog)
            self.send_json(200, result)

    return Handler


def make_server(port: int = 0, catalog: dict | None = None) -> ThreadingHTTPServer:
    """Create (but do not start) the workspace server on 127.0.0.1."""
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(catalog))


def main() -> None:
    """Start the workspace, optionally open a browser tab, and serve until Ctrl+C."""
    parser = argparse.ArgumentParser(description="Serve the Dr. House workspace on localhost.")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser tab")
    parser.add_argument("--port", type=int, default=0, help="port to listen on (default: any free port)")
    args = parser.parse_args()
    server = make_server(args.port)
    url = f"http://127.0.0.1:{server.server_port}"
    if not args.no_browser:
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
    run_server(server, f"Dr. House: {url}  (Ctrl+C to stop)")


if __name__ == "__main__":
    main()
