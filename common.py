"""Helpers shared by the SchoolNote server modules. Standard library only."""
import base64
from contextlib import contextmanager
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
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
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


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


def insert_note(db, user_id, student, note_type, dates, submitted_at, document):
    """Save one note, its claimed dates and its absence links.

    The caller must already hold a write transaction (BEGIN IMMEDIATE).
    """
    content, filename, mime_type = document
    marks = ",".join("?" for _ in dates)
    absences = db.execute(f"""SELECT absence_id, absence_date FROM absences
        WHERE student_id = ? AND absence_date IN ({marks}) ORDER BY absence_date""",
        [student["student_id"], *dates]).fetchall()
    # Every note view reaches notes through a linked absence, so a note with no
    # link would be invisible. Attendance records belong to the school, so this
    # refuses the note instead of creating absences.
    if not absences:
        raise APIError(409, "The school has no absence on record for this child on those dates. "
                            "Check the dates or contact the attendance office.")
    note_id = db.execute("INSERT INTO notes (user_id, campus_id, note) VALUES (?, ?, ?)",
                         (user_id, student["campus_id"], content)).lastrowid
    db.execute("""INSERT INTO note_metadata
        (note_id, note_type, review_status, submitted_at, filename, mime_type)
        VALUES (?, ?, 'pending', ?, ?, ?)""", (note_id, note_type, submitted_at, filename, mime_type))
    db.executemany("INSERT INTO note_claimed_dates (note_id, claimed_date) VALUES (?, ?)",
                   [(note_id, day) for day in dates])
    db.executemany("INSERT INTO absence_note_assoc (absence_id, note_id) VALUES (?, ?)",
                   [(absence["absence_id"], note_id) for absence in absences])
    db.execute("INSERT INTO note_notifications (note_id) VALUES (?)", (note_id,))
    linked = [absence["absence_date"] for absence in absences]
    return {"note_id": note_id, "note_type": note_type, "review_status": "pending",
            "submitted_at": submitted_at, "filename": filename, "mime_type": mime_type,
            "claimed_dates": dates, "linked_dates": linked,
            "unmatched_dates": [day for day in dates if day not in linked]}
