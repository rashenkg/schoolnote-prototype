import http.client
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from seed_demo import initialize_demo
from server import PortalHandler, PortalServer, connect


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

    def test_parent_children_are_scoped(self):
        self.assertEqual([c["student_id"] for c in self.data("/api/children")["children"]], [101, 102, 103])
        self.assertEqual([c["student_id"] for c in self.data("/api/children", 2)["children"]], [201])

    def test_absence_counts_do_not_count_multi_day_notes_twice(self):
        records = self.data("/api/absences")["absences"]
        self.assertEqual(len(records), 9)
        self.assertEqual(len({r["absence_id"] for r in records}), 9)
        self.assertEqual(sum(r["status"] == "excused" for r in records), 4)
        self.assertEqual(sum(r["status"] == "pending" for r in records), 2)
        self.assertEqual(sum(not r["notes"] for r in records), 2)

    def test_inclusive_absence_date_filter_and_distinct_note(self):
        query = "?start_date=2026-10-07&end_date=2026-10-08"
        absences = self.data("/api/absences" + query)["absences"]
        self.assertEqual({a["absence_date"] for a in absences}, {"2026-10-07", "2026-10-08"})
        notes = self.data("/api/notes" + query)["notes"]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["note_id"], 1002)
        self.assertEqual(notes[0]["absence_dates"], ["2026-10-07", "2026-10-08"])

    def test_child_name_and_status_filters(self):
        records = self.data("/api/absences?q=eMmA&status=pending")["absences"]
        self.assertEqual([(r["student_id"], r["absence_date"]) for r in records], [(102, "2026-10-26")])
        self.assertEqual(len(self.data("/api/absences?student_id=101")["absences"]), 5)

    def test_empty_student(self):
        self.assertEqual(self.data("/api/absences?student_id=103")["absences"], [])
        self.assertEqual(self.data("/api/notes?student_id=103")["notes"], [])

    def test_foreign_child_is_not_accessible(self):
        cookie = self.login(1)
        for route in ("/api/absences?student_id=201", "/api/notes?student_id=201"):
            self.assertEqual(self.request(route, cookie=cookie)[0], 404)

    def test_foreign_note_detail_and_blob_are_not_accessible(self):
        cookie = self.login(1)
        for route in ("/api/notes/2001", "/api/notes/2001/file", "/api/notes/2001/file?view=1"):
            self.assertEqual(self.request(route, cookie=cookie)[0], 404)
        own = self.data("/api/notes", 2)["notes"]
        self.assertEqual([r["note_id"] for r in own], [2001])

    def test_note_detail_has_full_range_even_if_list_filtered(self):
        listed = self.data("/api/notes?start_date=2026-10-08&end_date=2026-10-08")["notes"]
        self.assertEqual(listed[0]["absence_dates"], ["2026-10-08"])
        detail = self.data("/api/notes/1002")["note"]
        self.assertEqual(detail["absence_dates"], ["2026-10-07", "2026-10-08"])

    def test_owned_note_blob_matches_preview(self):
        cookie = self.login(1)
        note = self.data("/api/notes/1001")["note"]
        status, headers, content = self.request("/api/notes/1001/file", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(content.decode(), note["preview_text"])
        self.assertIn("FICTIONAL SAMPLE", content.decode())

    def test_rejected_note_does_not_mean_missing_note(self):
        records = self.data("/api/absences?start_date=2026-10-13&end_date=2026-10-13")["absences"]
        self.assertEqual(records[0]["status"], "unexcused")
        self.assertEqual(records[0]["notes"][0]["review_status"], "rejected")

    def test_invalid_filters(self):
        cookie = self.login(1)
        for query in ("start_date=2026-02-30", "start_date=2026-11-02&end_date=2026-11-01",
                      "start_date=20261008", "status=approved", "student_id=abc", "q=" + "a" * 101):
            with self.subTest(query=query):
                self.assertEqual(self.request("/api/absences?" + query, cookie=cookie)[0], 400)

    def test_search_input_is_literal(self):
        self.assertEqual(self.data("/api/absences?q=%25")["absences"], [])
        self.assertEqual(self.data("/api/absences?q=%27%20OR%201=1--")["absences"], [])

    def test_tampered_cookie_fails(self):
        cookie = self.login(1)
        tampered = cookie[:-1] + ("0" if cookie[-1] != "0" else "1")
        self.assertEqual(self.request("/api/children", cookie=tampered)[0], 401)

    def test_cross_origin_login_rejected(self):
        self.assertEqual(self.request("/api/demo/login", "POST", {"user_id": 1},
            headers={"Origin": "https://other.example"})[0], 403)

    def test_static_file_allowlist(self):
        self.assertEqual(self.request("/")[0], 200)
        self.assertEqual(self.request("/server.py")[0], 404)
        self.assertEqual(self.request("/../schema.sql")[0], 404)

    def test_note_cannot_be_linked_to_another_student(self):
        with connect(self.path) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO absence_note_assoc VALUES (?, ?)", (6, 1001))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO absence_note_assoc VALUES (?, ?)", (10, 1001))
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_seed_is_idempotent_and_rejects_unrelated_database(self):
        initialize_demo(self.path)
        self.assertEqual(len(self.data("/api/absences")["absences"]), 9)
        with tempfile.TemporaryDirectory() as directory:
            foreign = Path(directory) / "team.sqlite3"
            with sqlite3.connect(foreign) as db:
                db.execute("CREATE TABLE unrelated (id INTEGER)")
            with self.assertRaises(ValueError):
                initialize_demo(foreign)


if __name__ == "__main__":
    unittest.main()
