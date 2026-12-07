"""Doctor portal: parent-issued one-time codes and provider note submission.

A doctor can never search or browse students. A parent creates a code for one
child; it reveals that child's name only to a signed-in provider who types it,
and it is spent by the first successful submission.
"""
import secrets
import time
from datetime import date

import note_changes
from auth import audit, token_hash
from common import (APIError, connect, insert_note, submission_dates,
                    text_field, uploaded_note)

# No 0/O or 1/I, so a code can be read aloud or copied from paper.
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 10
CODE_SECONDS = 14 * 24 * 60 * 60
MAX_ACTIVE_CODES = 5
MAX_BAD_CODES = 10
BAD_CODE_WINDOW = 15 * 60
BAD_CODE = "That code is not valid. It may be mistyped, used, expired or cancelled."


def normalize_code(value):
    if not isinstance(value, str) or len(value) > 40:
        return ""
    return value.upper().replace("-", "").replace(" ", "")


def code_state(row, now):
    if row["used_at"]:
        return "used"
    if row["revoked_at"]:
        return "cancelled"
    return "expired" if row["expires_at"] <= now else "active"


def create_code(db, parent_id, student_id):
    db.execute("BEGIN IMMEDIATE")
    if not db.execute("""SELECT 1 FROM parent_student_assoc
            WHERE parent_user_id = ? AND student_id = ?""", (parent_id, student_id)).fetchone():
        raise APIError(404, "Student not found.")
    now = int(time.time())
    active = db.execute("""SELECT count(*) FROM provider_codes WHERE parent_user_id = ?
        AND used_at IS NULL AND revoked_at IS NULL AND expires_at > ?""", (parent_id, now)).fetchone()[0]
    if active >= MAX_ACTIVE_CODES:
        raise APIError(409, f"Cancel an unused code first. At most {MAX_ACTIVE_CODES} can be active.")
    code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    db.execute("""INSERT INTO provider_codes
        (code_hash, student_id, parent_user_id, created_at, expires_at) VALUES (?, ?, ?, ?, ?)""",
        (token_hash(code), student_id, parent_id, now, now + CODE_SECONDS))
    audit(db, "provider_code_created", parent_id, detail=f"student_id={student_id}")
    return {"code": f"{code[:5]}-{code[5:]}", "expires_at": now + CODE_SECONDS}


def list_codes(db, parent_id):
    now = int(time.time())
    rows = db.execute("""SELECT c.code_id, c.created_at, c.expires_at, c.used_at, c.revoked_at,
            s.student_fname, s.student_lname
        FROM provider_codes c JOIN students s ON s.student_id = c.student_id
        JOIN parent_student_assoc p ON p.student_id = c.student_id
             AND p.parent_user_id = c.parent_user_id
        WHERE c.parent_user_id = ? ORDER BY c.code_id DESC LIMIT 20""", (parent_id,))
    return [{"code_id": r["code_id"], "student_fname": r["student_fname"],
             "student_lname": r["student_lname"], "created_at": r["created_at"],
             "expires_at": r["expires_at"], "state": code_state(r, now)} for r in rows]


def revoke_code(db, parent_id, code_id):
    changed = db.execute("""UPDATE provider_codes SET revoked_at = ?
        WHERE code_id = ? AND parent_user_id = ? AND used_at IS NULL AND revoked_at IS NULL""",
        (int(time.time()), code_id, parent_id)).rowcount
    if not changed:
        raise APIError(404, "There is no unused code to cancel.")
    audit(db, "provider_code_cancelled", parent_id, detail=f"code_id={code_id}")


def find_code(db, code):
    """Return the child behind a usable code, or None."""
    return db.execute("""SELECT c.code_id, s.student_id, s.campus_id, s.student_fname,
            s.student_lname, s.grade, m.campus_name
        FROM provider_codes c
        JOIN students s ON s.student_id = c.student_id
        JOIN campus m ON m.campus_id = s.campus_id
        JOIN parent_student_assoc p ON p.student_id = c.student_id
             AND p.parent_user_id = c.parent_user_id
        JOIN accounts a ON a.user_id = c.parent_user_id AND a.active = 1
        WHERE c.code_hash = ? AND c.used_at IS NULL AND c.revoked_at IS NULL AND c.expires_at > ?""",
        (token_hash(normalize_code(code)), int(time.time()))).fetchone()


def check_attempt_limit(db, doctor_id):
    recent = db.execute("""SELECT count(*) FROM audit_log WHERE actor_user_id = ?
        AND action IN ('provider_code_rejected', 'provider_dates_refused')
        AND happened_at > ?""",
        (doctor_id, int(time.time()) - BAD_CODE_WINDOW)).fetchone()[0]
    if recent >= MAX_BAD_CODES:
        raise APIError(429, "Too many unsuccessful attempts. Wait 15 minutes and try again.")


def require_code(db_path, doctor_id, code):
    """Check a code, limiting guesses. The failed attempt is committed before raising."""
    with connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        check_attempt_limit(db, doctor_id)
        found = find_code(db, code)
        if found is None:
            audit(db, "provider_code_rejected", doctor_id)
    if found is None:
        raise APIError(404, BAD_CODE)
    return found


def lookup(db_path, doctor_id, payload):
    found = require_code(db_path, doctor_id, payload.get("code"))
    return {key: found[key] for key in ("student_fname", "student_lname", "grade", "campus_name")}


def doctor_profile(db, doctor_id):
    profile = db.execute("""SELECT u.user_fname, u.user_lname, d.clinic, d.license_number
        FROM doctor_profiles d JOIN users u ON u.user_id = d.user_id
        WHERE d.user_id = ?""", (doctor_id,)).fetchone()
    if profile is None:
        raise APIError(403, "This account has no provider profile. Contact a school administrator.")
    return profile


def template_document(payload, student, profile, dates, submitted_at, provider_name=None):
    reason = text_field(payload, "reason", "the provider's statement", 1000)
    if provider_name is None:
        provider_name = f"{profile['user_fname']} {profile['user_lname']}"
    lines = [
        "SCHOOLNOTE PROVIDER ABSENCE NOTE",
        "Classroom demo. Use fictional information only.",
        "",
        f"Student: {student['student_fname']} {student['student_lname']}",
        f"Grade: {student['grade']}",
        f"Absence date(s): {', '.join(dates)}",
        "",
        "Provider statement:",
        reason,
        "",
        f"Provider: {provider_name}",
        f"Clinic: {profile['clinic']}",
        f"License number: {profile['license_number']}",
        "Submitted from a provider account registered by a school administrator.",
        f"Submitted on: {submitted_at}",
        "",
    ]
    return "\n".join(lines).encode("utf-8"), f"provider_note_{dates[0]}.txt", "text/plain"


def submit(db_path, doctor_id, payload):
    checked = require_code(db_path, doctor_id, payload.get("code"))
    dates = submission_dates(payload)
    submitted_at = date.today().isoformat()
    method = payload.get("method")
    if method not in ("template", "scan"):
        raise APIError(400, "Choose a template or an uploaded scan.")
    try:
        note = save_note(db_path, doctor_id, payload, checked, dates, submitted_at, method)
    except APIError as exc:
        if exc.status == 409:
            # A refusal reveals that no absence is on record, so it is counted
            # to stop a code being used to probe a child's attendance.
            with connect(db_path) as db:
                audit(db, "provider_dates_refused", doctor_id)
        raise
    # A successful submission does not report which dates the school has on record.
    return {"note_id": note["note_id"], "review_status": "pending",
            "claimed_dates": note["claimed_dates"], "submitted_at": submitted_at}


def save_note(db_path, doctor_id, payload, checked, dates, submitted_at, method):
    """Spend the code and store the note in one transaction."""
    with connect(db_path) as db:
        profile = doctor_profile(db, doctor_id)
        document = (template_document(payload, checked, profile, dates, submitted_at)
                    if method == "template" else uploaded_note(payload))
        db.execute("BEGIN IMMEDIATE")
        # Check again under the write lock so one code cannot be spent twice.
        student = find_code(db, payload.get("code"))
        if student is None:
            raise APIError(404, BAD_CODE)
        note = insert_note(db, doctor_id, student, "doctor", dates, submitted_at, document)
        db.execute("UPDATE provider_codes SET used_at = ? WHERE code_id = ?",
                   (int(time.time()), student["code_id"]))
        db.execute("""INSERT INTO note_provider
            (note_id, doctor_user_id, code_id, provider_name, clinic, license_number)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (note["note_id"], doctor_id, student["code_id"],
             f"{profile['user_fname']} {profile['user_lname']}", profile["clinic"],
             profile["license_number"]))
        audit(db, "provider_note_submitted", doctor_id, detail=f"note_id={note['note_id']}")
    return note


def list_notes(db, doctor_id):
    notes = [dict(r) for r in db.execute("""SELECT n.note_id, m.review_status, m.submitted_at,
            m.filename, s.student_fname, s.student_lname
        FROM note_provider p
        JOIN notes n ON n.note_id = p.note_id
        JOIN note_metadata m ON m.note_id = n.note_id
        JOIN provider_codes c ON c.code_id = p.code_id
        JOIN students s ON s.student_id = c.student_id
        WHERE p.doctor_user_id = ? ORDER BY n.note_id DESC""", (doctor_id,))]
    for note in notes:
        note["claimed_dates"] = [r[0] for r in db.execute(
            "SELECT claimed_date FROM note_claimed_dates WHERE note_id = ? ORDER BY claimed_date",
            (note["note_id"],))]
        latest = db.execute("""SELECT review_status, comment FROM note_review_history WHERE note_id = ?
            ORDER BY review_id DESC LIMIT 1""", (note["note_id"],)).fetchone()
        note["review_comment"] = latest["comment"] if latest else None
        note["can_resubmit"] = (note["review_status"] == "needs_correction" and latest is not None
                                and latest["review_status"] == "needs_correction")
    return notes


def correction_source(db, doctor_id, note_id):
    row = db.execute("""SELECT n.note_id, n.note, m.review_status, m.submitted_at,
        m.filename, m.mime_type, s.student_id, s.student_fname, s.student_lname, s.grade,
        p.provider_name, p.clinic, p.license_number
        FROM note_provider p JOIN notes n ON n.note_id = p.note_id
        JOIN note_metadata m ON m.note_id = n.note_id
        JOIN provider_codes c ON c.code_id = p.code_id
        JOIN students s ON s.student_id = c.student_id AND s.campus_id = n.campus_id
        WHERE p.note_id = ? AND p.doctor_user_id = ? AND n.user_id = ?""",
        (note_id, doctor_id, doctor_id)).fetchone()
    if row is None:
        raise APIError(404, "Note not found.")
    return row


def correction_details(db, doctor_id, note_id):
    row = correction_source(db, doctor_id, note_id)
    request = note_changes.correction_request(db, note_id, row["review_status"])
    if request is None:
        raise APIError(409, "This note is no longer waiting for a correction.")
    statement = ""
    if row["mime_type"] == "text/plain":
        text = bytes(row["note"]).decode("utf-8", errors="replace")
        _, marker, rest = text.partition("\nProvider statement:\n")
        if marker:
            statement = rest.rsplit("\n\nProvider: ", 1)[0]
    details = {key: row[key] for key in ("note_id", "student_fname", "student_lname", "grade",
                                         "filename", "mime_type")}
    details.update(correction_request=request, statement=statement,
                   claimed_dates=note_changes.claimed_dates_for(db, note_id))
    return details


def resubmit(db_path, doctor_id, note_id, payload):
    with connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        check_attempt_limit(db, doctor_id)
        current = correction_source(db, doctor_id, note_id)
        db.execute("SAVEPOINT provider_correction")
        try:
            note = note_changes.resubmit_note(
                db, doctor_id, current, payload,
                lambda dates: template_document(payload, current, current, dates,
                                                current["submitted_at"], current["provider_name"]),
            )
        except APIError as exc:
            if exc.status != 409 or exc.message != note_changes.NO_ABSENCE_MESSAGE:
                raise
            db.execute("ROLLBACK TO provider_correction")
            audit(db, "provider_dates_refused", doctor_id)
            note = None
        db.execute("RELEASE provider_correction")
    if note is None:
        raise APIError(409, "The school could not match the corrected dates. Check with the attendance office.")
    return {key: note[key] for key in ("note_id", "review_status", "claimed_dates", "submitted_at",
                                       "saved_version")}


def get_file(db, doctor_id, note_id):
    row = db.execute("""SELECT n.note, m.filename, m.mime_type FROM note_provider p
        JOIN notes n ON n.note_id = p.note_id JOIN note_metadata m ON m.note_id = n.note_id
        WHERE p.note_id = ? AND p.doctor_user_id = ?""", (note_id, doctor_id)).fetchone()
    if row is None:
        raise APIError(404, "Note not found.")
    return row


def provider_for_note(db, note_id):
    row = db.execute("""SELECT provider_name, clinic, license_number FROM note_provider
        WHERE note_id = ?""", (note_id,)).fetchone()
    return dict(row) if row else None
