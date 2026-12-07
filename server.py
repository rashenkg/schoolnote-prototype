#!/usr/bin/env python3
"""SchoolNote: parent, attendance staff, doctor and administrator portals.

Run: python3 server.py   (demo logins are listed in README.md)
This server deliberately binds ONLY to 127.0.0.1 and has no HTTPS. It is a
classroom prototype: do not deploy it or use it with real student data.
"""
import argparse
import hmac
import json
import re
import sqlite3
from datetime import date, datetime, timezone
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template
from typing import cast
from urllib.parse import parse_qs, urlsplit

import admin
import auth
import doctor
import help_requests
import manage
import note_changes
import notifications
from common import (APIError, MAX_UPLOAD_BYTES, connect, insert_note, single_line_field,
                    submission_dates, text_field, uploaded_note)
from seed_demo import ROOT, DEMO_FILENAME, initialize_demo

STATUSES = {"excused", "pending", "unexcused"}
MAX_BODY = 8192
# Base64 grows a file by a third; the rest leaves room for the other JSON fields.
MAX_SUBMISSION_BODY = MAX_UPLOAD_BYTES * 4 // 3 + 8192
# F9 messages can be 2,000 characters, which can pass MAX_BODY once encoded as JSON.
MAX_SUPPORT_BODY = 16 * 1024


def get_children(db, parent_id):
    return [dict(row) for row in db.execute("""
        SELECT s.student_id, s.student_fname, s.student_lname, s.grade,
               c.campus_name
        FROM students s
        JOIN parent_student_assoc p ON p.student_id = s.student_id
        JOIN campus c ON c.campus_id = s.campus_id
        WHERE p.parent_user_id = ? ORDER BY s.student_id
    """, (parent_id,))]


def filters(db, parent_id, query):
    """Build only fixed SQL fragments. All user input remains bound values."""
    where = ["p.parent_user_id = ?"]
    values = [parent_id]
    student_id = query.get("student_id", [""])[0]
    if student_id:
        if not student_id.isascii() or not student_id.isdigit():
            raise APIError(400, "Choose a valid student.")
        student_id = int(student_id)
        if not db.execute("""SELECT 1 FROM parent_student_assoc
                WHERE parent_user_id = ? AND student_id = ?""",
                (parent_id, student_id)).fetchone():
            raise APIError(404, "Student not found.")
        where.append("s.student_id = ?")
        values.append(student_id)
    dates = {}
    for key, op in (("start_date", ">="), ("end_date", "<=")):
        value = query.get(key, [""])[0]
        if value:
            try:
                parsed = date.fromisoformat(value)
                if parsed.isoformat() != value:
                    raise ValueError
            except ValueError:
                raise APIError(400, "Use a valid date in YYYY-MM-DD format.") from None
            dates[key] = value
            where.append(f"a.absence_date {op} ?")
            values.append(value)
    if dates.get("start_date", "") > dates.get("end_date", "9999-12-31"):
        raise APIError(400, "The start date must be on or before the end date.")
    status = query.get("status", [""])[0]
    if status:
        if status not in STATUSES:
            raise APIError(400, "Choose a valid attendance status.")
        where.append("a.status = ?")
        values.append(status)
    search = query.get("q", [""])[0].strip()
    if len(search) > 100:
        raise APIError(400, "Student search must be 100 characters or fewer.")
    if search:
        # instr treats %, _, quotes, etc. as literal text, not SQL patterns.
        where.append("instr(lower(s.student_fname || ' ' || s.student_lname), lower(?)) > 0")
        values.append(search)
    return " AND ".join(where), values


def get_absences(db, parent_id, query):
    where, values = filters(db, parent_id, query)
    records = [dict(row) for row in db.execute(f"""
        SELECT a.absence_id, a.absence_date, a.status, s.student_id,
               s.student_fname, s.student_lname, s.grade, c.campus_name
        FROM absences a
        JOIN students s ON s.student_id = a.student_id
        JOIN campus c ON c.campus_id = s.campus_id
        JOIN parent_student_assoc p ON p.student_id = s.student_id
        WHERE {where} ORDER BY a.absence_date DESC, a.absence_id DESC
    """, values)]
    # One row per absence; multiple linked documents never inflate counts.
    for record in records:
        record["notes"] = [dict(row) for row in db.execute("""
            SELECT n.note_id, m.note_type, m.review_status
            FROM absence_note_assoc link
            JOIN notes n ON n.note_id = link.note_id
            JOIN note_metadata m ON m.note_id = n.note_id
            WHERE link.absence_id = ? AND n.campus_id =
              (SELECT campus_id FROM students WHERE student_id = ?)
            ORDER BY n.note_id DESC
        """, (record["absence_id"], record["student_id"]))]
    return records


def get_notes(db, parent_id, query):
    where, values = filters(db, parent_id, query)
    rows = db.execute(f"""
        SELECT n.note_id, m.note_type, m.review_status, m.submitted_at,
               m.filename, m.mime_type, s.student_id, s.student_fname,
               s.student_lname, a.absence_date
        FROM notes n
        JOIN note_metadata m ON m.note_id = n.note_id
        JOIN absence_note_assoc link ON link.note_id = n.note_id
        JOIN absences a ON a.absence_id = link.absence_id
        JOIN students s ON s.student_id = a.student_id AND s.campus_id = n.campus_id
        JOIN parent_student_assoc p ON p.student_id = s.student_id
        WHERE {where} ORDER BY m.submitted_at DESC, n.note_id DESC, a.absence_date
    """, values)
    notes = {}
    for row in rows:
        record = dict(row)
        day = record.pop("absence_date")
        note = notes.setdefault(record["note_id"], {**record, "absence_dates": []})
        note["absence_dates"].append(day)
    return list(notes.values())


def get_note(db, parent_id, note_id):
    # The document endpoint independently enforces ownership. Knowing a note ID
    # or guessing the download URL never grants access to another family's file.
    row = db.execute("""
        SELECT n.note_id, n.note, m.note_type, m.review_status, m.submitted_at,
               m.filename, m.mime_type, s.student_id, s.student_fname, s.student_lname
        FROM notes n
        JOIN note_metadata m ON m.note_id = n.note_id
        JOIN absence_note_assoc link ON link.note_id = n.note_id
        JOIN absences a ON a.absence_id = link.absence_id
        JOIN students s ON s.student_id = a.student_id AND s.campus_id = n.campus_id
        JOIN parent_student_assoc p ON p.student_id = s.student_id
        WHERE n.note_id = ? AND p.parent_user_id = ? LIMIT 1
    """, (note_id, parent_id)).fetchone()
    if row is None:
        raise APIError(404, "Note not found.")
    result = dict(row)
    result["absence_dates"] = [r[0] for r in db.execute("""
        SELECT a.absence_date FROM absence_note_assoc link
        JOIN absences a ON a.absence_id = link.absence_id
        WHERE link.note_id = ? AND a.student_id = ? ORDER BY a.absence_date
    """, (note_id, result["student_id"]))]
    return result


def template_note(payload, note_type, student, parent, dates, submitted_at, edited_on=None):
    """Generate the note text on the server so its layout cannot be altered."""
    reason = text_field(payload, "reason", "the reason", 1000)
    signer = single_line_field(payload, "signer", "the signer's name", 100)
    lines = [
        "SCHOOLNOTE ABSENCE NOTE",
        "Classroom demo. Use fictional information only.",
        "",
        f"Student: {student['student_fname']} {student['student_lname']}",
        f"Grade: {student['grade']}",
        f"Absence date(s): {', '.join(dates)}",
        f"Category: {note_type.title()} note",
        "",
        "Reason:",
        reason,
        "",
    ]
    if note_type == "doctor":
        clinic = single_line_field(payload, "clinic", "the clinic name", 100)
        lines += [f"Provider: {signer}", f"Clinic: {clinic}",
                  "Provider identity has not been verified by SchoolNote."]
    else:
        lines.append(f"Signed by parent or guardian: {signer}")
    lines += [f"Submitted by: {parent['user_fname']} {parent['user_lname']}",
              f"Submitted on: {submitted_at}"]
    if edited_on:
        lines.append(f"Edited on: {edited_on}")
    lines.append("")
    return "\n".join(lines).encode("utf-8"), f"{note_type}_note_{dates[0]}.txt", "text/plain"


def create_note(db, parent_id, payload):
    """Save one note, its claimed dates, and its links to school absence records."""
    student_id = payload.get("student_id")
    if type(student_id) is not int:
        raise APIError(400, "Choose a child.")
    student = db.execute("""SELECT s.student_id, s.campus_id, s.student_fname,
        s.student_lname, s.grade FROM students s
        JOIN parent_student_assoc p ON p.student_id = s.student_id
        WHERE s.student_id = ? AND p.parent_user_id = ?""", (student_id, parent_id)).fetchone()
    if student is None:
        raise APIError(404, "Student not found.")
    note_type = payload.get("note_type")
    if note_type not in ("parent", "doctor"):
        raise APIError(400, "Choose a parent or doctor note.")
    dates = submission_dates(payload)
    # submitted_at stays a plain date: the frontend displays it as YYYY-MM-DD.
    submitted_at = date.today().isoformat()
    method = payload.get("method")
    if method == "template":
        parent = db.execute("SELECT user_fname, user_lname FROM users WHERE user_id = ?",
                            (parent_id,)).fetchone()
        content, filename, mime_type = template_note(
            payload, note_type, student, parent, dates, submitted_at)
    elif method == "scan":
        content, filename, mime_type = uploaded_note(payload)
    else:
        raise APIError(400, "Choose a template or an uploaded scan.")

    db.execute("BEGIN IMMEDIATE")
    return insert_note(db, parent_id, student, note_type, dates, submitted_at,
                       (content, filename, mime_type))


def staff_campuses(db, staff_id):
    campuses = [row[0] for row in db.execute("""SELECT campus_id
        FROM campus_user_assoc WHERE user_id = ? AND role = 'attendance_staff'
        ORDER BY campus_id""", (staff_id,))]
    if not campuses:
        raise APIError(403, "This account is not assigned to a school.")
    return campuses


def get_staff_overview(db, staff_id, query):
    campuses = staff_campuses(db, staff_id)
    marks = ",".join("?" for _ in campuses)
    values = list(campuses)
    where = [f"s.campus_id IN ({marks})"]
    search = query.get("q", [""])[0].strip()
    if len(search) > 100:
        raise APIError(400, "Student search must be 100 characters or fewer.")
    if search:
        where.append("instr(lower(s.student_fname || ' ' || s.student_lname), lower(?)) > 0")
        values.append(search)
    dates = {}
    for key, op in (("start_date", ">="), ("end_date", "<=")):
        value = query.get(key, [""])[0]
        if value:
            try:
                parsed = date.fromisoformat(value)
                if parsed.isoformat() != value:
                    raise ValueError
            except ValueError:
                raise APIError(400, "Use a valid date in YYYY-MM-DD format.") from None
            dates[key] = value
            where.append(f"a.absence_date {op} ?")
            values.append(value)
    if dates.get("start_date", "") > dates.get("end_date", "9999-12-31"):
        raise APIError(400, "The start date must be on or before the end date.")
    attendance_status = query.get("attendance_status", [""])[0]
    if attendance_status:
        if attendance_status not in STATUSES:
            raise APIError(400, "Choose a valid attendance status.")
        where.append("a.status = ?")
        values.append(attendance_status)
    review_status = query.get("review_status", [""])[0]
    review_statuses = {"pending", "approved", "rejected", "needs_correction", "accepted", "withdrawn"}
    if review_status:
        if review_status not in review_statuses:
            raise APIError(400, "Choose a valid note review status.")
        status_values = ["approved", "accepted"] if review_status == "approved" else [review_status]
        review_marks = ",".join("?" for _ in status_values)
        where.append("EXISTS (SELECT 1 FROM absence_note_assoc l JOIN note_metadata m "
                     "ON m.note_id = l.note_id WHERE l.absence_id = a.absence_id "
                     f"AND m.review_status IN ({review_marks}))")
        values.extend(status_values)
    students = [dict(row) for row in db.execute(f"""SELECT s.student_id,
        s.student_fname, s.student_lname, s.grade, c.campus_name
        FROM students s JOIN campus c ON c.campus_id = s.campus_id
        WHERE s.campus_id IN ({marks}) AND (? = '' OR instr(lower(
          s.student_fname || ' ' || s.student_lname), lower(?)) > 0)
        ORDER BY s.student_lname, s.student_fname""", [*campuses, search, search])]
    absences = [dict(row) for row in db.execute(f"""SELECT a.absence_id,
        a.absence_date, a.status, s.student_id, s.student_fname, s.student_lname,
        s.grade, c.campus_name FROM absences a
        JOIN students s ON s.student_id = a.student_id
        JOIN campus c ON c.campus_id = s.campus_id
        WHERE {' AND '.join(where)} ORDER BY a.absence_date DESC, a.absence_id DESC""", values)]
    for record in absences:
        record["notes"] = [dict(row) for row in db.execute("""SELECT n.note_id,
            m.note_type, m.review_status, m.submitted_at
            FROM absence_note_assoc link JOIN notes n ON n.note_id = link.note_id
            JOIN note_metadata m ON m.note_id = n.note_id
            WHERE link.absence_id = ? ORDER BY n.note_id DESC""", (record["absence_id"],))]
        if review_status:
            matched_statuses = {"approved", "accepted"} if review_status == "approved" else {review_status}
            record["notes"] = [note for note in record["notes"]
                               if note["review_status"] in matched_statuses]
    review_counts = {}
    for record in absences:
        for note in record["notes"]:
            review_counts[note["review_status"]] = review_counts.get(note["review_status"], 0) + 1
    campus_names = [row[0] for row in db.execute(
        f"SELECT campus_name FROM campus WHERE campus_id IN ({marks}) ORDER BY campus_name", campuses)]
    return {"campus_names": campus_names, "students": students, "absences": absences,
            "summary": {"student_count": len(students), "absence_count": len(absences),
                        "review_counts": review_counts}}


def get_staff_note(db, staff_id, note_id, include_blob=False):
    campuses = staff_campuses(db, staff_id)
    marks = ",".join("?" for _ in campuses)
    blob = ", n.note" if include_blob else ""
    row = db.execute(f"""SELECT n.note_id, n.campus_id, m.note_type,
        m.review_status, m.submitted_at, m.filename, m.mime_type{blob},
        s.student_id, s.student_fname, s.student_lname, s.grade
        FROM notes n JOIN note_metadata m ON m.note_id = n.note_id
        JOIN absence_note_assoc link ON link.note_id = n.note_id
        JOIN absences a ON a.absence_id = link.absence_id
        JOIN students s ON s.student_id = a.student_id AND s.campus_id = n.campus_id
        WHERE n.note_id = ? AND n.campus_id IN ({marks}) LIMIT 1""",
        [note_id, *campuses]).fetchone()
    if row is None:
        raise APIError(404, "Note not found.")
    result = dict(row)
    result["absence_records"] = [dict(record) for record in db.execute("""SELECT
        a.absence_id, a.absence_date, a.status FROM absence_note_assoc link
        JOIN absences a ON a.absence_id = link.absence_id
        WHERE link.note_id = ? AND a.student_id = ? ORDER BY a.absence_date""",
        (note_id, result["student_id"]))]
    result["claimed_dates"] = [record[0] for record in db.execute("""SELECT claimed_date
        FROM note_claimed_dates WHERE note_id = ? ORDER BY claimed_date""", (note_id,))]
    result["review_history"] = [dict(record) for record in db.execute("""SELECT
        h.review_status, h.comment, h.reviewed_at,
        u.user_fname AS reviewer_fname, u.user_lname AS reviewer_lname
        FROM note_review_history h JOIN users u ON u.user_id = h.reviewer_user_id
        WHERE h.note_id = ? ORDER BY h.review_id DESC""", (note_id,))]
    result["provider"] = doctor.provider_for_note(db, note_id)
    result["versions"] = note_changes.note_versions(db, note_id)
    result["revision"] = result["versions"][0]["version_number"] if result["versions"] else 0
    return result


class PortalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, db_path, demo_inbox=True):
        self.db_path = Path(db_path)
        self.demo_inbox = demo_inbox
        super().__init__(address, PortalHandler)


STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/absence-policy": ("absence-policy.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/admin.js": ("admin.js", "text/javascript; charset=utf-8"),
    "/doctor.js": ("doctor.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class PortalHandler(BaseHTTPRequestHandler):
    server_version = "SchoolNoteDemo"
    # Drop clients that stall mid-request instead of holding a thread forever.
    timeout = 30

    @property
    def portal_server(self) -> PortalServer:
        return cast(PortalServer, self.server)

    def respond(self, code, data, content_type="application/json; charset=utf-8", extra=None):
        if isinstance(data, (dict, list)):
            data = json.dumps(data).encode("utf-8")
        elif isinstance(data, str):
            data = data.encode("utf-8")
        try:
            self.send_reply(code, data, content_type, extra)
        except ConnectionError:
            # The browser cancels outdated searches; there is nobody left to answer.
            self.close_connection = True

    def send_reply(self, code, data, content_type, extra):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self'; frame-src 'self'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'self'; form-action 'self'")
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def send_document(self, content, filename, mime_type, query):
        safe_name = re.sub(r"[^a-zA-Z0-9_.-]", "_", filename)[-100:]
        disposition = "inline" if query.get("view", [""])[0] == "1" else "attachment"
        self.respond(200, bytes(content), mime_type, {
            "Content-Disposition": f'{disposition}; filename="{safe_name or "note"}"'})

    def validate_local_request(self, mutation=False):
        port = self.portal_server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in allowed:
            raise APIError(403, "Use the local address printed in Terminal.")
        origin = self.headers.get("Origin")
        if mutation and origin and origin not in {"http://" + host for host in allowed}:
            raise APIError(403, "This request must come from the local demo.")
        if mutation and self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise APIError(403, "This request must come from the local demo.")

    def session_cookie(self):
        try:
            jar = SimpleCookie()
            jar.load(self.headers.get("Cookie") or "")
            return jar[auth.COOKIE].value
        except (KeyError, CookieError):
            return ""

    def cookie_header(self, token):
        age = auth.SESSION_SECONDS if token else 0
        return {"Set-Cookie":
                f"{auth.COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}"}

    def require(self, db, role=None):
        """Return the signed-in account, enforcing role and any pending password change."""
        session = auth.load_session(db, self.session_cookie())
        if session is None:
            raise APIError(401, "Sign in to continue.")
        if session["must_change_password"]:
            raise APIError(403, "Change your temporary password to continue.")
        if role and session["role"] != role:
            raise APIError(403, "Your account does not have access to this page.")
        return session

    def do_GET(self):
        try:
            self.validate_local_request()
            url = urlsplit(self.path)
            path, query = url.path, parse_qs(url.query, keep_blank_values=True)
            if path in STATIC:
                filename, mime = STATIC[path]
                return self.respond(200, (ROOT / "web" / filename).read_bytes(), mime)
            if path == "/demo-inbox":
                return self.show_demo_inbox()
            if not path.startswith("/api/"):
                raise APIError(404, "Page not found.")
            with connect(self.portal_server.db_path) as db:
                if path == "/api/session":
                    session = auth.load_session(db, self.session_cookie())
                    user = None
                    if session is not None:
                        user = {key: session[key] for key in
                                ("user_id", "user_fname", "user_lname", "email", "role")}
                        user["must_change_password"] = bool(session["must_change_password"])
                        user["demo_inbox"] = (self.portal_server.demo_inbox
                                              and user["role"] in {"parent", "doctor"})
                    return self.respond(200, {"user": user,
                                              "csrf_token": session["csrf_token"] if session else None})
                if path.startswith("/api/admin/"):
                    return self.get_admin(db, path)
                if path.startswith("/api/doctor/"):
                    return self.get_doctor(db, path, query)
                if path.startswith("/api/staff/"):
                    return self.get_staff(db, path, query)
                return self.get_parent(db, path, query)
        except APIError as exc:
            self.respond(exc.status, {"error": exc.message})
        except (OSError, sqlite3.Error):
            self.respond(500, {"error": "Could not read the records. Check the Terminal and try again."})

    def show_demo_inbox(self):
        if not self.portal_server.demo_inbox:
            raise APIError(404, "The demo inbox is available in capture mode.")
        with connect(self.portal_server.db_path) as db:
            session = self.require(db)
            if session["role"] not in {"parent", "doctor"}:
                raise APIError(403, "The demo inbox belongs to the account that sent the note.")
            messages = notifications.captured_messages(db, session["user_id"])
        cards = []
        for message in messages:
            cards.append(
                f'<article class="message"><h2>{escape(str(message["Subject"]))}</h2>'
                f'<p><strong>From</strong> {escape(str(message["From"]))}<br>'
                f'<strong>To</strong> {escape(str(message["To"]))}</p>'
                f'<pre>{escape(str(message.get_content()))}</pre></article>'
            )
        template = Template((ROOT / "web" / "demo-inbox.html").read_text(encoding="utf-8"))
        html = template.substitute(
            messages="\n".join(cards) or "<p>Your note updates will appear here after you submit a note.</p>",
        )
        self.respond(200, html, "text/html; charset=utf-8")

    def get_admin(self, db, path):
        self.require(db, "admin")
        if path == "/api/admin/users":
            return self.respond(200, {"users": admin.list_accounts(db)})
        if path == "/api/admin/directory":
            return self.respond(200, admin.directory(db))
        if path == "/api/admin/audit":
            return self.respond(200, {"entries": admin.audit_entries(db)})
        raise APIError(404, "Page not found.")

    def get_doctor(self, db, path, query):
        user_id = self.require(db, "doctor")["user_id"]
        if path == "/api/doctor/notes":
            profile = dict(doctor.doctor_profile(db, user_id))
            return self.respond(200, {"profile": profile, "notes": doctor.list_notes(db, user_id)})
        match = re.fullmatch(r"/api/doctor/notes/([0-9]{1,18})/correction", path)
        if match:
            db.execute("BEGIN")
            return self.respond(200, {"note": doctor.correction_details(db, user_id, int(match[1]))})
        match = re.fullmatch(r"/api/doctor/notes/([0-9]{1,18})/file", path)
        if match:
            row = doctor.get_file(db, user_id, int(match[1]))
            return self.send_document(row["note"], row["filename"], row["mime_type"], query)
        raise APIError(404, "Page not found.")

    def get_staff(self, db, path, query):
        staff_id = self.require(db, "attendance_staff")["user_id"]
        if path == "/api/staff/overview":
            return self.respond(200, get_staff_overview(db, staff_id, query))
        if path == "/api/staff/support":
            return self.respond(200, help_requests.list_for_staff(
                db, staff_campuses(db, staff_id), query))
        match = re.fullmatch(r"/api/staff/support/([0-9]{1,18})", path)
        if match:
            return self.respond(200, {"request": help_requests.get_request(
                db, int(match[1]), campuses=staff_campuses(db, staff_id))})
        match = re.fullmatch(r"/api/staff/notes/([0-9]{1,18})/versions/([0-9]{1,9})/file", path)
        if match:
            get_staff_note(db, staff_id, int(match[1]))  # school check
            row = note_changes.version_file(db, int(match[1]), int(match[2]))
            return self.send_document(row["note"], row["filename"], row["mime_type"], query)
        match = re.fullmatch(r"/api/staff/notes/([0-9]{1,18})(/file)?", path)
        if not match:
            raise APIError(404, "Page not found.")
        db.execute("BEGIN")
        note = get_staff_note(db, staff_id, int(match[1]), include_blob=True)
        content = bytes(note.pop("note"))
        if match[2]:
            return self.send_document(content, note["filename"], note["mime_type"], query)
        note["preview_text"] = content.decode("utf-8", errors="replace") \
            if note["mime_type"] == "text/plain" else None
        note.pop("campus_id", None)
        return self.respond(200, {"note": note})

    def get_parent(self, db, path, query):
        parent = self.require(db, "parent")["user_id"]
        if path == "/api/children":
            return self.respond(200, {"children": get_children(db, parent)})
        if path == "/api/absences":
            return self.respond(200, {"absences": get_absences(db, parent, query)})
        if path == "/api/notes":
            return self.respond(200, {"notes": get_notes(db, parent, query)})
        if path == "/api/provider-codes":
            return self.respond(200, {"codes": doctor.list_codes(db, parent)})
        if path == "/api/support":
            return self.respond(200, {"requests": help_requests.list_for_parent(db, parent)})
        match = re.fullmatch(r"/api/support/([0-9]{1,18})", path)
        if match:
            return self.respond(200, {"request": help_requests.get_request(
                db, int(match[1]), parent_id=parent)})
        match = re.fullmatch(r"/api/notes/([0-9]{1,18})/versions/([0-9]{1,9})/file", path)
        if match:
            get_note(db, parent, int(match[1]))  # family check
            row = note_changes.version_file(db, int(match[1]), int(match[2]))
            return self.send_document(row["note"], row["filename"], row["mime_type"], query)
        match = re.fullmatch(r"/api/notes/([0-9]{1,18})(/file)?", path)
        if not match:
            raise APIError(404, "Page not found.")
        db.execute("BEGIN")
        note = get_note(db, parent, int(match[1]))
        if not match[2]:
            note_changes.add_change_details(db, parent, note)
        content = bytes(note.pop("note"))
        if match[2]:
            return self.send_document(content, note["filename"], note["mime_type"], query)
        note["preview_text"] = content.decode("utf-8", errors="replace") \
            if note["mime_type"] == "text/plain" else None
        note["provider"] = doctor.provider_for_note(db, note["note_id"])
        return self.respond(200, {"note": note})

    def read_json(self, length):
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, RecursionError):
            raise APIError(400, "Send a valid request.") from None
        if not isinstance(payload, dict):
            raise APIError(400, "Send a valid request.")
        return payload

    def do_POST(self):
        try:
            self.validate_local_request(mutation=True)
            self.route_post(self.path)
        except APIError as exc:
            self.respond(exc.status, {"error": exc.message})
        except sqlite3.Error:
            self.respond(500, {"error": "Could not save the change. Please try again."})

    def route_post(self, path):
        # (pattern, required role, handler). A None role means any signed-in account.
        routes = (
            (r"/api/auth/login", None, self.post_login),
            (r"/api/logout", None, self.post_logout),
            (r"/api/auth/password", None, self.post_password),
            (r"/api/notes", "parent", self.post_note),
            (r"/api/notes/([0-9]{1,18})/edit", "parent", self.post_note_edit),
            (r"/api/notes/([0-9]{1,18})/resubmit", "parent", self.post_note_resubmit),
            (r"/api/notes/([0-9]{1,18})/withdraw", "parent", self.post_note_withdraw),
            (r"/api/support", "parent", self.post_support),
            (r"/api/support/([0-9]{1,18})/messages", "parent", self.post_support_message),
            (r"/api/staff/support/([0-9]{1,18})/messages", "attendance_staff",
             self.post_staff_support_message),
            (r"/api/provider-codes", "parent", self.post_code),
            (r"/api/provider-codes/([0-9]{1,18})/revoke", "parent", self.post_code_revoke),
            (r"/api/doctor/lookup", "doctor", self.post_lookup),
            (r"/api/doctor/notes", "doctor", self.post_doctor_note),
            (r"/api/doctor/notes/([0-9]{1,18})/resubmit", "doctor", self.post_doctor_resubmit),
            (r"/api/staff/notes/([0-9]{1,18})/review", "attendance_staff", self.post_review),
            (r"/api/admin/users", "admin", self.post_user),
            (r"/api/admin/users/([0-9]{1,18})", "admin", self.post_user_update),
            (r"/api/admin/users/([0-9]{1,18})/reset-password", "admin", self.post_user_reset),
        )
        for pattern, role, handler in routes:
            match = re.fullmatch(pattern, path)
            if match:
                break
        else:
            raise APIError(404, "Page not found.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise APIError(400, "Invalid request.") from None
        upload = path in ("/api/notes", "/api/doctor/notes") or path.endswith(("/edit", "/resubmit"))
        limit = MAX_SUBMISSION_BODY if upload else MAX_SUPPORT_BODY if "/support" in path else MAX_BODY
        if length < 0 or length > limit:
            raise APIError(413, "Request is too large.")
        if path == "/api/logout":
            return handler(length)
        if self.headers.get_content_type() != "application/json":
            raise APIError(415, "Send a JSON request.")
        if path == "/api/auth/login":
            return handler(length)
        def authorize():
            with connect(self.portal_server.db_path) as db:
                if path != "/api/auth/password":
                    return self.require(db, role)
                session = auth.load_session(db, self.session_cookie())
                if session is None:
                    raise APIError(401, "Sign in to continue.")
                return session

        # Check the session before reading a body of up to several MB.
        session = authorize()
        sent = self.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(sent.encode(), session["csrf_token"].encode()):
            raise APIError(403, "Your page is out of date. Reload it and try again.")
        payload = self.read_json(length)
        # Check again: a slow upload must not outlive a disabled or reset account.
        handler(authorize(), payload, *[int(v) for v in match.groups()])

    def post_login(self, length):
        payload = self.read_json(length)
        token = auth.login(self.portal_server.db_path, payload.get("email"), payload.get("password"))
        self.respond(200, {"ok": True}, extra=self.cookie_header(token))

    def post_logout(self, length):
        self.rfile.read(length)
        with connect(self.portal_server.db_path) as db:
            session = auth.load_session(db, self.session_cookie())
            if session:
                auth.end_session(db, self.session_cookie())
                auth.audit(db, "logout", session["user_id"])
        self.respond(200, {"ok": True}, extra=self.cookie_header(""))

    def post_password(self, session, payload):
        # Wrong current passwords count toward ending the session, so an
        # unattended browser cannot be used to guess it indefinitely.
        try:
            with connect(self.portal_server.db_path) as db:
                token = auth.change_password(db, session, payload)
        except APIError as exc:
            if exc.message == "The current password is incorrect.":
                with connect(self.portal_server.db_path) as db:
                    auth.audit(db, "password_change_failed", session["user_id"])
                    failures = db.execute("""SELECT count(*) FROM audit_log WHERE actor_user_id = ?
                        AND action = 'password_change_failed' AND happened_at >= ?""",
                        (session["user_id"], int(datetime.now().timestamp()) - auth.LOCK_SECONDS)
                        ).fetchone()[0]
                    if failures >= auth.MAX_FAILED_ATTEMPTS:
                        auth.revoke_sessions(db, session["user_id"])
            raise
        self.respond(200, {"ok": True}, extra=self.cookie_header(token))

    def write(self, action, status=200):
        """Run one change in a transaction and answer only after it has committed."""
        with connect(self.portal_server.db_path) as db:
            result = action(db)
        self.respond(status, result)

    def post_note(self, session, payload):
        self.write(lambda db: {"note": create_note(db, session["user_id"], payload)}, 201)

    def write_checked(self, action, status=200):
        """Like write(), but a database trigger refusing the change answers 409."""
        try:
            self.write(action, status)
        except sqlite3.IntegrityError:
            raise APIError(409, "This record changed and can no longer be updated. "
                                "Reload the page and try again.") from None

    def post_note_edit(self, session, payload, note_id):
        parent = session["user_id"]
        self.write_checked(lambda db: {"note": note_changes.edit_note(
            db, parent, get_note(db, parent, note_id), payload, template_note)})

    def post_note_resubmit(self, session, payload, note_id):
        parent_id = session["user_id"]

        def action(db):
            db.execute("BEGIN IMMEDIATE")
            current = get_note(db, parent_id, note_id)
            student = db.execute("""SELECT student_id, student_fname, student_lname, grade
                FROM students WHERE student_id = ?""", (current["student_id"],)).fetchone()
            parent = db.execute("SELECT user_fname, user_lname FROM users WHERE user_id = ?",
                                (parent_id,)).fetchone()
            note = note_changes.resubmit_note(
                db, parent_id, current, payload,
                lambda dates: template_note(payload, current["note_type"], student, parent,
                                            dates, current["submitted_at"], edited_on=date.today().isoformat()),
            )
            return {"note": note}

        self.write_checked(action)

    def post_note_withdraw(self, session, _payload, note_id):
        def action(db):
            get_note(db, session["user_id"], note_id)  # family check
            return {"note": note_changes.withdraw_note(db, session["user_id"], note_id)}
        self.write_checked(action)

    def post_support(self, session, payload):
        self.write(lambda db: {"request": help_requests.create_request(
            db, session["user_id"], payload)}, 201)

    def post_support_message(self, session, payload, request_id):
        self.write(lambda db: {"request": help_requests.add_message(
            db, request_id, session["user_id"], "parent", payload)}, 201)

    def post_staff_support_message(self, session, payload, request_id):
        staff_id = session["user_id"]
        self.write(lambda db: {"request": help_requests.add_message(
            db, request_id, staff_id, "attendance_staff", payload,
            campuses=staff_campuses(db, staff_id))}, 201)

    def post_code(self, session, payload):
        student_id = payload.get("student_id")
        if type(student_id) is not int or not 0 < student_id < 2 ** 62:
            raise APIError(400, "Choose a child.")
        self.write(lambda db: doctor.create_code(db, session["user_id"], student_id), 201)

    def post_code_revoke(self, session, _payload, code_id):
        self.write(lambda db: doctor.revoke_code(db, session["user_id"], code_id) or {"ok": True})

    def post_lookup(self, session, payload):
        self.respond(200, {"student": doctor.lookup(self.portal_server.db_path, session["user_id"], payload)})

    def post_doctor_note(self, session, payload):
        self.respond(201, {"note": doctor.submit(self.portal_server.db_path, session["user_id"], payload)})

    def post_doctor_resubmit(self, session, payload, note_id):
        self.respond(200, {"note": doctor.resubmit(
            self.portal_server.db_path, session["user_id"], note_id, payload)})

    def post_user(self, session, payload):
        def action(db):
            db.execute("BEGIN IMMEDIATE")
            return admin.create_account(db, session["user_id"], payload)
        self.write(action, 201)

    def post_user_update(self, session, payload, user_id):
        def action(db):
            db.execute("BEGIN IMMEDIATE")
            return admin.update_account(db, session["user_id"], user_id, payload)
        self.write(action)

    def post_user_reset(self, session, _payload, user_id):
        def action(db):
            db.execute("BEGIN IMMEDIATE")
            return admin.reset_password(db, session["user_id"], user_id)
        self.write(action)

    def post_review(self, session, payload, note_id):
        review_status, comment = payload.get("review_status"), payload.get("comment")
        revision = payload.get("revision")
        if revision is not None and (type(revision) is not int or revision < 0):
            raise APIError(400, "Choose a valid note revision.")
        if not isinstance(review_status, str) or not isinstance(comment, str):
            raise APIError(400, "Choose a review decision and enter a comment.")
        comment = comment.strip()
        if review_status not in {"approved", "rejected", "needs_correction"}:
            raise APIError(400, "Choose Approve, Reject, or Needs Correction.")
        if not comment or len(comment) > 1000:
            raise APIError(400, "A comment of 1–1000 characters is required.")

        def action(db):
            db.execute("BEGIN IMMEDIATE")
            note = get_staff_note(db, session["user_id"], note_id)
            if note["review_status"] == "withdrawn":
                raise APIError(409, "The parent withdrew this note, so it can no longer be reviewed.")
            if note["review_status"] in {"approved", "accepted", "rejected"}:
                raise APIError(409, "Approved and Rejected notes are terminal.")
            if note["review_status"] == "needs_correction":
                raise APIError(409, "Wait for the sender to resubmit this note before reviewing it again.")
            resubmitted = note["versions"] and note["versions"][0]["change_type"] == "resubmitted"
            if (revision is not None or resubmitted) and revision != note["revision"]:
                raise APIError(409, "This note has changed. Reopen it to review the latest version.")
            reviewed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            db.execute("UPDATE note_metadata SET review_status = ? WHERE note_id = ?",
                       (review_status, note_id))
            review = db.execute("""INSERT INTO note_review_history
                (note_id, reviewer_user_id, review_status, comment, reviewed_at)
                VALUES (?, ?, ?, ?, ?)""",
                (note_id, session["user_id"], review_status, comment, reviewed_at))
            db.execute("INSERT INTO note_notifications (note_id, review_id) VALUES (?, ?)",
                       (note_id, review.lastrowid))
            return {"ok": True, "review_status": review_status, "comment": comment,
                    "reviewed_at": reviewed_at}
        self.write(action)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", help="SQLite database path (default: data/db.sqlite3). Accepts an existing database, empty scaffold, or new file.")
    parser.add_argument("--mail-mode", choices=("capture", "smtp"), default="capture",
                        help="Use the local demo inbox (default) or send mail by STARTTLS SMTP.")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")
    try:
        smtp = notifications.SmtpSettings.from_environment() if args.mail_mode == "smtp" else None
    except ValueError as exc:
        parser.error(str(exc))
    db_path = Path(args.db) if args.db else ROOT / "data" / DEMO_FILENAME
    initialize_demo(db_path)
    manage.create_demo_accounts(db_path)
    try:
        server = PortalServer(("127.0.0.1", args.port), db_path, demo_inbox=smtp is None)
    except OSError as exc:
        parser.exit(1, f"Cannot start the demo: {exc}\nTry: python3 server.py --port 8001\n")
    print(f"\nSchoolNote • local classroom prototype\nOpen http://127.0.0.1:{args.port}\n"
          f"Demo database: {db_path}\n"
          f"Mail: {'demo inbox in the parent and doctor portals' if smtp is None else 'STARTTLS SMTP'}\n"
          "Demo logins are listed in README.md.\n"
          "Fictional classroom demo only. Press Ctrl+C to stop.\n", flush=True)
    try:
        with notifications.delivery_worker(db_path, smtp):
            server.serve_forever()
    except KeyboardInterrupt:
        print("\nDemo stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
