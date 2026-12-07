"""Save note versions for pending changes and requested corrections."""
from datetime import date, datetime, timezone

from common import APIError, submission_dates, uploaded_note

NO_ABSENCE_MESSAGE = ("The school has no absence on record for this child on those dates. "
                      "Check the dates or contact the attendance office.")


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def claimed_dates_for(db, note_id):
    return [row[0] for row in db.execute("""SELECT claimed_date FROM note_claimed_dates
        WHERE note_id = ? ORDER BY claimed_date""", (note_id,))]


def note_versions(db, note_id):
    """Earlier versions of a note, newest first, without their file contents."""
    versions = []
    for row in db.execute("""SELECT v.version_number,
            CASE WHEN r.correction_review_id IS NOT NULL THEN 'resubmitted'
                 ELSE v.change_type END AS change_type, v.changed_at,
            v.note_type, v.filename, v.mime_type, v.claimed_dates,
            u.user_fname AS changed_by_fname, u.user_lname AS changed_by_lname
            FROM note_versions v JOIN users u ON u.user_id = v.changed_by
            LEFT JOIN note_resubmissions r ON r.note_id = v.note_id AND r.version_number = v.version_number
            WHERE v.note_id = ? ORDER BY v.version_number DESC""", (note_id,)):
        version = dict(row)
        version["claimed_dates"] = [day for day in version["claimed_dates"].split(",") if day]
        versions.append(version)
    return versions


def version_file(db, note_id, version_number):
    """Call only after the caller has checked access to note_id."""
    row = db.execute("""SELECT note, filename, mime_type FROM note_versions
        WHERE note_id = ? AND version_number = ?""", (note_id, version_number)).fetchone()
    if row is None:
        raise APIError(404, "Version not found.")
    return row


def change_block(db, note_id, submitted_by, parent_id, review_status):
    """Return (status, message) when this parent may not edit or withdraw the note."""
    if submitted_by != parent_id:
        return 403, "Only the parent who submitted this note can change it."
    if review_status == "withdrawn":
        return 409, "This note was withdrawn, so it can no longer be changed."
    reviewed = db.execute("SELECT 1 FROM note_review_history WHERE note_id = ? LIMIT 1",
                          (note_id,)).fetchone()
    if review_status != "pending" or reviewed:
        return 409, "The school has already reviewed this note, so it can no longer be changed."
    return None


def template_fields(text, note_type):
    """Read the answers back out of a note the server generated, to prefill an edit.

    Returns None for uploaded scans and for notes in any other format.
    """
    if not text.startswith("SCHOOLNOTE ABSENCE NOTE\n") or "\nReason:\n" not in text:
        return None
    marker = "\n\nProvider: " if note_type == "doctor" else "\n\nSigned by parent or guardian: "
    start = text.index("\nReason:\n") + len("\nReason:\n")
    end = text.rfind(marker)
    if end < start:
        return None
    lines = text[end + 2:].splitlines()
    fields = {"reason": text[start:end], "signer": lines[0].split(": ", 1)[1], "clinic": ""}
    if note_type == "doctor" and len(lines) > 1 and lines[1].startswith("Clinic: "):
        fields["clinic"] = lines[1][len("Clinic: "):]
    return fields


def add_change_details(db, parent_id, note):
    """Add what the parent's note viewer needs for F6 to a note from get_note()."""
    note_id = note["note_id"]
    submitted_by = db.execute("SELECT user_id FROM notes WHERE note_id = ?", (note_id,)).fetchone()[0]
    note["claimed_dates"] = claimed_dates_for(db, note_id)
    note["versions"] = note_versions(db, note_id)
    note["submitted_by_you"] = submitted_by == parent_id
    note["can_change"] = change_block(db, note_id, submitted_by, parent_id,
                                      note["review_status"]) is None
    note["correction_request"] = (correction_request(db, note_id, note["review_status"])
                                  if note["submitted_by_you"] else None)
    note["template_fields"] = None
    if (note["can_change"] or note["correction_request"]) and note["mime_type"] == "text/plain":
        note["template_fields"] = template_fields(
            bytes(note["note"]).decode("utf-8", errors="replace"), note["note_type"])
    return note


def correction_request(db, note_id, status):
    if status != "needs_correction":
        return None
    row = db.execute("""SELECT review_id, review_status, comment FROM note_review_history
        WHERE note_id = ?
        ORDER BY review_id DESC LIMIT 1""", (note_id,)).fetchone()
    if row is None or row["review_status"] != "needs_correction":
        return None
    return {"review_id": row["review_id"], "comment": row["comment"]}


def note_for_update(db, note_id):
    row = db.execute("""SELECT n.note_id, n.user_id, n.note, m.note_type, m.review_status,
        m.filename, m.mime_type FROM notes n JOIN note_metadata m ON m.note_id = n.note_id
        WHERE n.note_id = ?""", (note_id,)).fetchone()
    if row is None:
        raise APIError(404, "Note not found.")
    return row


def locked_note(db, parent_id, note_id):
    """Re-read a note inside the write transaction and check the parent may change it.

    Run after BEGIN IMMEDIATE, so a staff review cannot slip in between this
    check and the parent's change.
    """
    row = note_for_update(db, note_id)
    blocked = change_block(db, note_id, row["user_id"], parent_id, row["review_status"])
    if blocked:
        raise APIError(*blocked)
    return row


def save_version(db, row, user_id, change_type, changed_at):
    """Copy the note as it is right now into note_versions before it changes."""
    number = db.execute("""SELECT COALESCE(MAX(version_number), 0) + 1 FROM note_versions
        WHERE note_id = ?""", (row["note_id"],)).fetchone()[0]
    db.execute("""INSERT INTO note_versions (note_id, version_number, note, note_type, filename,
        mime_type, claimed_dates, change_type, changed_by, changed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (row["note_id"], number, row["note"], row["note_type"], row["filename"], row["mime_type"],
         ",".join(claimed_dates_for(db, row["note_id"])), change_type, user_id, changed_at))
    return number


def relink(db, note_id, student_id, dates):
    """Replace the note's claimed dates and absence links. Refuses dates with no absence."""
    marks = ",".join("?" for _ in dates)
    absences = db.execute(f"""SELECT absence_id, absence_date FROM absences
        WHERE student_id = ? AND absence_date IN ({marks}) ORDER BY absence_date""",
        [student_id, *dates]).fetchall()
    if not absences:
        raise APIError(409, NO_ABSENCE_MESSAGE)
    db.execute("DELETE FROM absence_note_assoc WHERE note_id = ?", (note_id,))
    db.execute("DELETE FROM note_claimed_dates WHERE note_id = ?", (note_id,))
    db.executemany("INSERT INTO note_claimed_dates (note_id, claimed_date) VALUES (?, ?)",
                   [(note_id, day) for day in dates])
    db.executemany("INSERT INTO absence_note_assoc (absence_id, note_id) VALUES (?, ?)",
                   [(absence["absence_id"], note_id) for absence in absences])
    return [absence["absence_date"] for absence in absences]


def edit_note(db, parent_id, current, payload, make_template):
    """Replace a pending note's content and dates, keeping the old version.

    current is the parent's note from get_note(), which already checked the
    family. The child stays the same. The same rules as a new note apply. For
    a scan, leaving out file_data keeps the current file. make_template is
    server.template_note.
    """
    note_id = current["note_id"]
    add_change_details(db, parent_id, current)
    # Check early so a refused edit fails before a large upload is decoded.
    # locked_note() checks again inside the transaction.
    if not current["can_change"]:
        submitter = parent_id if current["submitted_by_you"] else None
        raise APIError(*change_block(db, note_id, submitter, parent_id, current["review_status"]))
    if "student_id" in payload and payload["student_id"] != current["student_id"]:
        raise APIError(400, "A note's child can't be changed. Withdraw it and submit a new note.")
    student = db.execute("""SELECT student_id, campus_id, student_fname, student_lname, grade
        FROM students WHERE student_id = ?""", (current["student_id"],)).fetchone()
    note_type = payload.get("note_type")
    if note_type not in ("parent", "doctor"):
        raise APIError(400, "Choose a parent or doctor note.")
    dates = submission_dates(payload)
    method = payload.get("method")
    if method == "template":
        parent = db.execute("SELECT user_fname, user_lname FROM users WHERE user_id = ?",
                            (parent_id,)).fetchone()
        document = make_template(payload, note_type, student, parent, dates,
                                 current["submitted_at"], edited_on=date.today().isoformat())
    elif method == "scan":
        if payload.get("file_data") is None and payload.get("filename") is None:
            if current["mime_type"] == "text/plain":
                raise APIError(400, "Choose a PDF, PNG, or JPEG file.")
            document = None  # keep the current file
        else:
            document = uploaded_note(payload)
    else:
        raise APIError(400, "Choose a template or an uploaded scan.")

    db.execute("BEGIN IMMEDIATE")
    row = locked_note(db, parent_id, note_id)
    if document is None:
        document = (row["note"], row["filename"], row["mime_type"])
    content, filename, mime_type = document
    version = save_version(db, row, parent_id, "edited", now_utc())
    linked = relink(db, note_id, student["student_id"], dates)
    db.execute("UPDATE notes SET note = ? WHERE note_id = ?", (content, note_id))
    db.execute("""UPDATE note_metadata SET note_type = ?, filename = ?, mime_type = ?
        WHERE note_id = ?""", (note_type, filename, mime_type, note_id))
    return {"note_id": note_id, "note_type": note_type, "review_status": "pending",
            "submitted_at": current["submitted_at"], "filename": filename,
            "mime_type": mime_type, "claimed_dates": dates, "linked_dates": linked,
            "unmatched_dates": [day for day in dates if day not in linked],
            "saved_version": version}


def resubmit_note(db, sender_id, current, payload, make_document):
    """Replace a requested correction inside the caller's write transaction."""
    note_id = current["note_id"]
    row = note_for_update(db, note_id)
    if row["user_id"] != sender_id:
        raise APIError(403, "Only the account that submitted this note can revise it.")
    request = correction_request(db, note_id, row["review_status"])
    request_id = payload.get("correction_review_id")
    if request is None or type(request_id) is not int or request_id != request["review_id"]:
        raise APIError(409, "The correction request changed. Open the note again to see its current status.")
    if payload.get("student_id", current["student_id"]) != current["student_id"]:
        raise APIError(400, "The child on a correction must match the original note.")
    if payload.get("note_type", row["note_type"]) != row["note_type"]:
        raise APIError(400, "The note type on a correction must match the original note.")
    dates = submission_dates(payload)
    method = payload.get("method")
    if method == "template":
        document = make_document(dates)
    elif method == "scan":
        if payload.get("file_data") is None and payload.get("filename") is None and row["mime_type"] != "text/plain":
            document = (row["note"], row["filename"], row["mime_type"])
        else:
            document = uploaded_note(payload)
    else:
        raise APIError(400, "Choose a template or an uploaded scan.")
    content, filename, mime_type = document
    version = save_version(db, row, sender_id, "edited", now_utc())
    linked = relink(db, note_id, current["student_id"], dates)
    db.execute("UPDATE notes SET note = ? WHERE note_id = ?", (content, note_id))
    db.execute("""UPDATE note_metadata SET review_status = 'pending', filename = ?, mime_type = ?
        WHERE note_id = ?""", (filename, mime_type, note_id))
    db.execute("INSERT INTO note_resubmissions VALUES (?, ?, ?)", (request_id, note_id, version))
    db.execute("INSERT INTO note_notifications (note_id, resubmission_review_id) VALUES (?, ?)",
               (note_id, request_id))
    return {"note_id": note_id, "review_status": "pending", "submitted_at": current["submitted_at"],
            "claimed_dates": dates, "linked_dates": linked,
            "unmatched_dates": [day for day in dates if day not in linked],
            "saved_version": version}


def withdraw_note(db, parent_id, note_id):
    """Withdraw a pending note. It stays in history, but staff can no longer review it.

    The caller must already have checked the family with get_note().
    """
    db.execute("BEGIN IMMEDIATE")
    row = locked_note(db, parent_id, note_id)
    withdrawn_at = now_utc()
    version = save_version(db, row, parent_id, "withdrawn", withdrawn_at)
    db.execute("UPDATE note_metadata SET review_status = 'withdrawn' WHERE note_id = ?", (note_id,))
    return {"note_id": note_id, "review_status": "withdrawn", "withdrawn_at": withdrawn_at,
            "saved_version": version}
