"""End-to-end tests for the workspace server and the ``serve`` API, over real sockets."""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

FA = Path(__file__).resolve().parents[1]
if str(FA) not in sys.path:
    sys.path.insert(0, str(FA))

import local_workspace  # noqa: E402
from dr_house.__main__ import DEFAULT_CATALOG, make_api_handler, validate_catalog  # noqa: E402
from dr_house.data import read_config, read_csv_files  # noqa: E402

DEMO = FA / "demo"


class ServerCase(unittest.TestCase):
    """Starts a server on port 0 in a background thread for the whole class."""

    server: ThreadingHTTPServer

    @classmethod
    def make(cls, catalog: dict) -> ThreadingHTTPServer:
        raise NotImplementedError

    @classmethod
    def setUpClass(cls):
        cls.catalog = validate_catalog(read_config(DEFAULT_CATALOG))
        cls.server = cls.make(cls.catalog)
        cls.port = cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(5)

    def request(self, method, path, body=None, headers=None, raw=False):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
            sent = {"Content-Type": "application/json"} if data is not None else {}
            sent.update(headers or {})
            connection.request(method, path, body=data, headers=sent)
            response = connection.getresponse()
            content = response.read()
            return response.status, response.getheader("Content-Type"), (content if raw else json.loads(content))
        finally:
            connection.close()

    def assertError(self, result, status):
        self.assertEqual(result[0], status, result)
        self.assertTrue(result[1].startswith("application/json"))
        self.assertIsInstance(result[2]["error"], str)
        self.assertTrue(result[2]["error"])


class WorkspaceServerTest(ServerCase):
    @classmethod
    def make(cls, catalog):
        return local_workspace.make_server(0, catalog)

    def demo(self):
        status, _, body = self.request("GET", "/api/demo")
        self.assertEqual(status, 200)
        return body

    def test_static_assets(self):
        for path, mime in (("/", "text/html"), ("/app.js", "text/javascript"), ("/app.css", "text/css")):
            status, content_type, body = self.request("GET", path, raw=True)
            self.assertEqual(status, 200, path)
            self.assertTrue(content_type.startswith(mime), content_type)
            self.assertTrue(body)

    def test_demo(self):
        body = self.demo()
        self.assertEqual(set(body), {"events", "incident", "forecast", "templates"})
        self.assertTrue(body["events"])
        self.assertEqual(body["templates"], [item["id"] for item in self.catalog["templates"]])

    def test_diagnose(self):
        demo = self.demo()
        status, _, body = self.request("POST", "/api/diagnose",
                                       {"events": demo["events"], "incident": demo["incident"], "top": 3})
        self.assertEqual(status, 200, body)
        self.assertIn("top_causes", body)

    def test_forecast(self):
        demo = self.demo()
        status, _, body = self.request("POST", "/api/forecast",
                                       {"events": demo["events"], "request": demo["forecast"]})
        self.assertEqual(status, 200, body)
        self.assertIn("forecasts", body)

    def test_import(self):
        text = (DEMO / "materials.csv").read_text(encoding="utf-8")
        status, _, body = self.request("POST", "/api/import", {"files": [{"name": "materials.csv", "text": text}]})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["events"], read_csv_files([DEMO / "materials.csv"]))

    def test_import_errors_name_the_file(self):
        result = self.request("POST", "/api/import", {"files": [{"name": "bad.csv", "text": "nope\n1\n"}]})
        self.assertError(result, 400)
        self.assertIn("bad.csv", result[2]["error"])
        self.assertError(self.request("POST", "/api/import", {"files": []}), 400)
        self.assertError(self.request("POST", "/api/import", {"files": ["x"]}), 400)

    def test_foreign_host_is_rejected(self):
        self.assertError(self.request("GET", "/api/demo", headers={"Host": f"evil.example:{self.port}"}), 403)
        self.assertError(self.request("POST", "/api/diagnose", {}, headers={"Host": "evil.example"}), 403)

    def test_foreign_origin_is_rejected(self):
        headers = {"Origin": "http://evil.example"}
        self.assertError(self.request("POST", "/api/diagnose", {}, headers=headers), 403)

    def test_localhost_name_is_accepted(self):
        status, _, _ = self.request("GET", "/api/demo", headers={"Host": f"localhost:{self.port}"})
        self.assertEqual(status, 200)

    def test_unknown_paths(self):
        self.assertError(self.request("GET", "/nope"), 404)
        self.assertError(self.request("POST", "/api/nope", {}), 404)

    def test_bad_requests(self):
        self.assertError(self.request("POST", "/api/diagnose", b"{not json"), 400)
        self.assertError(self.request("POST", "/api/diagnose", [1, 2]), 400)
        missing = self.request("POST", "/api/diagnose", {"incident": {}})
        self.assertError(missing, 400)
        self.assertIn("events", missing[2]["error"])
        self.assertError(self.request("POST", "/api/diagnose", b"{}", headers={"Content-Type": "text/plain"}), 415)
        self.assertError(self.request("POST", "/api/diagnose", b"", headers={"Content-Length": "0"}), 400)

    def test_unexpected_exception_returns_500_json(self):
        with mock.patch.object(local_workspace, "analyze", side_effect=RuntimeError("boom")), \
                contextlib.redirect_stderr(io.StringIO()) as stderr:
            result = self.request("POST", "/api/diagnose", {"events": []})
        self.assertError(result, 500)
        self.assertNotIn("boom", result[2]["error"])
        self.assertIn("RuntimeError: boom", stderr.getvalue())


class ApiServerTest(ServerCase):
    @classmethod
    def make(cls, catalog):
        return ThreadingHTTPServer(("127.0.0.1", 0), make_api_handler(catalog))

    def test_health(self):
        status, _, body = self.request("GET", "/health")
        self.assertEqual((status, body), (200, {"status": "ok", "templates": len(self.catalog["templates"])}))

    def test_diagnose_and_forecast(self):
        events = read_csv_files([DEMO / "operations.csv", DEMO / "materials.csv"])
        status, _, body = self.request("POST", "/diagnose",
                                       {"events": events, "incident": read_config(DEMO / "incident.json")})
        self.assertEqual(status, 200, body)
        self.assertIn("top_causes", body)
        history = read_csv_files([DEMO / "drive-history.csv"])
        status, _, body = self.request("POST", "/forecast",
                                       {"events": history, "request": read_config(DEMO / "forecast.json")})
        self.assertEqual(status, 200, body)
        self.assertIn("forecasts", body)

    def test_errors(self):
        self.assertError(self.request("GET", "/nope"), 404)
        self.assertError(self.request("POST", "/nope", {}), 404)
        self.assertError(self.request("POST", "/diagnose", b"[]"), 400)


if __name__ == "__main__":
    unittest.main()
