"""F6: a parent can edit or withdraw a pending note, earlier versions are kept,
and nothing can change once the school has reviewed the note."""
import base64
import sqlite3
import time
import unittest

import auth
from support import EMMA, NOAH, PASSWORD, ServerTestCase, connect

PDF = b"%PDF-1.4\nfictional sample\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


class NoteChangeTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.maria = self.login("maria")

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

    def submit(self, payload):
        return self.json("/api/notes", self.maria, "POST", payload, 201)["note"]["note_id"]

    def detail(self, note_id, cookie=None):
        return self.json(f"/api/notes/{note_id}", cookie or self.maria)["note"]

    def edit(self, note_id, payload, cookie=None):
        payload = {key: value for key, value in payload.items() if key != "student_id"}
        return self.request(f"/api/notes/{note_id}/edit", "POST", payload, cookie or self.maria)[0]

    def withdraw(self, note_id, cookie=None):
        return self.request(f"/api/notes/{note_id}/withdraw", "POST", {}, cookie or self.maria)[0]

    def review(self, note_id, decision):
        casey = self.login("casey")
        return self.request(f"/api/staff/notes/{note_id}/review", "POST",
                            {"review_status": decision, "comment": "Checked."}, casey)[0]

    def test_edit_replaces_the_note_and_keeps_the_original(self):
        note_id = self.submit(self.template())
        before = self.detail(note_id)
        self.assertTrue(before["can_change"])
        self.assertEqual(before["template_fields"],
                         {"reason": "Fictional family appointment.", "signer": "Maria Bennett", "clinic": ""})
        result = self.json(f"/api/notes/{note_id}/edit", self.maria, "POST",
                           {k: v for k, v in self.template(reason="Corrected reason.",
                                                           end_date="2026-09-29").items()
                            if k != "student_id"})["note"]
        self.assertEqual(result["saved_version"], 1)
        self.assertEqual(result["claimed_dates"], ["2026-09-28", "2026-09-29"])

        after = self.detail(note_id)
        self.assertEqual(after["review_status"], "pending")
        self.assertIn("Corrected reason.", after["preview_text"])
        self.assertIn("Edited on:", after["preview_text"])
        self.assertEqual(after["template_fields"]["reason"], "Corrected reason.")
        self.assertEqual([v["change_type"] for v in after["versions"]], ["edited"])
        self.assertEqual(after["versions"][0]["claimed_dates"], ["2026-09-28"])
        status, _, original = self.request(f"/api/notes/{note_id}/versions/1/file", cookie=self.maria)
        self.assertEqual(status, 200)
        self.assertIn(b"Fictional family appointment.", original)
        self.assertNotIn(b"Corrected reason.", original)

    def test_edit_can_change_note_type_and_dates(self):
        note_id = self.submit(self.template())
        self.assertEqual(self.edit(note_id, self.template(
            note_type="doctor", signer="Dr. Example", clinic="Sample Clinic",
            start_date="2026-10-07", end_date="2026-10-08")), 200)
        after = self.detail(note_id)
        self.assertEqual(after["note_type"], "doctor")
        self.assertEqual(after["absence_dates"], ["2026-10-07", "2026-10-08"])
        self.assertEqual(after["template_fields"]["clinic"], "Sample Clinic")
        old_day = self.json("/api/absences?start_date=2026-09-28&end_date=2026-09-28&q=Noah", self.maria)
        self.assertNotIn(note_id, [n["note_id"] for n in old_day["absences"][0]["notes"]])

    def test_scan_edit_can_keep_or_replace_the_file(self):
        note_id = self.submit(self.scan())
        self.assertEqual(self.edit(note_id, {"method": "scan", "note_type": "parent",
                                             "start_date": "2026-09-28", "end_date": "2026-09-29"}), 200)
        self.assertEqual(self.request(f"/api/notes/{note_id}/file", cookie=self.maria)[2], PDF)
        self.assertEqual(self.edit(note_id, self.scan(PNG, filename="photo.png")), 200)
        after = self.detail(note_id)
        self.assertEqual(after["mime_type"], "image/png")
        self.assertEqual([v["version_number"] for v in after["versions"]], [2, 1])
        self.assertEqual(self.request(f"/api/notes/{note_id}/versions/1/file", cookie=self.maria)[2], PDF)

    def test_template_note_cannot_switch_to_scan_without_a_file(self):
        note_id = self.submit(self.template())
        self.assertEqual(self.edit(note_id, {"method": "scan", "note_type": "parent",
                                             "start_date": "2026-09-28", "end_date": "2026-09-28"}), 400)

    def test_withdraw_keeps_the_note_in_history_and_locks_it(self):
        note_id = self.submit(self.template())
        self.assertEqual(self.withdraw(note_id), 200)
        after = self.detail(note_id)
        self.assertEqual(after["review_status"], "withdrawn")
        self.assertFalse(after["can_change"])
        self.assertEqual(after["versions"][0]["change_type"], "withdrawn")
        absence = self.json("/api/absences?start_date=2026-09-28&end_date=2026-09-28&q=Noah", self.maria)
        self.assertEqual(absence["absences"][0]["notes"][0]["review_status"], "withdrawn")
        self.assertEqual(self.edit(note_id, self.template()), 409)
        self.assertEqual(self.withdraw(note_id), 409)
        self.assertEqual(self.review(note_id, "approved"), 409)
        casey = self.login("casey")
        listed = self.json("/api/staff/overview?review_status=withdrawn", casey)
        self.assertIn(note_id, [n["note_id"] for a in listed["absences"] for n in a["notes"]])

    def test_changes_send_no_extra_email(self):
        # F8 sends one receipt per note. Edits and withdrawals add no messages.
        note_id = self.submit(self.template())
        self.edit(note_id, self.template(reason="Second version."))
        self.withdraw(note_id)
        with connect(self.path) as db:
            count = db.execute("SELECT count(*) FROM note_notifications WHERE note_id = ?",
                               (note_id,)).fetchone()[0]
        self.assertEqual(count, 1)

    def test_reviewed_notes_cannot_change(self):
        note_id = self.submit(self.template())
        self.assertEqual(self.review(note_id, "needs_correction"), 200)
        self.assertFalse(self.detail(note_id)["can_change"])
        self.assertEqual(self.edit(note_id, self.template(reason="Too late.")), 409)
        self.assertEqual(self.withdraw(note_id), 409)
        for seeded in (1002, 1006):  # approved and rejected samples
            with self.subTest(note=seeded):
                self.assertEqual(self.withdraw(seeded), 409)

    def test_refused_edits_change_nothing(self):
        note_id = self.submit(self.template())
        with connect(self.path) as db:
            before = bytes(db.execute("SELECT note FROM notes WHERE note_id = ?", (note_id,)).fetchone()[0])
        for payload, expected in (
                (self.template(start_date="2026-09-29", end_date="2026-09-29"), 409),  # no absence
                (self.template(reason=""), 400),
                (self.template(method="fax"), 400)):
            with self.subTest(expected=expected):
                self.assertEqual(self.edit(note_id, payload), expected)
        status = self.request(f"/api/notes/{note_id}/edit", "POST",
                              self.template(student_id=EMMA), self.maria)[0]
        self.assertEqual(status, 400)
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM note_versions").fetchone()[0], 0)
            after = bytes(db.execute("SELECT note FROM notes WHERE note_id = ?", (note_id,)).fetchone()[0])
        self.assertEqual(after, before)

    def test_only_the_submitting_parent_can_change_a_note(self):
        note_id = self.submit(self.template())
        with connect(self.path) as db:  # a second guardian linked to the same child
            db.execute("""INSERT INTO users (user_id, user_fname, user_lname, user_email, user_phone)
                VALUES (40, 'Jordan', 'Bennett', 'jordan@example.test', '000-000-0000')""")
            db.execute("""INSERT INTO accounts (user_id, email, password_hash, role,
                must_change_password, created_at) VALUES (40, 'jordan@example.test', ?, 'parent', 0, ?)""",
                (auth.hash_password(PASSWORD), int(time.time())))
            db.execute("INSERT INTO campus_user_assoc VALUES (1, 40, 'parent')")
            db.execute("INSERT INTO parent_student_assoc VALUES (40, ?)", (NOAH,))
        jordan = self.sign_in("jordan@example.test")
        seen = self.detail(note_id, jordan)
        self.assertFalse(seen["can_change"])
        self.assertFalse(seen["submitted_by_you"])
        self.assertEqual(self.edit(note_id, self.template(), jordan), 403)
        self.assertEqual(self.withdraw(note_id, jordan), 403)

    def test_parent_cannot_change_a_note_a_doctor_sent(self):
        code = self.json("/api/provider-codes", self.maria, "POST", {"student_id": NOAH}, 201)["code"]
        sam = self.login("sam")
        note_id = self.json("/api/doctor/notes", sam, "POST", {
            "code": code, "method": "template", "start_date": "2026-09-28",
            "end_date": "2026-09-28", "reason": "Fictional visit."}, 201)["note"]["note_id"]
        seen = self.detail(note_id)
        self.assertFalse(seen["can_change"])
        self.assertEqual(self.edit(note_id, self.template()), 403)
        self.assertEqual(self.withdraw(note_id), 403)
        # Doctors have no parent routes, so they can't use F6 either.
        self.assertEqual(self.withdraw(note_id, sam), 403)

    def test_other_families_and_roles_cannot_reach_versions(self):
        note_id = self.submit(self.template())
        self.edit(note_id, self.template(reason="Second version."))
        daniel = self.login("daniel")
        path = f"/api/notes/{note_id}/versions/1/file"
        self.assertEqual(self.request(path, cookie=daniel)[0], 404)
        self.assertEqual(self.withdraw(note_id, daniel), 404)
        casey = self.login("casey")
        self.assertEqual(self.request(path, cookie=casey)[0], 403)
        staff_view = self.json(f"/api/staff/notes/{note_id}", casey)["note"]
        self.assertEqual(staff_view["versions"][0]["change_type"], "edited")
        status, _, body = self.request(f"/api/staff/notes/{note_id}/versions/1/file", cookie=casey)
        self.assertEqual(status, 200)
        self.assertIn(b"Fictional family appointment.", body)
        self.assertEqual(self.request(f"/api/notes/{note_id}/versions/9/file", cookie=self.maria)[0], 404)

    def test_withdraw_needs_the_csrf_token(self):
        note_id = self.submit(self.template())
        status = self.request(f"/api/notes/{note_id}/withdraw", "POST", {}, self.maria,
                              headers={"X-CSRF-Token": "wrong"})[0]
        self.assertEqual(status, 403)
        self.assertEqual(self.detail(note_id)["review_status"], "pending")

    def test_database_triggers_back_up_the_rules(self):
        with connect(self.path) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE notes SET note = x'00' WHERE note_id = 1002")  # approved
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE note_metadata SET review_status = 'withdrawn' WHERE note_id = 1002")
        note_id = self.submit(self.template())
        self.edit(note_id, self.template(reason="Second version."))
        with connect(self.path) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE note_versions SET note = x'00'")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM note_versions")


if __name__ == "__main__":
    unittest.main()
