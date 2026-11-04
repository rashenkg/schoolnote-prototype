#!/usr/bin/env python3
"""Task 4 parent portal: local classroom demo, Python standard library only.

Run: python3 server.py
This server deliberately binds ONLY to 127.0.0.1. Demo account selection is
not real authentication. Do not deploy it or use it with real student data.
"""
import argparse
import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from datetime import date
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from seed_demo import ROOT, DEMO_FILENAME, initialize_demo

COOKIE = "task4_demo_session"
STATUSES = {"excused", "pending", "unexcused"}
SESSION_SECONDS = 8 * 60 * 60
MAX_BODY = 2048


class APIError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def session_token(parent_id, secret):
    payload = f"{parent_id}:{int(time.time()) + SESSION_SECONDS}".encode()
    encoded = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    signature = hmac.new(secret, encoded.encode(), hashlib.sha256).hexdigest()
    return encoded + "." + signature


def session_parent(cookie_header, secret):
    try:
        jar = SimpleCookie()
        jar.load(cookie_header or "")
        token = jar[COOKIE].value
        encoded, signature = token.split(".", 1)
        expected = hmac.new(secret, encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        parent, expires = base64.urlsafe_b64decode(
            encoded + "=" * (-len(encoded) % 4)).decode().split(":")
        return int(parent) if int(expires) > time.time() else None
    except (KeyError, ValueError, UnicodeError):
        return None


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


class PortalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, db_path):
        self.db_path = Path(db_path)
        self.secret = secrets.token_bytes(32)
        super().__init__(address, PortalHandler)


class PortalHandler(BaseHTTPRequestHandler):
    server_version = "Task4Demo"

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
        if parent is None or not db.execute(
                "SELECT 1 FROM users WHERE user_id = ?", (parent,)).fetchone():
            raise APIError(401, "Choose a demo account to continue.")
        return parent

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
                    parent_id = session_parent(self.headers.get("Cookie"), self.server.secret)
                    parent = db.execute("""SELECT user_id, user_fname, user_lname
                        FROM users WHERE user_id = ?""", (parent_id,)).fetchone()
                    accounts = [dict(r) for r in db.execute("""SELECT user_id,
                        user_fname, user_lname FROM users ORDER BY user_id""")]
                    return self.respond(200, {"parent": dict(parent) if parent else None,
                                             "demo_accounts": accounts, "demo": True})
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

    def do_POST(self):
        try:
            self.validate_local_request(mutation=True)
            if self.path not in ("/api/demo/login", "/api/logout"):
                raise APIError(404, "Page not found.")
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise APIError(400, "Invalid request.") from None
            if length < 0 or length > MAX_BODY:
                raise APIError(413, "Request is too large.")
            if self.path == "/api/logout":
                self.rfile.read(length)
                return self.respond(200, {"ok": True}, extra={
                    "Set-Cookie": f"{COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"})
            if self.headers.get_content_type() != "application/json":
                raise APIError(415, "Send a JSON request.")
            try:
                payload = json.loads(self.rfile.read(length))
                parent = payload["user_id"]
                if type(parent) is not int:
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                raise APIError(400, "Choose a valid demo account.") from None
            with connect(self.server.db_path) as db:
                if not db.execute("SELECT 1 FROM users WHERE user_id = ?", (parent,)).fetchone():
                    raise APIError(400, "Choose a valid demo account.")
            token = session_token(parent, self.server.secret)
            self.respond(200, {"ok": True}, extra={"Set-Cookie":
                f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_SECONDS}"})
        except APIError as exc:
            self.respond(exc.status, {"error": exc.message})
        except sqlite3.Error:
            self.respond(500, {"error": "Could not open the demo account."})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")
    db_path = ROOT / "data" / DEMO_FILENAME
    initialize_demo(db_path)
    try:
        server = PortalServer(("127.0.0.1", args.port), db_path)
    except OSError as exc:
        parser.exit(1, f"Cannot start the demo: {exc}\nTry: python3 server.py --port 8001\n")
    print(f"\nTask 4 • Parent portal\nOpen http://127.0.0.1:{args.port}\n"
          "Fictional classroom demo only. Press Ctrl+C to stop.\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDemo stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
