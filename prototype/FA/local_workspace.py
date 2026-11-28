"""Serve the redesigned workspace and the existing analysis engine locally."""

import argparse
import io
import json
import os
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from dr_house.__main__ import DEFAULT_CATALOG, analyze, validate_catalog
from dr_house.data import parse_events, read_config, read_csv_files

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "demo"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


def import_csv(payload):
    files = payload["files"]
    if not isinstance(files, list) or not 1 <= len(files) <= 40:
        raise ValueError("Choose between 1 and 40 CSV files.")
    with TemporaryDirectory(prefix="drhouse-csv-") as folder:
        rows = []
        for index, item in enumerate(files, 1):
            name = str(item.get("name") or "CSV file")
            content = item.get("text")
            if not isinstance(content, str):
                raise ValueError(f"{name}: invalid CSV content.")
            path = Path(folder) / f"{index:02}.csv"
            path.write_bytes(content.encode("utf-8"))
            try:
                rows.extend(read_csv_files([path]))
            except ValueError as error:
                raise ValueError(f"{name}: {str(error).partition(': ')[2]}") from error
        parse_events(rows)
        return {"events": rows}


def serve():
    catalog = validate_catalog(read_config(DEFAULT_CATALOG))

    class Handler(BaseHTTPRequestHandler):
        def response(self, status, content, body):
            self.send_response(status)
            self.send_header("Content-Type", content)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def json(self, status, value):
            body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.response(status, "application/json; charset=utf-8", body)

        def local_request(self):
            host = f"127.0.0.1:{self.server.server_port}"
            origin = self.headers.get("Origin")
            if self.headers.get("Host") == host and origin in (None, f"http://{host}"):
                return True
            self.json(403, {"error": "Open the workspace from its local launcher."})
            return False

        def do_GET(self):
            if not self.local_request():
                return
            path = urlsplit(self.path).path
            if path in ASSETS:
                filename, mime = ASSETS[path]
                self.response(200, mime, (ROOT / "workspace_ui" / filename).read_bytes())
            elif path == "/api/demo":
                self.json(200, {
                    "events": read_csv_files([DEMO / name for name in
                                              ("operations.csv", "materials.csv", "drive-history.csv")]),
                    "incident": read_config(DEMO / "incident.json"),
                    "forecast": read_config(DEMO / "forecast.json"),
                    "templates": [item["id"] for item in catalog["templates"]],
                })
            else:
                self.json(404, {"error": "Page not found."})

        def do_POST(self):
            if not self.local_request():
                return
            action = urlsplit(self.path).path
            if action not in {"/api/import", "/api/diagnose", "/api/forecast"}:
                self.json(404, {"error": "Action not found."})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 32 * 1024 * 1024:
                    self.json(413, {"error": "Choose a data set smaller than 32 MB."})
                    return
                if self.headers.get_content_type() != "application/json":
                    self.json(415, {"error": "Expected JSON input."})
                    return
                payload = json.load(io.BytesIO(self.rfile.read(size)))
                if not isinstance(payload, dict):
                    raise ValueError("Expected a JSON object.")
                result = import_csv(payload) if action == "/api/import" else analyze(action.rsplit("/", 1)[1], payload, catalog)
                self.json(200, result)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError) as error:
                self.json(400, {"error": str(error)})

        def log_message(self, *_):
            pass

    return Handler


def open_workspace(url):
    if os.name == "nt":
        for root in dict.fromkeys(os.environ.get(key) for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")):
            if not root:
                continue
            edge = Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if edge.is_file():
                try:
                    subprocess.Popen([str(edge), f"--app={url}"], cwd=ROOT)
                    return
                except OSError:
                    continue
    webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), serve()) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"Dr. House: {url}  (close this console to stop)", flush=True)
        if not args.no_browser:
            threading.Thread(target=open_workspace, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
