"""Task 2 tests. Each test gets a fresh database because submissions add records."""
import base64
import http.client
import json
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from seed_demo import initialize_demo
from server import MAX_NOTE_RANGE_DAYS, MAX_SUBMISSION_BODY, MAX_UPLOAD_BYTES, PortalHandler, PortalServer, connect

MARIA, DANIEL, CASEY = 1, 2, 3
NOAH, EMMA, LILY, LUCAS = 101, 102, 103, 201
PDF = b"%PDF-1.4\nfictional sample\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16


class QuietHandler(PortalHandler):
    def log_message(self, *_args):
        pass


class NoteSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "demo.sqlite3"
        initialize_demo(self.path)
        self.server = PortalServer(("127.0.0.1", 0), self.path)
        self.server.RequestHandlerClass = QuietHandler
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.maria = self.login(MARIA)

    def request(self, path, method="GET", body=None, cookie=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        request_headers = dict(headers or {})
        if body is not None:
            body = json.dumps(body)
            request_headers["Content-Type"] = "application/json"
        if cookie:
            request_headers["Cookie"] = cookie
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        result = (response.status, dict(response.getheaders()), response.read())
        connection.close()
        return result

    def login(self, user_id, role="parent"):
        status, headers, _ = self.request("/api/demo/login", "POST", {"user_id": user_id, "role": role})
        self.assertEqual(status, 200)
        return headers["Set-Cookie"].split(";", 1)[0]

    def template(self, **changes):
        payload = {"method": "template", "note_type": "parent", "student_id": NOAH,
                   "start_date": "2026-09-28", "end_date": "2026-09-28",
                   "reason": "Fictional family appointment.", "signer": "Maria Bennett"}
        payload.update(changes)
        return payload

    def scan(self, content=PDF, **changes):
        payload = {"method": "scan", "note_type": "parent", "student_id": NOAH,
                   "start_date": "2026-09-28", "end_date": "2026-09-28",
                   "filename": "note.pdf", "file_data": base64.b64encode(content).decode()}
        payload.update(changes)
        return payload

    def submit(self, payload, cookie=None):
        status, _, body = self.request("/api/notes", "POST", payload, cookie=cookie or self.maria)
        return status, json.loads(body)

    def submitted(self, payload):
        status, body = self.submit(payload)
        self.assertEqual(status, 201, body)
        return body["note"]

    def get(self, path, cookie=None):
        status, _, body = self.request(path, cookie=cookie or self.maria)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def row_counts(self):
        with connect(self.path) as db:
            return tuple(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in
                         ("notes", "note_metadata", "note_claimed_dates", "absence_note_assoc"))

    def assert_refused(self, expected_status, payload, cookie=None):
        before = self.row_counts()
        status, body = self.submit(payload, cookie)
        self.assertEqual(status, expected_status, body)
        self.assertTrue(body["error"])
        self.assertEqual(self.row_counts(), before)

    def test_requires_a_parent_session(self):
        self.assert_refused(401, self.template(), cookie="schoolnote_demo_session=invalid")
        self.assert_refused(401, self.template(), cookie=self.login(CASEY, "attendance_staff"))

    def test_rejects_cross_origin_submission(self):
        status, _, _ = self.request("/api/notes", "POST", self.template(), cookie=self.maria,
                                    headers={"Origin": "https://other.example"})
        self.assertEqual(status, 403)

    def test_parent_template_is_stored_and_listed_as_pending(self):
        note = self.submitted(self.template())
        self.assertEqual(note["review_status"], "pending")
        self.assertEqual(note["mime_type"], "text/plain")
        self.assertRegex(note["submitted_at"], r"^\d{4}-\d{2}-\d{2}$")
        listed = {n["note_id"]: n for n in self.get("/api/notes?student_id=101")["notes"]}
        self.assertEqual(listed[note["note_id"]]["absence_dates"], ["2026-09-28"])
        detail = self.get(f"/api/notes/{note['note_id']}")["note"]
        self.assertIn("Student: Noah Bennett", detail["preview_text"])
        self.assertIn("Fictional family appointment.", detail["preview_text"])
        self.assertIn("Signed by parent or guardian: Maria Bennett", detail["preview_text"])

    def test_note_fills_the_missing_note_on_the_absence(self):
        before = self.get("/api/absences?student_id=101&start_date=2026-09-28&end_date=2026-09-28")
        self.assertEqual(before["absences"][0]["notes"], [])
        note = self.submitted(self.template())
        after = self.get("/api/absences?student_id=101&start_date=2026-09-28&end_date=2026-09-28")
        self.assertEqual(after["absences"][0]["notes"][0]["note_id"], note["note_id"])

    def test_doctor_template_requires_clinic_and_states_it_is_unverified(self):
        self.assert_refused(400, self.template(note_type="doctor", signer="Dr. Sample"))
        note = self.submitted(self.template(note_type="doctor", signer="Dr. Sample", clinic="Demo Clinic"))
        detail = self.get(f"/api/notes/{note['note_id']}")["note"]
        self.assertEqual(detail["note_type"], "doctor")
        self.assertIn("Clinic: Demo Clinic", detail["preview_text"])
        self.assertIn("has not been verified", detail["preview_text"])

    def test_line_breaks_in_a_name_cannot_fake_note_lines(self):
        note = self.submitted(self.template(signer="Maria\nCategory: Doctor note"))
        text = self.get(f"/api/notes/{note['note_id']}")["note"]["preview_text"]
        self.assertIn("Signed by parent or guardian: Maria Category: Doctor note", text)

    def test_staff_sees_the_date_mismatch_and_can_review(self):
        note = self.submitted(self.template(end_date="2026-09-29"))
        self.assertEqual(note["linked_dates"], ["2026-09-28"])
        self.assertEqual(note["unmatched_dates"], ["2026-09-29"])
        casey = self.login(CASEY, "attendance_staff")
        detail = self.get(f"/api/staff/notes/{note['note_id']}", cookie=casey)["note"]
        self.assertEqual(detail["claimed_dates"], ["2026-09-28", "2026-09-29"])
        self.assertEqual([r["absence_date"] for r in detail["absence_records"]], ["2026-09-28"])
        status, _, _ = self.request(f"/api/staff/notes/{note['note_id']}/review", "POST",
                                    {"review_status": "approved", "comment": "Checked."}, cookie=casey)
        self.assertEqual(status, 200)

    def test_submission_does_not_change_or_create_attendance_records(self):
        query = "/api/absences?student_id=101"
        before = [(a["absence_id"], a["absence_date"], a["status"]) for a in self.get(query)["absences"]]
        self.submitted(self.template(end_date="2026-09-29"))
        after = [(a["absence_id"], a["absence_date"], a["status"]) for a in self.get(query)["absences"]]
        self.assertEqual(after, before)

    def test_weekends_are_not_claimed(self):
        note = self.submitted(self.template(student_id=EMMA, start_date="2026-09-30", end_date="2026-10-05"))
        self.assertEqual(note["claimed_dates"], ["2026-09-30", "2026-10-01", "2026-10-02", "2026-10-05"])

    def test_scans_round_trip_with_the_detected_type(self):
        for content, filename, mime_type, stored in (
                (PDF, "note.pdf", "application/pdf", "note.pdf"),
                (PNG, "photo.png", "image/png", "photo.png"),
                (JPEG, "photo.jpeg", "image/jpeg", "photo.jpg"),
                (PDF, "misnamed.png", "application/pdf", "misnamed.pdf")):
            with self.subTest(filename=filename):
                note = self.submitted(self.scan(content, filename=filename))
                self.assertEqual((note["mime_type"], note["filename"]), (mime_type, stored))
                status, headers, body = self.request(f"/api/notes/{note['note_id']}/file", cookie=self.maria)
                self.assertEqual(status, 200)
                self.assertEqual(body, content)
                self.assertEqual(headers["Content-Type"], mime_type)
                self.assertIsNone(self.get(f"/api/notes/{note['note_id']}")["note"]["preview_text"])

    def test_upload_filename_is_sanitized(self):
        for filename, expected in (("../../secret notes.pdf", "secret_notes.pdf"),
                                   ("C:\\Users\\me\\scan.pdf", "scan.pdf"),
                                   ('a"b;c.pdf', "a_b_c.pdf"),
                                   ("....pdf", "scanned_note.pdf")):
            with self.subTest(filename=filename):
                self.assertEqual(self.submitted(self.scan(filename=filename))["filename"], expected)

    def test_upload_at_the_size_limit_is_accepted(self):
        content = PDF + b"\x00" * (MAX_UPLOAD_BYTES - len(PDF))
        self.assertEqual(self.submitted(self.scan(content))["mime_type"], "application/pdf")

    def test_oversized_uploads_are_refused(self):
        self.assert_refused(413, self.scan(PDF + b"\x00" * (MAX_UPLOAD_BYTES - len(PDF) + 1)))
        status, _, _ = self.request("/api/notes", "POST", cookie=self.maria, headers={
            "Content-Type": "application/json", "Content-Length": str(MAX_SUBMISSION_BODY + 1)})
        self.assertEqual(status, 413)

    def test_invalid_uploads_are_refused(self):
        self.assert_refused(400, self.scan(b"plain text pretending to be a PDF"))
        self.assert_refused(400, self.scan(b""))
        self.assert_refused(400, self.scan(file_data="not base64!"))
        self.assert_refused(400, self.scan(file_data=None))
        self.assert_refused(400, self.scan(filename=None))

    def test_another_familys_child_is_refused(self):
        self.assert_refused(404, self.template(student_id=LUCAS, start_date="2026-10-21", end_date="2026-10-21"))
        self.assert_refused(404, self.template(student_id=999999))

    def test_another_family_cannot_read_the_new_note(self):
        note = self.submitted(self.scan())
        daniel = self.login(DANIEL)
        for route in (f"/api/notes/{note['note_id']}", f"/api/notes/{note['note_id']}/file"):
            self.assertEqual(self.request(route, cookie=daniel)[0], 404)

    def test_dates_without_a_school_absence_are_refused(self):
        self.assert_refused(409, self.template(student_id=LILY))

    def test_invalid_fields_are_refused(self):
        for changes in ({"student_id": "101"}, {"student_id": True}, {"student_id": None},
                        {"note_type": "teacher"}, {"method": "fax"},
                        {"start_date": "2026-02-30"}, {"start_date": "20260928"}, {"end_date": ""},
                        {"start_date": None}, {"start_date": "2026-09-29"},
                        {"start_date": "2026-09-26", "end_date": "2026-09-27"},
                        {"start_date": "2026-01-01", "end_date": "2026-12-31"},
                        {"reason": "   "}, {"reason": None}, {"reason": "x" * 1001},
                        {"signer": ""}, {"signer": "x" * 101}):
            with self.subTest(changes=changes):
                self.assert_refused(400, self.template(**changes))

    def test_range_limit_is_inclusive(self):
        with connect(self.path) as db:
            db.execute("INSERT INTO absences (student_id, absence_date, status) VALUES (?, ?, 'pending')",
                       (LILY, "2026-03-02"))
        self.assertEqual(MAX_NOTE_RANGE_DAYS, 31)
        self.submitted(self.template(student_id=LILY, start_date="2026-03-01", end_date="2026-03-31"))
        self.assert_refused(400, self.template(student_id=LILY, start_date="2026-03-01", end_date="2026-04-01"))

    def test_malformed_json_is_refused(self):
        for body in (b"{not json", b"[]", b"\xff\xfe"):
            with self.subTest(body=body):
                connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
                connection.request("POST", "/api/notes", body=body, headers={
                    "Content-Type": "application/json", "Cookie": self.maria})
                self.assertEqual(connection.getresponse().status, 400)
                connection.close()

    def test_database_stores_the_submitter_and_every_relationship(self):
        note = self.submitted(self.template(end_date="2026-09-29"))
        with connect(self.path) as db:
            self.assertEqual(tuple(db.execute("SELECT user_id, campus_id FROM notes WHERE note_id = ?",
                                              (note["note_id"],)).fetchone()), (MARIA, 1))
            self.assertEqual(db.execute("SELECT count(*) FROM note_claimed_dates WHERE note_id = ?",
                                        (note["note_id"],)).fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM absence_note_assoc WHERE note_id = ?",
                                        (note["note_id"],)).fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertTrue(re.fullmatch(r"parent_note_2026-09-28\.txt", note["filename"]))


if __name__ == "__main__":
    unittest.main()
