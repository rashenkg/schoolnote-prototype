"""F3 regression tests through the same HTTP boundaries as the portals."""
import base64
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from support import DANIEL, NOAH, ServerTestCase, connect, initialize_demo

from notifications import deliver_next

DATES = {"start_date": "2026-09-28", "end_date": "2026-09-28"}
COMMENT = "Please update the date and reason."


class CorrectionTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.maria = self.login("maria")
        self.casey = self.login("casey")

    def submit_parent(self):
        payload = {**DATES, "student_id": NOAH, "method": "template", "note_type": "parent",
                   "reason": "Original fictional appointment", "signer": "Maria Bennett"}
        return self.json("/api/notes", self.maria, "POST", payload, 201)["note"]["note_id"]

    def review(self, note_id, status, expect=200, **fields):
        return self.json(f"/api/staff/notes/{note_id}/review", self.casey, "POST",
                         {"review_status": status, "comment": COMMENT, **fields}, expect)

    def parent_note(self, note_id, cookie=None):
        return self.json(f"/api/notes/{note_id}", cookie or self.maria)["note"]

    def correction(self, review_id, **fields):
        return {**DATES, "correction_review_id": review_id, "method": "template",
                "reason": "Updated fictional appointment", "signer": "Maria Bennett", **fields}

    def test_parent_correction_keeps_id_and_history_and_delivers_receipt(self):
        note_id = self.submit_parent()
        self.review(note_id, "needs_correction")
        requested = self.parent_note(note_id)
        request = requested["correction_request"]
        self.assertEqual(request["comment"], COMMENT)
        self.assertFalse(requested["can_change"])  # F6 stays separate.
        self.review(note_id, "approved", 409)
        path = f"/api/notes/{note_id}/resubmit"
        payload = self.correction(request["review_id"], start_date="2026-10-22", end_date="2026-10-22")
        revised = self.json(path, self.maria, "POST", payload)["note"]
        self.assertEqual((revised["note_id"], revised["review_status"]), (note_id, "pending"))
        self.assertEqual(revised["linked_dates"], ["2026-10-22"])
        self.assertEqual(revised["submitted_at"], requested["submitted_at"])
        self.json(path, self.maria, "POST", payload, 409)
        latest = self.parent_note(note_id)
        self.assertIsNone(latest["correction_request"])
        self.assertFalse(latest["can_change"])
        self.assertIn("Updated fictional appointment", latest["preview_text"])
        self.assertEqual([v["change_type"] for v in latest["versions"]], ["resubmitted"])
        old = self.request(f"/api/notes/{note_id}/versions/1/file", cookie=self.maria)[2]
        self.assertIn(b"Original fictional appointment", old)
        self.review(note_id, "approved", 409, revision=0)
        self.review(note_id, "approved", revision=1)
        staff = self.json(f"/api/staff/notes/{note_id}", self.casey)["note"]
        self.assertEqual([r["review_status"] for r in staff["review_history"]],
                         ["approved", "needs_correction"])
        while deliver_next(self.path):
            pass
        inbox = self.request("/demo-inbox", cookie=self.maria)[2]
        self.assertEqual(inbox.count(b"Status: Resubmitted for review"), 1)
        for text in (b"Status: Received", b"Returned for correction", b"Status: Approved"):
            self.assertIn(text, inbox)

    def test_original_sender_only_and_stale_request_cannot_apply_to_new_cycle(self):
        note_id = self.submit_parent()
        path = f"/api/notes/{note_id}/resubmit"
        self.review(note_id, "needs_correction")
        first = self.parent_note(note_id)["correction_request"]["review_id"]
        daniel = self.login("daniel")
        self.json(path, daniel, "POST", self.correction(first), 404)
        with connect(self.path) as db:
            db.execute("INSERT INTO parent_student_assoc VALUES (?, ?)", (DANIEL, NOAH))
        self.assertIsNone(self.parent_note(note_id, daniel)["correction_request"])
        self.json(path, daniel, "POST", self.correction(first), 403)
        self.json(path, self.maria, "POST", self.correction(first, note_type="doctor"), 400)
        self.json(path, self.maria, "POST", self.correction(first))
        self.review(note_id, "needs_correction", revision=1)
        second = self.parent_note(note_id)["correction_request"]["review_id"]
        self.assertNotEqual(second, first)
        self.json(path, self.maria, "POST", self.correction(first), 409)
        self.json(path, self.maria, "POST", self.correction(second))
        self.assertEqual(len(self.parent_note(note_id)["versions"]), 2)

    def test_competing_resubmissions_create_one_version_and_one_receipt(self):
        note_id = self.submit_parent()
        self.review(note_id, "needs_correction")
        review_id = self.parent_note(note_id)["correction_request"]["review_id"]
        payload = self.correction(review_id)
        with ThreadPoolExecutor(max_workers=2) as pool:
            def submit_again(_):
                return self.request(f"/api/notes/{note_id}/resubmit", "POST", payload, self.maria)[0]

            statuses = list(pool.map(submit_again, range(2)))
        self.assertCountEqual(statuses, [200, 409])
        with connect(self.path) as db:
            self.assertEqual(db.execute(
                "SELECT count(*) FROM note_notifications WHERE resubmission_review_id = ?",
                (review_id,)).fetchone()[0], 1)
        self.assertEqual(len(self.parent_note(note_id)["versions"]), 1)

    def test_doctor_reuses_original_authorization_and_keeps_attendance_private(self):
        sam = self.login("sam")
        code = self.json("/api/provider-codes", self.maria, "POST", {"student_id": NOAH}, 201)["code"]
        result = self.json("/api/doctor/notes", sam, "POST",
                           {**DATES, "method": "template", "code": code, "reason": "Original statement"}, 201)
        note_id = result["note"]["note_id"]
        self.review(note_id, "needs_correction")
        details = f"/api/doctor/notes/{note_id}/correction"
        path = f"/api/doctor/notes/{note_id}/resubmit"
        correction = self.json(details, sam)["note"]
        self.assertEqual(correction["statement"], "Original statement")
        self.assertEqual(correction["correction_request"]["comment"], COMMENT)
        review_id = correction["correction_request"]["review_id"]
        self.assertIsNone(self.parent_note(note_id)["correction_request"])
        self.json(f"/api/notes/{note_id}/resubmit", self.maria, "POST", self.correction(review_id), 403)
        self.json("/api/doctor/notes/1001/correction", sam, expect=404)
        self.json(path, sam, "POST", self.correction(review_id, end_date="2026-09-27"), 400)
        revised = self.json(path, sam, "POST", self.correction(review_id, reason="Corrected provider statement"))["note"]
        self.assertEqual((revised["note_id"], revised["review_status"]), (note_id, "pending"))
        self.assertNotIn("linked_dates", revised)
        self.assertNotIn("unmatched_dates", revised)
        content = self.request(f"/api/doctor/notes/{note_id}/file", cookie=sam)[2]
        self.assertIn(b"Corrected provider statement", content)
        while deliver_next(self.path):
            pass
        self.assertIn(b"Status: Resubmitted for review", self.request("/demo-inbox", cookie=sam)[2])
        self.assertNotIn(b"Resubmitted for review", self.request("/demo-inbox", cookie=self.maria)[2])

    def test_receipt_error_rolls_back_note_dates_and_version(self):
        note_id = self.submit_parent()
        self.review(note_id, "needs_correction")
        before = self.parent_note(note_id)
        review_id = before["correction_request"]["review_id"]
        with connect(self.path) as db:
            db.execute("""CREATE TRIGGER reject_resubmission BEFORE INSERT ON note_notifications
                WHEN NEW.resubmission_review_id IS NOT NULL
                BEGIN SELECT RAISE(ABORT, 'simulated receipt failure'); END""")
        self.json(f"/api/notes/{note_id}/resubmit", self.maria, "POST",
                  self.correction(review_id, end_date="2026-09-29"), 409)
        self.assertEqual(self.parent_note(note_id), before)
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM note_resubmissions").fetchone()[0], 0)

    def test_attachment_can_be_retained_then_replaced_over_two_corrections(self):
        original = b"%PDF-1.4\noriginal classroom note"
        replacement = b"%PDF-1.4\nreplacement classroom note"
        payload = {**DATES, "method": "scan", "student_id": NOAH, "note_type": "parent",
                   "filename": "original.pdf", "file_data": base64.b64encode(original).decode()}
        note_id = self.json("/api/notes", self.maria, "POST", payload, 201)["note"]["note_id"]
        path = f"/api/notes/{note_id}"
        self.review(note_id, "needs_correction")
        request = self.parent_note(note_id)["correction_request"]["review_id"]
        self.json(path + "/resubmit", self.maria, "POST",
                  {**DATES, "method": "scan", "correction_review_id": request})
        self.assertEqual(self.request(path + "/file", cookie=self.maria)[2], original)
        self.review(note_id, "needs_correction", revision=1)
        request = self.parent_note(note_id)["correction_request"]["review_id"]
        self.json(path + "/resubmit", self.maria, "POST", {
            **DATES, "method": "scan", "correction_review_id": request, "filename": "replacement.pdf",
            "file_data": base64.b64encode(replacement).decode(),
        })
        self.assertEqual(self.request(path + "/file", cookie=self.maria)[2], replacement)
        self.assertEqual(self.request(path + "/versions/2/file", cookie=self.maria)[2], original)

    def test_legacy_email_queue_upgrades_without_replacing_delivered_messages(self):
        note_id = self.submit_parent()
        self.assertTrue(deliver_next(self.path))
        schema = Path(__file__).resolve().parents[1] / "notification_schema.sql"
        with connect(self.path) as db:
            db.execute("ALTER TABLE note_notifications RENAME TO newer_queue")
            for index in ("one_receipt_per_note", "one_receipt_per_resubmission", "pending_note_notifications"):
                db.execute(f"DROP INDEX {index}")
            db.executescript(schema.read_text(encoding="utf-8"))
            columns = ", ".join(row[1] for row in db.execute("PRAGMA table_info(note_notifications)"))
            db.execute(f"INSERT INTO note_notifications SELECT {columns} FROM newer_queue")
            db.execute("DROP TABLE newer_queue")
            original = dict(db.execute("SELECT * FROM note_notifications").fetchone())
        initialize_demo(self.path)
        initialize_demo(self.path)
        with connect(self.path) as db:
            upgraded = dict(db.execute("SELECT * FROM note_notifications").fetchone())
            self.assertIsNone(upgraded.pop("resubmission_review_id"))
            self.assertEqual(upgraded, original)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        self.review(note_id, "needs_correction")
        review_id = self.parent_note(note_id)["correction_request"]["review_id"]
        self.json(f"/api/notes/{note_id}/resubmit", self.maria, "POST", self.correction(review_id))
