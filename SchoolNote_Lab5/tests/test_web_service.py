"""Exercise the real HTTP boundary between the two Lab 5 projects."""
import http.client
import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "service"))
from seed_demo import initialize_demo
from server import PortalServer, PortalHandler, connect
from web_app.server import WebServer, WebHandler, MAX_REQUEST_BYTES


class QuietService(PortalHandler):
    def log_message(self, *_args):
        pass


class QuietWeb(WebHandler):
    def log_message(self, *_args):
        pass


class WebServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.database = Path(cls.temporary.name) / "integration.sqlite3"
        initialize_demo(cls.database)
        cls.service = PortalServer(("127.0.0.1", 0), cls.database)
        cls.service.RequestHandlerClass = QuietService
        cls.web = WebServer(("127.0.0.1", 0), cls.service.server_port)
        cls.web.RequestHandlerClass = QuietWeb
        cls.threads = []
        for server in (cls.service, cls.web):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            cls.threads.append(thread)

    @classmethod
    def tearDownClass(cls):
        for server in (cls.web, cls.service):
            server.shutdown()
            server.server_close()
        for thread in cls.threads:
            thread.join(2)
        cls.temporary.cleanup()

    def request(self, path, method="GET", body=None, cookie=None, headers=None, port=None):
        connection = http.client.HTTPConnection("127.0.0.1", port or self.web.server_port, timeout=5)
        values = dict(headers or {})
        if body is not None:
            body = json.dumps(body)
            values["Content-Type"] = "application/json"
        if cookie:
            values["Cookie"] = cookie
        connection.request(method, path, body, values)
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def login(self, user_id=1):
        status, headers, payload = self.request("/api/demo/login", "POST", {"user_id": user_id})
        self.assertEqual(status, 200, payload)
        return headers["Set-Cookie"].split(";", 1)[0]

    def test_web_serves_pages_and_service_only_serves_api(self):
        self.assertEqual(self.request("/")[0], 200)
        self.assertEqual(self.request("/api-demo")[0], 200)
        self.assertEqual(self.request("/", port=self.service.server_port)[0], 404)

    def test_service_health_crosses_http_boundary(self):
        status, _, body = self.request("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["component"], "schoolnote-api")

    def test_proxied_session_and_absence_search(self):
        cookie = self.login()
        status, _, body = self.request("/api/absences?student_id=101&start_date=2026-10-07&end_date=2026-10-08", cookie=cookie)
        self.assertEqual(status, 200)
        rows = json.loads(body)["absences"]
        self.assertEqual([row["absence_date"] for row in rows], ["2026-10-08", "2026-10-07"])

    def test_multi_day_note_is_one_document(self):
        status, _, body = self.request("/api/notes?start_date=2026-10-07&end_date=2026-10-08", cookie=self.login())
        self.assertEqual(status, 200)
        rows = json.loads(body)["notes"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["absence_dates"], ["2026-10-07", "2026-10-08"])

    def test_response_comes_from_database(self):
        with connect(self.database) as db:
            db.execute("UPDATE students SET student_fname = 'UpdatedViaSQLite' WHERE student_id=103")
        try:
            status, _, body = self.request("/api/children", cookie=self.login())
            self.assertEqual(status, 200)
            self.assertIn("UpdatedViaSQLite", body.decode())
        finally:
            with connect(self.database) as db:
                db.execute("UPDATE students SET student_fname = 'Lily' WHERE student_id=103")

    def test_missing_and_tampered_session_rejected(self):
        self.assertEqual(self.request("/api/absences")[0], 401)
        self.assertEqual(self.request("/api/notes", cookie="schoolnote_demo_session=invalid")[0], 401)

    def test_family_access_remains_scoped(self):
        cookie = self.login()
        for route in ("/api/absences?student_id=201", "/api/notes/2001", "/api/notes/2001/file"):
            with self.subTest(route=route):
                self.assertEqual(self.request(route, cookie=cookie)[0], 404)

    def test_invalid_date_range_preserves_service_error(self):
        status, _, body = self.request("/api/absences?start_date=2026-10-08&end_date=2026-10-07", cookie=self.login())
        self.assertEqual(status, 400)
        self.assertIn("start date", json.loads(body)["error"])

    def test_download_preserves_bytes_and_disposition(self):
        status, headers, body = self.request("/api/notes/1002/file", cookie=self.login())
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertIn(b"FICTIONAL SAMPLE", body)

    def test_second_account_receives_own_records(self):
        status, _, body = self.request("/api/absences", cookie=self.login(2))
        self.assertEqual(status, 200)
        self.assertEqual({r["student_id"] for r in json.loads(body)["absences"]}, {201})

    def test_logout_cookie_is_forwarded(self):
        status, headers, _ = self.request("/api/logout", "POST", {}, cookie=self.login())
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])

    def test_external_origin_is_rejected_before_forwarding(self):
        status, _, _ = self.request("/api/demo/login", "POST", {"user_id": 1}, headers={"Origin": "https://example.invalid"})
        self.assertEqual(status, 403)

    def test_oversized_request_is_rejected(self):
        status, _, _ = self.request("/api/demo/login", "POST", headers={"Content-Length": str(MAX_REQUEST_BYTES + 1)})
        self.assertEqual(status, 413)

    def test_unavailable_service_returns_actionable_error(self):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            blocked_port = reservation.getsockname()[1]
            isolated = WebServer(("127.0.0.1", 0), blocked_port)
            isolated.RequestHandlerClass = QuietWeb
            thread = threading.Thread(target=isolated.serve_forever, daemon=True)
            thread.start()
            try:
                status, _, body = self.request("/api/session", port=isolated.server_port)
                self.assertEqual(status, 502)
                self.assertIn("REST service is unavailable", json.loads(body)["error"])
            finally:
                isolated.shutdown()
                isolated.server_close()
                thread.join(2)


if __name__ == "__main__":
    unittest.main()
