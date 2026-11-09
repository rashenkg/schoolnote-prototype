#!/usr/bin/env python3
"""SchoolNote Tasks 2, 4 and 5: local classroom demo, Python standard library only.

Run: python3 server.py
This server deliberately binds ONLY to 127.0.0.1. Demo account selection is
not real authentication. Do not deploy it or use it with real student data.
"""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from seed_demo import ROOT, DEMO_FILENAME, initialize_demo

COOKIE = "schoolnote_demo_session"
STATUSES = {"excused", "pending", "unexcused"}
SESSION_SECONDS = 8 * 60 * 60
MAX_BODY = 2048
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
# Base64 grows a file by a third; the rest leaves room for the other JSON fields.
MAX_SUBMISSION_BODY = MAX_UPLOAD_BYTES * 4 // 3 + 8192
MAX_NOTE_RANGE_DAYS = 31
# The type comes from the file's first bytes, never its name or the browser.
UPLOAD_TYPES = (
    (b"%PDF-", "application/pdf", ".pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
)


class APIError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


@contextmanager
def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def session_token(user_id, secret, role="parent"):
    payload = f"{role}:{user_id}:{int(time.time()) + SESSION_SECONDS}".encode()
    encoded = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    signature = hmac.new(secret, encoded.encode(), hashlib.sha256).hexdigest()
    return encoded + "." + signature


def session_identity(cookie_header, secret):
    try:
        jar = SimpleCookie()
        jar.load(cookie_header or "")
        token = jar[COOKIE].value
        encoded, signature = token.split(".", 1)
        expected = hmac.new(secret, encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        role, user_id, expires = base64.urlsafe_b64decode(
            encoded + "=" * (-len(encoded) % 4)).decode().split(":")
        return (int(user_id), role) if int(expires) > time.time() else None
    except (KeyError, ValueError, UnicodeError):
        return None


def session_parent(cookie_header, secret):
    identity = session_identity(cookie_header, secret)
    return identity[0] if identity and identity[1] == "parent" else None


def session_staff(cookie_header, secret):
    identity = session_identity(cookie_header, secret)
    return identity[0] if identity and identity[1] == "attendance_staff" else None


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


def text_field(payload, key, label, limit):
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise APIError(400, f"Enter {label}.")
    value = value.strip()
    if len(value) > limit:
        raise APIError(400, f"{label.capitalize()} must be {limit} characters or fewer.")
    return value


def single_line_field(payload, key, label, limit):
    # Collapsing line breaks stops a name from faking extra lines in the note.
    return " ".join(text_field(payload, key, label, limit).split())


def submission_dates(payload):
    """Return each school weekday from start_date to end_date, inclusive."""
    try:
        start, end = date.fromisoformat(payload["start_date"]), date.fromisoformat(payload["end_date"])
        if start.isoformat() != payload["start_date"] or end.isoformat() != payload["end_date"]:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise APIError(400, "Use valid start and end dates in YYYY-MM-DD format.") from None
    if start > end:
        raise APIError(400, "The start date must be on or before the end date.")
    span = (end - start).days + 1
    if span > MAX_NOTE_RANGE_DAYS:
        raise APIError(400, f"A note can cover at most {MAX_NOTE_RANGE_DAYS} days.")
    days = [start + timedelta(days=offset) for offset in range(span)]
    weekdays = [day.isoformat() for day in days if day.weekday() < 5]
    if not weekdays:
        raise APIError(400, "Choose at least one school weekday.")
    return weekdays


def template_note(payload, note_type, student, parent, dates, submitted_at):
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
              f"Submitted on: {submitted_at}", ""]
    return "\n".join(lines).encode("utf-8"), f"{note_type}_note_{dates[0]}.txt", "text/plain"


def uploaded_note(payload):
    file_data, filename = payload.get("file_data"), payload.get("filename")
    if not isinstance(file_data, str) or not isinstance(filename, str):
        raise APIError(400, "Choose a PDF, PNG, or JPEG file.")
    try:
        content = base64.b64decode(file_data, validate=True)
    except ValueError:
        raise APIError(400, "The file could not be read. Choose it again.") from None
    if len(content) > MAX_UPLOAD_BYTES:
        raise APIError(413, "The file must be 5 MB or smaller.")
    for signature, mime_type, extension in UPLOAD_TYPES:
        if content.startswith(signature):
            stem = Path(filename.replace("\\", "/")).stem
            safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", stem).strip("_")[:80]
            return content, (safe_stem or "scanned_note") + extension, mime_type
    raise APIError(400, "Choose a PDF, PNG, or JPEG file.")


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
    marks = ",".join("?" for _ in dates)
    absences = db.execute(f"""SELECT absence_id, absence_date FROM absences
        WHERE student_id = ? AND absence_date IN ({marks}) ORDER BY absence_date""",
        [student_id, *dates]).fetchall()
    # Every note view reaches notes through a linked absence, so a note with no
    # link would be invisible. Attendance records belong to the school, so this
    # route refuses the note instead of creating absences.
    if not absences:
        raise APIError(409, "The school has no absence on record for this child on those dates. "
                            "Check the dates or contact the attendance office.")
    note_id = db.execute("INSERT INTO notes (user_id, campus_id, note) VALUES (?, ?, ?)",
                         (parent_id, student["campus_id"], content)).lastrowid
    db.execute("""INSERT INTO note_metadata
        (note_id, note_type, review_status, submitted_at, filename, mime_type)
        VALUES (?, ?, 'pending', ?, ?, ?)""", (note_id, note_type, submitted_at, filename, mime_type))
    db.executemany("INSERT INTO note_claimed_dates (note_id, claimed_date) VALUES (?, ?)",
                   [(note_id, day) for day in dates])
    db.executemany("INSERT INTO absence_note_assoc (absence_id, note_id) VALUES (?, ?)",
                   [(absence["absence_id"], note_id) for absence in absences])
    linked = [absence["absence_date"] for absence in absences]
    return {"note_id": note_id, "note_type": note_type, "review_status": "pending",
            "submitted_at": submitted_at, "filename": filename, "mime_type": mime_type,
            "claimed_dates": dates, "linked_dates": linked,
            "unmatched_dates": [day for day in dates if day not in linked]}


def staff_campuses(db, staff_id):
    campuses = [row[0] for row in db.execute("""SELECT campus_id
        FROM campus_user_assoc WHERE user_id = ? AND role = 'attendance_staff'
        ORDER BY campus_id""", (staff_id,))]
    if not campuses:
        raise APIError(403, "This demo account is not assigned to a school.")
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
    review_statuses = {"pending", "approved", "rejected", "needs_correction", "accepted"}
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
    return result


class PortalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, db_path):
        self.db_path = Path(db_path)
        self.secret = secrets.token_bytes(32)
        super().__init__(address, PortalHandler)


class PortalHandler(BaseHTTPRequestHandler):
    server_version = "SchoolNoteDemo"

    def respond(self, code, data, content_type="application/json; charset=utf-8", extra=None):
        if isinstance(data, (dict, list)):
            data = json.dumps(data).encode("utf-8")
        elif isinstance(data, str):
            data = data.encode("utf-8")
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

    def validate_local_request(self, mutation=False):
        port = self.server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in allowed:
            raise APIError(403, "Use the local address printed in Terminal.")
        origin = self.headers.get("Origin")
        if mutation and origin and origin not in {"http://" + host for host in allowed}:
            raise APIError(403, "This request must come from the local demo.")
        if mutation and self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise APIError(403, "This request must come from the local demo.")

    def require_parent(self, db):
        parent = session_parent(self.headers.get("Cookie"), self.server.secret)
        if parent is None or not db.execute("""SELECT 1 FROM campus_user_assoc
                WHERE user_id = ? AND role = 'parent'""", (parent,)).fetchone():
            raise APIError(401, "Choose a demo account to continue.")
        return parent

    def require_staff(self, db):
        staff = session_staff(self.headers.get("Cookie"), self.server.secret)
        if staff is None or not db.execute("""SELECT 1 FROM campus_user_assoc
                WHERE user_id = ? AND role = 'attendance_staff'""", (staff,)).fetchone():
            raise APIError(401, "Choose an attendance staff demo account to continue.")
        staff_campuses(db, staff)
        return staff

    def do_GET(self):
        try:
            self.validate_local_request()
            url = urlsplit(self.path)
            path, query = url.path, parse_qs(url.query, keep_blank_values=True)
            static = {
                "/": ("index.html", "text/html; charset=utf-8"),
                "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                "/style.css": ("style.css", "text/css; charset=utf-8"),
            }
            if path in static:
                filename, mime = static[path]
                return self.respond(200, (ROOT / "web" / filename).read_bytes(), mime)
            if not path.startswith("/api/"):
                raise APIError(404, "Page not found.")
            with connect(self.server.db_path) as db:
                if path == "/api/session":
                    identity = session_identity(self.headers.get("Cookie"), self.server.secret)
                    parent = staff = None
                    if identity and identity[1] == "parent" and db.execute(
                            "SELECT 1 FROM campus_user_assoc WHERE user_id = ? AND role = 'parent'",
                            (identity[0],)).fetchone():
                        parent = db.execute("""SELECT user_id, user_fname, user_lname
                            FROM users WHERE user_id = ?""", (identity[0],)).fetchone()
                    elif identity and identity[1] == "attendance_staff" and db.execute(
                            "SELECT 1 FROM campus_user_assoc WHERE user_id = ? AND role = 'attendance_staff'",
                            (identity[0],)).fetchone():
                        staff = db.execute("""SELECT user_id, user_fname, user_lname
                            FROM users WHERE user_id = ?""", (identity[0],)).fetchone()
                    accounts = [dict(r) for r in db.execute("""SELECT DISTINCT u.user_id,
                        u.user_fname, u.user_lname FROM users u JOIN campus_user_assoc a
                        ON a.user_id = u.user_id WHERE a.role = 'parent' ORDER BY u.user_id""")]
                    staff_accounts = [dict(r) for r in db.execute("""SELECT DISTINCT u.user_id,
                        u.user_fname, u.user_lname FROM users u JOIN campus_user_assoc a
                        ON a.user_id = u.user_id WHERE a.role = 'attendance_staff' ORDER BY u.user_id""")]
                    return self.respond(200, {"parent": dict(parent) if parent else None,
                        "staff": dict(staff) if staff else None, "role": identity[1] if identity else None,
                        "demo_accounts": accounts, "demo_staff_accounts": staff_accounts, "demo": True})
                if path.startswith("/api/staff/"):
                    staff_id = self.require_staff(db)
                    if path == "/api/staff/overview":
                        return self.respond(200, get_staff_overview(db, staff_id, query))
                    match = re.fullmatch(r"/api/staff/notes/([0-9]+)(/file)?", path)
                    if match:
                        note = get_staff_note(db, staff_id, int(match[1]), include_blob=True)
                        content = bytes(note.pop("note"))
                        if match[2]:
                            safe_name = re.sub(r"[^a-zA-Z0-9_.-]", "_", note["filename"])[-100:]
                            view = query.get("view", [""])[0] == "1"
                            disposition = "inline" if view else "attachment"
                            return self.respond(200, content, note["mime_type"], {
                                "Content-Disposition": f'{disposition}; filename="{safe_name or "note"}"'})
                        note["preview_text"] = content.decode("utf-8", errors="replace") \
                            if note["mime_type"] == "text/plain" else None
                        note.pop("campus_id", None)
                        return self.respond(200, {"note": note})
                    raise APIError(404, "Page not found.")
                parent = self.require_parent(db)
                if path == "/api/children":
                    return self.respond(200, {"children": get_children(db, parent)})
                if path == "/api/absences":
                    return self.respond(200, {"absences": get_absences(db, parent, query)})
                if path == "/api/notes":
                    return self.respond(200, {"notes": get_notes(db, parent, query)})
                match = re.fullmatch(r"/api/notes/([0-9]+)(/file)?", path)
                if match:
                    note = get_note(db, parent, int(match[1]))
                    content = bytes(note.pop("note"))
                    if match[2]:
                        safe_name = re.sub(r"[^a-zA-Z0-9_.-]", "_", note["filename"])[-100:]
                        view = query.get("view", [""])[0] == "1"
                        disposition = "inline" if view else "attachment"
                        return self.respond(200, content, note["mime_type"], {
                            "Content-Disposition": f'{disposition}; filename="{safe_name or "note"}"'})
                    note["preview_text"] = content.decode("utf-8", errors="replace") \
                        if note["mime_type"] == "text/plain" else None
                    return self.respond(200, {"note": note})
                raise APIError(404, "Page not found.")
        except APIError as exc:
            self.respond(exc.status, {"error": exc.message})
        except (OSError, sqlite3.Error):
            self.respond(500, {"error": "Could not read the demo. Check the Terminal and try again."})

    def submit_note(self, length):
        try:
            with connect(self.server.db_path) as db:
                # Check the session before reading a body of up to several MB.
                parent = self.require_parent(db)
                try:
                    payload = json.loads(self.rfile.read(length))
                except ValueError:
                    raise APIError(400, "Send a valid note submission.") from None
                if not isinstance(payload, dict):
                    raise APIError(400, "Send a valid note submission.")
                note = create_note(db, parent, payload)
        except sqlite3.Error:
            raise APIError(500, "Could not save the note. Please try again.") from None
        # Respond after the with block so success is only reported once committed.
        self.respond(201, {"note": note})

    def do_POST(self):
        try:
            self.validate_local_request(mutation=True)
            review_match = re.fullmatch(r"/api/staff/notes/([0-9]+)/review", self.path)
            if self.path not in ("/api/demo/login", "/api/logout", "/api/notes") and not review_match:
                raise APIError(404, "Page not found.")
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise APIError(400, "Invalid request.") from None
            limit = MAX_SUBMISSION_BODY if self.path == "/api/notes" else MAX_BODY
            if length < 0 or length > limit:
                raise APIError(413, "Request is too large.")
            if self.path == "/api/logout":
                self.rfile.read(length)
                return self.respond(200, {"ok": True}, extra={
                    "Set-Cookie": f"{COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"})
            if self.headers.get_content_type() != "application/json":
                raise APIError(415, "Send a JSON request.")
            if self.path == "/api/notes":
                return self.submit_note(length)
            if review_match:
                try:
                    payload = json.loads(self.rfile.read(length))
                    review_status = payload["review_status"]
                    comment = payload["comment"].strip()
                    note_id = int(review_match[1])
                    if not isinstance(review_status, str) or not isinstance(comment, str):
                        raise ValueError
                except (ValueError, KeyError, TypeError, AttributeError):
                    raise APIError(400, "Choose a review decision and enter a comment.") from None
                if review_status not in {"approved", "rejected", "needs_correction"}:
                    raise APIError(400, "Choose Approve, Reject, or Needs Correction.")
                if not comment or len(comment) > 1000:
                    raise APIError(400, "A comment of 1–1000 characters is required.")
                with connect(self.server.db_path) as db:
                    staff_id = self.require_staff(db)
                    db.execute("BEGIN IMMEDIATE")
                    note = get_staff_note(db, staff_id, note_id)
                    current = note["review_status"]
                    if current in {"approved", "accepted", "rejected"}:
                        raise APIError(409, "Approved and Rejected notes are terminal.")
                    reviewed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    db.execute("UPDATE note_metadata SET review_status = ? WHERE note_id = ?",
                               (review_status, note_id))
                    db.execute("""INSERT INTO note_review_history
                        (note_id, reviewer_user_id, review_status, comment, reviewed_at)
                        VALUES (?, ?, ?, ?, ?)""",
                        (note_id, staff_id, review_status, comment, reviewed_at))
                    return self.respond(200, {"ok": True, "review_status": review_status,
                        "comment": comment, "reviewed_at": reviewed_at})
            try:
                payload = json.loads(self.rfile.read(length))
                parent = payload["user_id"]
                role = payload.get("role", "parent")
                if type(parent) is not int:
                    raise ValueError
                if role not in {"parent", "attendance_staff"}:
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                raise APIError(400, "Choose a valid demo account.") from None
            with connect(self.server.db_path) as db:
                if not db.execute("""SELECT 1 FROM campus_user_assoc
                        WHERE user_id = ? AND role = ?""", (parent, role)).fetchone():
                    raise APIError(400, "Choose a valid demo account.")
            token = session_token(parent, self.server.secret, role)
            self.respond(200, {"ok": True}, extra={"Set-Cookie":
                f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_SECONDS}"})
        except APIError as exc:
            self.respond(exc.status, {"error": exc.message})
        except sqlite3.Error:
            self.respond(500, {"error": "Could not open the demo account."})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", help="SQLite database path (default: data/db.sqlite3). Accepts an existing database, empty scaffold, or new file.")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")
    db_path = Path(args.db) if args.db else ROOT / "data" / DEMO_FILENAME
    initialize_demo(db_path)
    try:
        server = PortalServer(("127.0.0.1", args.port), db_path)
    except OSError as exc:
        parser.exit(1, f"Cannot start the demo: {exc}\nTry: python3 server.py --port 8001\n")
    print(f"\nSchoolNote • Parent and attendance staff demo\nOpen http://127.0.0.1:{args.port}\n"
          f"Demo database: {db_path}\nFictional classroom demo only. Press Ctrl+C to stop.\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDemo stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
