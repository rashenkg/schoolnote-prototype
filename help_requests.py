"""F9: parents send technical help requests to staff at their child's school.

Standard library only. Parents see only their own requests. Staff see only
requests sent to the schools they are assigned to.
"""
from datetime import datetime, timezone

from common import APIError, single_line_field, text_field

CATEGORIES = {"sign_in", "submitting", "uploading", "viewing", "other"}
STATUSES = {"open", "in_progress", "resolved"}

SUMMARY = """SELECT r.request_id, r.category, r.subject, r.status, r.created_at,
    r.updated_at, c.campus_name, u.user_fname AS parent_fname, u.user_lname AS parent_lname,
    (SELECT COUNT(*) FROM support_messages m WHERE m.request_id = r.request_id) AS message_count,
    (SELECT m.author_role FROM support_messages m WHERE m.request_id = r.request_id
     ORDER BY m.message_id DESC LIMIT 1) AS last_author_role
    FROM support_requests r JOIN campus c ON c.campus_id = r.campus_id
    JOIN users u ON u.user_id = r.parent_user_id"""


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parent_campus(db, parent_id, payload):
    """The school a request goes to: the one the parent's children attend."""
    campuses = [row[0] for row in db.execute("""SELECT DISTINCT s.campus_id FROM students s
        JOIN parent_student_assoc p ON p.student_id = s.student_id
        WHERE p.parent_user_id = ? ORDER BY s.campus_id""", (parent_id,))]
    if len(campuses) == 1:
        return campuses[0]
    campus_id = payload.get("campus_id")
    if type(campus_id) is int and campus_id in campuses:
        return campus_id
    if not campuses:
        raise APIError(403, "This account is not linked to a school yet.")
    raise APIError(400, "Choose which school to contact.")


def list_for_parent(db, parent_id):
    return [dict(row) for row in db.execute(SUMMARY + """
        WHERE r.parent_user_id = ? ORDER BY r.updated_at DESC, r.request_id DESC""", (parent_id,))]


def list_for_staff(db, campuses, query):
    marks = ",".join("?" for _ in campuses)
    status = query.get("status", [""])[0]
    if status and status not in STATUSES:
        raise APIError(400, "Choose a valid request status.")
    requests = [dict(row) for row in db.execute(SUMMARY + f"""
        WHERE r.campus_id IN ({marks}) AND (? = '' OR r.status = ?)
        ORDER BY r.status = 'resolved', r.updated_at DESC, r.request_id DESC""",
        [*campuses, status, status])]
    counts = {name: 0 for name in STATUSES}
    for row in db.execute(f"""SELECT status, COUNT(*) FROM support_requests
            WHERE campus_id IN ({marks}) GROUP BY status""", campuses):
        counts[row[0]] = row[1]
    return {"requests": requests, "counts": counts}


def get_request(db, request_id, parent_id=None, campuses=None):
    """Load one request and its messages, scoped to the parent or the staff member's schools."""
    if parent_id is not None:
        row = db.execute(SUMMARY + " WHERE r.request_id = ? AND r.parent_user_id = ?",
                         (request_id, parent_id)).fetchone()
    else:
        marks = ",".join("?" for _ in campuses)
        row = db.execute(SUMMARY + f" WHERE r.request_id = ? AND r.campus_id IN ({marks})",
                         [request_id, *campuses]).fetchone()
    if row is None:
        raise APIError(404, "Help request not found.")
    request = dict(row)
    if parent_id is None:
        contact = db.execute("""SELECT u.user_email, u.user_phone FROM support_requests r
            JOIN users u ON u.user_id = r.parent_user_id WHERE r.request_id = ?""",
            (request_id,)).fetchone()
        request.update(parent_email=contact["user_email"], parent_phone=contact["user_phone"])
    request["messages"] = [dict(message) for message in db.execute("""SELECT m.message_id,
        m.author_role, m.body, m.created_at, u.user_fname AS author_fname,
        u.user_lname AS author_lname FROM support_messages m
        JOIN users u ON u.user_id = m.author_user_id
        WHERE m.request_id = ? ORDER BY m.message_id""", (request_id,))]
    return request


def create_request(db, parent_id, payload):
    category = payload.get("category")
    if category not in CATEGORIES:
        raise APIError(400, "Choose what you need help with.")
    subject = single_line_field(payload, "subject", "a subject", 120)
    message = text_field(payload, "message", "a description of the problem", 2000)
    campus_id = parent_campus(db, parent_id, payload)
    created_at = now_utc()
    db.execute("BEGIN IMMEDIATE")
    request_id = db.execute("""INSERT INTO support_requests (parent_user_id, campus_id, category,
        subject, status, created_at, updated_at) VALUES (?, ?, ?, ?, 'open', ?, ?)""",
        (parent_id, campus_id, category, subject, created_at, created_at)).lastrowid
    db.execute("""INSERT INTO support_messages (request_id, author_user_id, author_role, body,
        created_at) VALUES (?, ?, 'parent', ?, ?)""", (request_id, parent_id, message, created_at))
    return get_request(db, request_id, parent_id=parent_id)


def add_message(db, request_id, author_id, role, payload, campuses=None):
    """Add a reply. Staff may also set the status, and a staff reply to an open
    request marks it In progress. Parents cannot reply to a resolved request."""
    body = text_field(payload, "message", "a message", 2000)
    status = payload.get("status") if role == "attendance_staff" else None
    if status is not None and status not in STATUSES:
        raise APIError(400, "Choose a valid request status.")
    scope = {"parent_id": author_id} if role == "parent" else {"campuses": campuses}
    db.execute("BEGIN IMMEDIATE")
    request = get_request(db, request_id, **scope)
    if role == "parent" and request["status"] == "resolved":
        raise APIError(409, "This request is resolved. Start a new request if you still need help.")
    if status is None:
        status = "in_progress" if role == "attendance_staff" and request["status"] == "open" \
            else request["status"]
    created_at = now_utc()
    db.execute("""INSERT INTO support_messages (request_id, author_user_id, author_role, body,
        created_at) VALUES (?, ?, ?, ?, ?)""", (request_id, author_id, role, body, created_at))
    db.execute("UPDATE support_requests SET status = ?, updated_at = ? WHERE request_id = ?",
               (status, created_at, request_id))
    return get_request(db, request_id, **scope)
