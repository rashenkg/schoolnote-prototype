"""Authentication, user management and doctor portal behaviour."""
import base64
import json
import socket
import time
import unittest

import auth
import doctor
from support import EMAILS, LUCAS, NOAH, PASSWORD, ServerTestCase, connect

PDF = b"%PDF-1.4\nfictional sample\n%%EOF\n"


class AuthTests(ServerTestCase):
    def attempt(self, email, password):
        return self.request("/api/auth/login", "POST", {"email": email, "password": password})

    def test_demo_login_is_gone_and_session_lists_no_accounts(self):
        self.assertEqual(self.request("/api/demo/login", "POST", {"user_id": 1})[0], 404)
        _, _, body = self.request("/api/session")
        self.assertEqual(json.loads(body), {"user": None, "csrf_token": None})

    def test_passwords_and_tokens_are_not_stored_in_clear(self):
        cookie = self.login("maria")
        token = cookie.split("=", 1)[1]
        with connect(self.path) as db:
            dump = "\n".join(db.iterdump())
        self.assertNotIn(PASSWORD, dump)
        self.assertNotIn(token, dump)

    def test_cookie_flags(self):
        _, headers, _ = self.attempt(EMAILS["maria"], PASSWORD)
        for flag in ("HttpOnly", "SameSite=Strict"):
            self.assertIn(flag, headers["Set-Cookie"])

    def test_unknown_and_wrong_password_look_the_same(self):
        unknown = self.attempt("nobody@example.test", PASSWORD)
        wrong = self.attempt(EMAILS["maria"], "wrong password here")
        self.assertEqual((unknown[0], unknown[2]), (wrong[0], wrong[2]))
        self.assertEqual(unknown[0], 401)

    def test_lockout_after_repeated_failures(self):
        for _ in range(auth.MAX_FAILED_ATTEMPTS):
            self.assertEqual(self.attempt(EMAILS["maria"], "wrong password here")[0], 401)
        self.assertEqual(self.attempt(EMAILS["maria"], PASSWORD)[0], 401)
        with connect(self.path) as db:
            db.execute("UPDATE accounts SET locked_until = 0")
        self.assertEqual(self.attempt(EMAILS["maria"], PASSWORD)[0], 200)

    def test_logout_revokes_the_token_on_the_server(self):
        cookie = self.login("maria")
        self.json("/api/logout", cookie, "POST")
        self.assertEqual(self.request("/api/children", cookie=cookie)[0], 401)

    def test_idle_and_absolute_expiry(self):
        for column, age in (("last_seen_at", auth.IDLE_SECONDS), ("created_at", auth.SESSION_SECONDS)):
            with self.subTest(column=column):
                cookie = self.login("maria")
                with connect(self.path) as db:
                    db.execute(f"UPDATE auth_sessions SET {column} = {column} - ?", (age + 1,))
                self.assertEqual(self.request("/api/children", cookie=cookie)[0], 401)

    def test_changes_require_the_csrf_token(self):
        cookie = self.login("maria")
        for headers in ({"X-CSRF-Token": ""}, {"X-CSRF-Token": "wrong"}):
            status = self.request("/api/provider-codes", "POST", {"student_id": NOAH},
                                  cookie, headers)[0]
            self.assertEqual(status, 403)

    def test_cross_origin_sign_in_is_refused(self):
        status = self.request("/api/auth/login", "POST",
                              {"email": EMAILS["maria"], "password": PASSWORD},
                              headers={"Origin": "http://evil.example"})[0]
        self.assertEqual(status, 403)

    def test_temporary_password_must_be_changed_first(self):
        with connect(self.path) as db:
            db.execute("UPDATE accounts SET must_change_password = 1")
        cookie = self.login("maria")
        other = self.login("maria")
        self.assertEqual(self.request("/api/children", cookie=cookie)[0], 403)
        for new in ("short", "aaaaaaaaaaaaaaaa", "my password is long", PASSWORD):
            body = {"current_password": PASSWORD, "new_password": new}
            self.assertEqual(self.request("/api/auth/password", "POST", body, cookie)[0], 400, new)
        body = {"current_password": PASSWORD, "new_password": "violet-lantern-orbit-42"}
        status, headers, _ = self.request("/api/auth/password", "POST", body, cookie)
        self.assertEqual(status, 200)
        # Both old sessions end; only the freshly issued one works.
        for old in (cookie, other):
            self.assertEqual(self.request("/api/children", cookie=old)[0], 401)
        fresh = headers["Set-Cookie"].split(";", 1)[0]
        self.assertEqual(self.request("/api/children", cookie=fresh)[0], 200)

    def test_guessing_the_current_password_ends_the_session(self):
        cookie = self.login("maria")
        body = {"current_password": "not it at all", "new_password": "violet-lantern-orbit-42"}
        for _ in range(auth.MAX_FAILED_ATTEMPTS):
            self.request("/api/auth/password", "POST", body, cookie)
        self.assertEqual(self.request("/api/children", cookie=cookie)[0], 401)

    def test_session_revoked_during_a_slow_upload_is_refused(self):
        cookie = self.login("maria")
        body = json.dumps({"student_id": NOAH}).encode()
        head = (f"POST /api/provider-codes HTTP/1.1\r\nHost: 127.0.0.1:{self.server.server_port}\r\n"
                f"Cookie: {cookie}\r\nX-CSRF-Token: {self.csrf[cookie]}\r\n"
                f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n").encode()
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=10) as client:
            client.sendall(head)
            time.sleep(0.3)  # Let the first session check pass while the body is pending.
            with connect(self.path) as db:
                db.execute("DELETE FROM auth_sessions")
            client.sendall(body)
            self.assertIn(b" 401 ", client.recv(4096).split(b"\r\n", 1)[0])
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM provider_codes").fetchone()[0], 0)

    def test_roles_are_isolated(self):
        routes = {"parent": "/api/children", "attendance_staff": "/api/staff/overview",
                  "admin": "/api/admin/users", "doctor": "/api/doctor/notes"}
        people = {"parent": "maria", "attendance_staff": "casey", "admin": "alex", "doctor": "sam"}
        for role, person in people.items():
            cookie = self.login(person)
            for owner, route in routes.items():
                with self.subTest(role=role, route=route):
                    expected = 200 if owner == role else 403
                    self.assertEqual(self.request(route, cookie=cookie)[0], expected)


class AdminTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.login("alex")

    def new_staff(self, **changes):
        body = {"email": "New.Person@example.test", "first_name": "New", "last_name": "Person",
                "role": "attendance_staff", "campus_ids": [1]}
        body.update(changes)
        return body

    def edit(self, account, expect=200, **changes):
        body = {"email": account["email"], "first_name": account["user_fname"],
                "last_name": account["user_lname"], "phone": account["user_phone"],
                **{k: account[k] for k in ("role", "active", "campus_ids", "student_ids")},
                "clinic": account["clinic"], "license_number": account["license_number"]}
        body.update(changes)
        return self.json(f"/api/admin/users/{account['user_id']}", self.admin, "POST", body, expect)

    def account(self, name):
        users = self.json("/api/admin/users", self.admin)["users"]
        return next(u for u in users if u["email"] == EMAILS[name])

    def test_created_account_signs_in_with_temporary_password(self):
        made = self.json("/api/admin/users", self.admin, "POST", self.new_staff(), 201)
        self.assertEqual(made["account"]["email"], "new.person@example.test")
        self.assertTrue(made["account"]["must_change_password"])
        cookie = self.sign_in("new.person@example.test", made["temporary_password"])
        self.assertEqual(self.request("/api/staff/overview", cookie=cookie)[0], 403)
        listing = self.request("/api/admin/users", cookie=self.admin)[2]
        self.assertNotIn(b"password_hash", listing)
        self.assertNotIn(made["temporary_password"].encode(), listing)

    def test_invalid_accounts_are_refused_without_leftovers(self):
        def count():
            with connect(self.path) as db:
                return db.execute("SELECT count(*) FROM users").fetchone()[0]
        before = count()
        for changes, status in (({"email": "bad"}, 400), ({"role": "root"}, 400),
                                ({"campus_ids": []}, 400), ({"campus_ids": [99]}, 400),
                                ({"role": "parent", "student_ids": []}, 400),
                                ({"role": "doctor", "clinic": ""}, 400),
                                ({"email": EMAILS["casey"]}, 409)):
            with self.subTest(changes=changes):
                self.json("/api/admin/users", self.admin, "POST", self.new_staff(**changes), status)
        self.assertEqual(count(), before)

    def test_disabling_ends_sessions_and_blocks_sign_in(self):
        casey = self.login("casey")
        self.edit(self.account("casey"), active=False)
        self.assertEqual(self.request("/api/staff/overview", cookie=casey)[0], 401)
        self.assertEqual(self.request("/api/auth/login", "POST",
                         {"email": EMAILS["casey"], "password": PASSWORD})[0], 401)

    def test_reassigning_school_ends_sessions_and_changes_scope(self):
        casey = self.login("casey")
        self.edit(self.account("casey"), campus_ids=[2])
        self.assertEqual(self.request("/api/staff/overview", cookie=casey)[0], 401)
        overview = self.json("/api/staff/overview", self.login("casey"))
        self.assertEqual(overview["campus_names"], ["Riverbend School"])

    def test_reset_password(self):
        casey = self.login("casey")
        user_id = self.user_id(EMAILS["casey"])
        result = self.json(f"/api/admin/users/{user_id}/reset-password", self.admin, "POST", {})
        self.assertEqual(self.request("/api/staff/overview", cookie=casey)[0], 401)
        self.sign_in(EMAILS["casey"], result["temporary_password"])

    def test_administrator_cannot_lock_everyone_out(self):
        me = self.account("alex")
        self.edit(me, 409, active=False)
        self.edit(me, 409, role="attendance_staff", campus_ids=[1])
        self.json(f"/api/admin/users/{me['user_id']}/reset-password", self.admin, "POST", {}, 409)

    def test_parent_role_cannot_become_staff(self):
        self.edit(self.account("maria"), 400, role="admin")

    def test_audit_trail_records_actor_and_target(self):
        self.edit(self.account("casey"), active=False)
        entry = self.json("/api/admin/audit", self.admin)["entries"][0]
        self.assertEqual((entry["action"], entry["actor_email"], entry["target_email"]),
                         ("account_updated", EMAILS["alex"], EMAILS["casey"]))


class DoctorTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.maria = self.login("maria")
        self.sam = self.login("sam")

    def code(self, student=NOAH, cookie=None):
        return self.json("/api/provider-codes", cookie or self.maria, "POST",
                         {"student_id": student}, 201)["code"]

    def note(self, code, **changes):
        body = {"code": code, "method": "template", "start_date": "2026-09-28",
                "end_date": "2026-09-28", "reason": "Fictional visit."}
        body.update(changes)
        return body

    def send(self, body, expect=201, cookie=None):
        return self.json("/api/doctor/notes", cookie or self.sam, "POST", body, expect)

    def lookup(self, code, expect=200):
        return self.json("/api/doctor/lookup", self.sam, "POST", {"code": code}, expect)

    def test_submission_reaches_parent_and_staff_with_provider_identity(self):
        code = self.code()
        student = self.lookup(code.lower())["student"]
        self.assertEqual(set(student), {"student_fname", "student_lname", "grade", "campus_name"})
        note_id = self.send(self.note(code, signer="Forged Name", clinic="Forged"))["note"]["note_id"]
        casey = self.login("casey")
        detail = self.json(f"/api/staff/notes/{note_id}", casey)["note"]
        self.assertEqual(detail["provider"]["provider_name"], "Sam Okafor")
        self.assertNotIn("Forged", detail["preview_text"])
        parent_view = self.json(f"/api/notes/{note_id}", self.maria)["note"]
        self.assertEqual(parent_view["provider"]["license_number"], "DEMO-0000")
        self.json(f"/api/staff/notes/{note_id}/review", casey, "POST",
                  {"review_status": "needs_correction", "comment": "Add the visit date."})
        mine = self.json("/api/doctor/notes", self.sam)["notes"]
        self.assertEqual((mine[0]["review_status"], mine[0]["review_comment"]),
                         ("needs_correction", "Add the visit date."))

    def test_parent_entered_doctor_note_has_no_provider(self):
        detail = self.json("/api/notes/1001", self.maria)["note"]
        self.assertIsNone(detail["provider"])

    def test_code_works_once(self):
        code = self.code()
        self.send(self.note(code))
        self.send(self.note(code), 404)
        self.lookup(code, 404)
        self.assertEqual(self.json("/api/provider-codes", self.maria)["codes"][0]["state"], "used")

    def test_refused_submission_keeps_the_code(self):
        code = self.code()
        self.send(self.note(code, start_date="2026-09-29", end_date="2026-09-29"), 409)
        self.send(self.note(code))

    def test_cancelled_and_expired_codes_fail(self):
        cancelled = self.code()
        code_id = self.json("/api/provider-codes", self.maria)["codes"][0]["code_id"]
        self.json(f"/api/provider-codes/{code_id}/revoke", self.maria, "POST", {})
        self.send(self.note(cancelled), 404)
        expired = self.code()
        with connect(self.path) as db:
            db.execute("UPDATE provider_codes SET expires_at = 1")
        self.send(self.note(expired), 404)

    def test_parent_cannot_issue_or_cancel_for_another_family(self):
        self.json("/api/provider-codes", self.maria, "POST", {"student_id": LUCAS}, 404)
        self.code()
        code_id = self.json("/api/provider-codes", self.maria)["codes"][0]["code_id"]
        daniel = self.login("daniel")
        self.json(f"/api/provider-codes/{code_id}/revoke", daniel, "POST", {}, 404)
        self.assertEqual(self.json("/api/provider-codes", daniel)["codes"], [])

    def test_unlinking_a_parent_cancels_their_codes(self):
        code = self.code()
        admin = self.login("alex")
        self.json(f"/api/admin/users/1", admin, "POST", {
            "email": EMAILS["maria"], "first_name": "Maria", "last_name": "Bennett",
            "role": "parent", "active": True, "student_ids": [102]})
        self.lookup(code, 404)

    def test_guessing_codes_is_limited(self):
        for _ in range(doctor.MAX_BAD_CODES):
            self.lookup("AAAAAAAAAA", 404)
        self.lookup(self.code(), 429)

    def test_doctors_see_only_their_own_notes_and_no_student_records(self):
        note_id = self.send(self.note(self.code()))["note"]["note_id"]
        status, headers, _ = self.request(f"/api/doctor/notes/{note_id}/file", cookie=self.sam)
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        for other in (1001, 2001):
            self.assertEqual(self.request(f"/api/doctor/notes/{other}/file", cookie=self.sam)[0], 404)
        for route in ("/api/absences", "/api/notes", f"/api/notes/{note_id}", "/api/staff/overview"):
            self.assertEqual(self.request(route, cookie=self.sam)[0], 403)

    def test_date_probing_is_limited(self):
        code = self.code()
        wrong = self.note(code, start_date="2026-09-29", end_date="2026-09-29")
        for _ in range(doctor.MAX_BAD_CODES):
            self.send(wrong, 409)
        self.send(self.note(code), 429)

    def test_scan_upload_and_type_check(self):
        scan = {"method": "scan", "filename": "visit.pdf",
                "file_data": base64.b64encode(PDF).decode()}
        bad = dict(scan, file_data=base64.b64encode(b"<script>").decode())
        code = self.code()
        self.send(self.note(code, **bad), 400)
        note_id = self.send(self.note(code, **scan))["note"]["note_id"]
        self.assertEqual(self.request(f"/api/doctor/notes/{note_id}/file", cookie=self.sam)[2], PDF)


if __name__ == "__main__":
    unittest.main()
