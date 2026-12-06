import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from seed_demo import initialize_demo
from server import PortalHandler, PortalServer


class QuietHandler(PortalHandler):
    def log_message(self, *_args):
        pass


class PortalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.path = Path(cls.temporary.name) / "demo.sqlite3"
        initialize_demo(cls.path)
        cls.server = PortalServer(("127.0.0.1", 0), cls.path)
        cls.server.RequestHandlerClass = QuietHandler
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.temporary.cleanup()

    def request(self, path, method="GET", body=None, cookie=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        request_headers = dict(headers or {})
        if body is not None:
            body = json.dumps(body)
            request_headers["Content-Type"] = "application/json"
        if cookie:
            request_headers["Cookie"] = cookie
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        payload = response.read()
        result = (response.status, dict(response.getheaders()), payload)
        connection.close()
        return result

    def login(self, parent):
        status, headers, _ = self.request("/api/demo/login", "POST", {"user_id": parent})
        self.assertEqual(status, 200)
        return headers["Set-Cookie"].split(";", 1)[0]

    def data(self, path, parent=1):
        status, _, payload = self.request(path, cookie=self.login(parent))
        self.assertEqual(status, 200, payload)
        return json.loads(payload)

    def test_protected_routes_require_session(self):
        for route in ("/api/children", "/api/absences", "/api/notes", "/api/notes/1001", "/api/notes/1001/file"):
            with self.subTest(route=route):
                self.assertEqual(self.request(route)[0], 401)
    def test_tampered_cookie_fails(self):
        cookie = self.login(1)
        tampered = cookie[:-1] + ("0" if cookie[-1] != "0" else "1")
        self.assertEqual(self.request("/api/children", cookie=tampered)[0], 401)


    def test_foreign_note_detail_and_blob_are_not_accessible(self):
        cookie = self.login(1)
        for route in ("/api/notes/2001", "/api/notes/2001/file", "/api/notes/2001/file?view=1"):
            self.assertEqual(self.request(route, cookie=cookie)[0], 404)
        own = self.data("/api/notes", 2)["notes"]
        self.assertEqual([r["note_id"] for r in own], [2001])


    def test_foreign_child_is_not_accessible(self):
        cookie = self.login(1)
        for route in ("/api/absences?student_id=201", "/api/notes?student_id=201"):
            self.assertEqual(self.request(route, cookie=cookie)[0], 404)


    def test_absence_counts_do_not_count_multi_day_notes_twice(self):
        records = self.data("/api/absences")["absences"]
        self.assertEqual(len(records), 9)
        self.assertEqual(len({r["absence_id"] for r in records}), 9)
        self.assertEqual(sum(r["status"] == "excused" for r in records), 4)
        self.assertEqual(sum(r["status"] == "pending" for r in records), 2)
        self.assertEqual(sum(not r["notes"] for r in records), 2)


    def test_rejected_note_does_not_mean_missing_note(self):
        records = self.data("/api/absences?start_date=2026-10-13&end_date=2026-10-13")["absences"]
        self.assertEqual(records[0]["status"], "unexcused")
        self.assertEqual(records[0]["notes"][0]["review_status"], "rejected")


    def test_search_input_is_literal(self):
        self.assertEqual(self.data("/api/absences?q=%25")["absences"], [])
        self.assertEqual(self.data("/api/absences?q=%27%20OR%201=1--")["absences"], [])


if __name__ == "__main__":
    unittest.main()
