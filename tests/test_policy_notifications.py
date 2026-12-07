"""F7 policy entry points and F8 delivery from real portal HTTP routes."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from support import NOAH, ServerTestCase, connect, initialize_demo

import notifications


class PolicyNotificationTests(ServerTestCase):
    def parent_note(self, cookie, expect=201):
        result = self.json("/api/notes", cookie, "POST", {
            "method": "template", "student_id": NOAH, "note_type": "parent",
            "start_date": "2026-09-28", "end_date": "2026-09-28",
            "signer": "Maria Bennett", "reason": "Fictional appointment",
        }, expect)
        return result.get("note", {}).get("note_id")

    def provider_payload(self, parent):
        code = self.json("/api/provider-codes", parent, "POST", {"student_id": NOAH}, 201)["code"]
        return {"code": code, "method": "template", "start_date": "2026-09-28",
                "end_date": "2026-09-28", "reason": "Fictional provider statement"}

    def review(self, cookie, note_id, status, comment, expect=200):
        self.json(f"/api/staff/notes/{note_id}/review", cookie, "POST",
                  {"review_status": status, "comment": comment}, expect)

    def inbox(self, cookie):
        status, headers, body = self.request("/demo-inbox", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        return body.decode()

    def drain_capture(self):
        delivered = 0
        while notifications.deliver_next(self.path):
            delivered += 1
        return delivered

    def test_policy_page_and_submission_links(self):
        status, headers, body = self.request("/absence-policy")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        for phrase in (b"three school days", b"Accepted reasons", b"Illness or injury",
                       b"family emergency", b"How to write a valid note", b"PDF, PNG, or JPEG"):
            self.assertIn(phrase, body)
        self.assertNotIn(b"Maria Bennett", body)
        portal = self.request("/")[2]
        for form_id in (b"submit-form", b"doctor-note-form"):
            form = portal.split(b'id="' + form_id + b'"', 1)[1].split(b"</form>", 1)[0]
            self.assertIn(b'href="/absence-policy"', form)

    def test_all_events_are_delivered_to_each_actual_sender(self):
        parent, doctor, staff = (self.login(name) for name in ("maria", "sam", "casey"))
        for sender, endpoint in ((parent, "/api/notes"), (doctor, "/api/doctor/notes")):
            for decision in ("approved", "rejected", "needs_correction"):
                with self.subTest(endpoint=endpoint, decision=decision):
                    if sender == parent:
                        note = self.parent_note(parent)
                    else:
                        result = self.json(endpoint, doctor, "POST", self.provider_payload(parent), 201)
                        note = result["note"]["note_id"]
                    self.review(staff, note, decision, f"Fictional {decision} comment")
        self.assertEqual(self.drain_capture(), 12)
        self.assertEqual(self.drain_capture(), 0)

        for sender, recipient, other in (
            (parent, "maria@example.test", "dr.sam@example.test"),
            (doctor, "dr.sam@example.test", "maria@example.test"),
        ):
            inbox = self.inbox(sender)
            self.assertEqual(inbox.count("Status: Received"), 3)
            self.assertEqual(inbox.count(recipient), 6)
            self.assertNotIn(other, inbox)
            self.assertNotIn("Noah Bennett", inbox)
            self.assertNotIn("Fictional provider statement", inbox)
            for label in ("Approved", "Rejected", "Returned for correction"):
                self.assertEqual(inbox.count(f"Status: {label}"), 1)
            for decision in ("approved", "rejected", "needs_correction"):
                self.assertIn(f"Fictional {decision} comment", inbox)
        self.assertIn("Your note updates will appear here", self.inbox(self.login("daniel")))
        self.assertEqual(self.request("/demo-inbox", cookie=staff)[0], 403)
        self.assertEqual(self.request("/demo-inbox")[0], 401)

    def test_comment_is_escaped_and_denied_review_queues_nothing(self):
        parent, staff = self.login("maria"), self.login("casey")
        note = self.parent_note(parent)
        self.review(parent, note, "approved", "Wrong role", 403)
        self.review(staff, 2001, "approved", "Wrong campus", 404)
        self.review(staff, note, "approved", "<img src=x onerror=alert(1)>")
        self.review(staff, note, "rejected", "Duplicate decision", 409)
        self.assertEqual(self.drain_capture(), 2)
        inbox = self.inbox(parent)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", inbox)
        self.assertNotIn("<img src=x", inbox)
        self.assertNotIn("Wrong role", inbox)
        self.assertNotIn("Wrong campus", inbox)
        self.assertNotIn("Duplicate decision", inbox)

    def test_queue_failure_rolls_back_parent_note_doctor_code_and_review(self):
        parent, doctor, staff = (self.login(name) for name in ("maria", "sam", "casey"))
        payload = self.provider_payload(parent)
        with connect(self.path) as db:
            db.execute("""
                CREATE TRIGGER reject_queue_insert BEFORE INSERT ON note_notifications
                BEGIN SELECT RAISE(ABORT, 'simulated outbox failure'); END
            """)
            note_count = db.execute("SELECT count(*) FROM notes").fetchone()[0]
        self.parent_note(parent, expect=500)
        self.json("/api/doctor/notes", doctor, "POST", payload, 500)
        self.review(staff, 1001, "approved", "Please commit.", 500)
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM notes").fetchone()[0], note_count)
            self.assertIsNone(db.execute("SELECT used_at FROM provider_codes").fetchone()[0])
            self.assertEqual(db.execute(
                "SELECT review_status FROM note_metadata WHERE note_id = 1001"
            ).fetchone()[0], "pending")
            self.assertIsNone(db.execute(
                "SELECT review_id FROM note_review_history WHERE note_id = 1001"
            ).fetchone())
        self.assertEqual(self.drain_capture(), 0)

    def test_existing_database_gets_empty_queue_on_restart(self):
        with connect(self.path) as db:
            db.execute("DROP TABLE note_notifications")
            saved_notes = db.execute("SELECT count(*) FROM notes").fetchone()[0]
        initialize_demo(self.path)
        initialize_demo(self.path)
        self.assertEqual(self.drain_capture(), 0)
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM notes").fetchone()[0], saved_notes)
        self.parent_note(self.login("maria"))
        self.assertEqual(self.drain_capture(), 1)

    def test_smtp_failure_retries_with_same_message_id_and_keeps_note(self):
        parent = self.login("maria")
        note_id = self.parent_note(parent)
        smtp = notifications.SmtpSettings("smtp.example.test", 587, "attendance@example.test")
        with patch.object(notifications.SmtpSettings, "send", side_effect=[OSError(), None]) as send:
            with patch.object(notifications.time, "time", return_value=10):
                self.assertTrue(notifications.deliver_next(self.path, smtp))
                self.assertFalse(notifications.deliver_next(self.path, smtp))
            with patch.object(notifications.time, "time", return_value=12):
                self.assertTrue(notifications.deliver_next(self.path, smtp))
        first, retry = [call.args[0] for call in send.call_args_list]
        self.assertEqual(first["Message-ID"], retry["Message-ID"])
        self.assertEqual(first["To"], "maria@example.test")
        self.assertEqual(first["From"], "attendance@example.test")
        self.assertEqual(first["Subject"], "SchoolNote: Received")
        self.assertIn(f"#{note_id}", first.get_content())
        self.assertFalse(list(first.iter_attachments()))
        self.assertNotIn("Status: Received", self.inbox(parent))
        with connect(self.path) as db:
            row = db.execute("SELECT attempts, delivery_channel FROM note_notifications").fetchone()
            self.assertEqual(tuple(row), (2, "smtp"))

    def test_competing_workers_claim_one_event(self):
        self.parent_note(self.login("maria"))
        smtp = notifications.SmtpSettings("smtp.example.test", 587, "attendance@example.test")
        with patch.object(notifications.SmtpSettings, "send") as send, ThreadPoolExecutor(2) as workers:
            results = list(workers.map(lambda _: notifications.deliver_next(self.path, smtp), range(2)))
        self.assertCountEqual(results, [True, False])
        send.assert_called_once()

    def test_smtp_requires_tls_before_authentication_and_send(self):
        smtp = notifications.SmtpSettings("smtp.example.test", 587, "attendance@example.test",
                                          "demo-user", "demo-secret")
        self.parent_note(self.login("maria"))
        with patch.object(notifications.smtplib, "SMTP") as connect_smtp:
            self.assertTrue(notifications.deliver_next(self.path, smtp))
        connect_smtp.assert_called_once_with("smtp.example.test", 587, timeout=5)
        client = connect_smtp.return_value
        self.assertEqual([call[0] for call in client.method_calls],
                         ["starttls", "login", "send_message", "close"])
        client.login.assert_called_once_with("demo-user", "demo-secret")

    def test_smtp_mode_hides_demo_inbox(self):
        self.server.demo_inbox = False
        parent = self.login("maria")
        self.assertFalse(self.json("/api/session", parent)["user"]["demo_inbox"])
        self.assertEqual(self.request("/demo-inbox", cookie=parent)[0], 404)
