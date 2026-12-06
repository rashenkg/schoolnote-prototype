"""User management for school administrators."""
import time

from auth import (audit, hash_password, normalize_email, revoke_sessions, temporary_password)
from common import APIError, single_line_field

ROLES = ("admin", "attendance_staff", "parent", "doctor")
# Only these two roles can be swapped; parent and doctor accounts carry their own records.
STAFF_ROLES = {"admin", "attendance_staff"}


def id_list(payload, key, label, table, column, db):
    values = payload.get(key, [])
    if not isinstance(values, list) or len(values) > 200 or any(
            type(v) is not int or not 0 < v < 2 ** 62 for v in values):
        raise APIError(400, f"Choose valid {label}.")
    values = sorted(set(values))
    for value in values:
        # table and column are fixed names supplied by this module, never by users.
        if not db.execute(f"SELECT 1 FROM {table} WHERE {column} = ?", (value,)).fetchone():
            raise APIError(400, f"Choose valid {label}.")
    return values


def get_account(db, user_id):
    row = db.execute("""SELECT a.user_id, a.email, a.role, a.active, a.must_change_password,
            a.locked_until, a.last_login_at, u.user_fname, u.user_lname, u.user_phone,
            d.clinic, d.license_number
        FROM accounts a JOIN users u ON u.user_id = a.user_id
        LEFT JOIN doctor_profiles d ON d.user_id = a.user_id
        WHERE a.user_id = ?""", (user_id,)).fetchone()
    if row is None:
        raise APIError(404, "Account not found.")
    account = dict(row)
    account["active"] = bool(account["active"])
    account["must_change_password"] = bool(account["must_change_password"])
    account["locked"] = account.pop("locked_until") > time.time()
    account["campus_ids"] = [r[0] for r in db.execute(
        "SELECT campus_id FROM campus_user_assoc WHERE user_id = ? ORDER BY campus_id", (user_id,))]
    account["student_ids"] = [r[0] for r in db.execute(
        "SELECT student_id FROM parent_student_assoc WHERE parent_user_id = ? ORDER BY student_id",
        (user_id,))]
    return account


def list_accounts(db):
    ids = [r[0] for r in db.execute("""SELECT a.user_id FROM accounts a
        JOIN users u ON u.user_id = a.user_id ORDER BY u.user_lname, u.user_fname, a.user_id""")]
    return [get_account(db, user_id) for user_id in ids]


def directory(db):
    return {"campuses": [dict(r) for r in db.execute(
                "SELECT campus_id, campus_name FROM campus ORDER BY campus_name")],
            "students": [dict(r) for r in db.execute("""SELECT s.student_id, s.student_fname,
                s.student_lname, s.grade, s.campus_id, c.campus_name FROM students s
                JOIN campus c ON c.campus_id = s.campus_id
                ORDER BY s.student_lname, s.student_fname""")]}


def audit_entries(db, limit=100):
    return [dict(r) for r in db.execute("""SELECT l.audit_id, l.happened_at, l.action, l.detail,
            actor.email AS actor_email, target.email AS target_email
        FROM audit_log l
        LEFT JOIN accounts actor ON actor.user_id = l.actor_user_id
        LEFT JOIN accounts target ON target.user_id = l.target_user_id
        ORDER BY l.audit_id DESC LIMIT ?""", (limit,))]


def apply_role_records(db, user_id, role, payload):
    """Replace the campus, child or clinic records that go with an account's role."""
    campus_ids, student_ids = [], []
    if role == "attendance_staff":
        campus_ids = id_list(payload, "campus_ids", "schools", "campus", "campus_id", db)
        if not campus_ids:
            raise APIError(400, "Assign attendance staff to at least one school.")
    elif role == "parent":
        student_ids = id_list(payload, "student_ids", "students", "students", "student_id", db)
        if not student_ids:
            raise APIError(400, "Link a parent account to at least one student.")
        marks = ",".join("?" for _ in student_ids)
        campus_ids = [r[0] for r in db.execute(
            f"SELECT DISTINCT campus_id FROM students WHERE student_id IN ({marks})", student_ids)]
    elif role == "doctor":
        clinic = single_line_field(payload, "clinic", "the clinic name", 100)
        license_number = single_line_field(payload, "license_number", "the license number", 50)
        db.execute("""INSERT INTO doctor_profiles (user_id, clinic, license_number) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET clinic = excluded.clinic,
            license_number = excluded.license_number""", (user_id, clinic, license_number))
    db.execute("DELETE FROM campus_user_assoc WHERE user_id = ?", (user_id,))
    db.executemany("INSERT INTO campus_user_assoc (campus_id, user_id, role) VALUES (?, ?, ?)",
                   [(campus_id, user_id, role) for campus_id in campus_ids])
    db.execute("DELETE FROM parent_student_assoc WHERE parent_user_id = ?", (user_id,))
    db.executemany("INSERT INTO parent_student_assoc (parent_user_id, student_id) VALUES (?, ?)",
                   [(user_id, student_id) for student_id in student_ids])


def phone_field(payload):
    phone = payload.get("phone", "")
    if not isinstance(phone, str) or len(phone) > 30:
        raise APIError(400, "Enter a phone number of 30 characters or fewer.")
    return phone.strip()


def create_account(db, actor_id, payload, user_id=None):
    """Create an account with a one-time temporary password.

    user_id attaches the account to an existing person record (used for seeding).
    The caller must hold a write transaction.
    """
    email = normalize_email(payload.get("email"))
    role = payload.get("role")
    if role not in ROLES:
        raise APIError(400, "Choose a valid role.")
    fname = single_line_field(payload, "first_name", "a first name", 60)
    lname = single_line_field(payload, "last_name", "a last name", 60)
    phone = phone_field(payload)
    if db.execute("SELECT 1 FROM accounts WHERE email = ?", (email,)).fetchone():
        raise APIError(409, "An account already uses that email address.")
    if user_id is None:
        # A new person record is always created: matching on email could hand an
        # existing person's records to a different login.
        user_id = db.execute("""INSERT INTO users (user_fname, user_lname, user_email, user_phone)
            VALUES (?, ?, ?, ?)""", (fname, lname, email, phone)).lastrowid
    password = temporary_password()
    db.execute("""INSERT INTO accounts (user_id, email, password_hash, role, created_at)
        VALUES (?, ?, ?, ?, ?)""", (user_id, email, hash_password(password), role, int(time.time())))
    apply_role_records(db, user_id, role, payload)
    audit(db, "account_created", actor_id, user_id, f"role={role}")
    return {"account": get_account(db, user_id), "temporary_password": password}


def active_admin_count(db):
    return db.execute("SELECT count(*) FROM accounts WHERE role = 'admin' AND active = 1").fetchone()[0]


def update_account(db, actor_id, user_id, payload):
    account = get_account(db, user_id)
    role = payload.get("role", account["role"])
    active = payload.get("active", account["active"])
    if role not in ROLES or type(active) is not bool:
        raise APIError(400, "Choose a valid role and account state.")
    if role != account["role"] and not {role, account["role"]} <= STAFF_ROLES:
        raise APIError(400, "Parent and doctor roles cannot be changed. Create a separate account.")
    if user_id == actor_id and (role != account["role"] or not active):
        raise APIError(409, "You cannot disable or change the role of your own account.")
    fname = single_line_field(payload, "first_name", "a first name", 60)
    lname = single_line_field(payload, "last_name", "a last name", 60)
    email = normalize_email(payload.get("email"))
    if db.execute("SELECT 1 FROM accounts WHERE email = ? AND user_id <> ?",
                  (email, user_id)).fetchone():
        raise APIError(409, "An account already uses that email address.")
    db.execute("""UPDATE users SET user_fname = ?, user_lname = ?, user_email = ?, user_phone = ?
        WHERE user_id = ?""", (fname, lname, email, phone_field(payload), user_id))
    db.execute("UPDATE accounts SET email = ?, role = ?, active = ? WHERE user_id = ?",
               (email, role, int(active), user_id))
    apply_role_records(db, user_id, role, payload)
    if active_admin_count(db) == 0:
        raise APIError(409, "At least one active administrator is required.")
    updated = get_account(db, user_id)
    access = ("email", "role", "active", "campus_ids", "student_ids")
    changed = [key for key in access if updated[key] != account[key]]
    if changed:
        # Any change to what an account can reach ends its open sessions.
        if user_id != actor_id:
            revoke_sessions(db, user_id)
        # Codes issued by a parent must not outlive their access to the child.
        if role == "parent":
            db.execute("""UPDATE provider_codes SET revoked_at = ? WHERE parent_user_id = ?
                AND used_at IS NULL AND revoked_at IS NULL AND (? = 0 OR student_id NOT IN
                (SELECT student_id FROM parent_student_assoc WHERE parent_user_id = ?))""",
                (int(time.time()), user_id, int(active), user_id))
    audit(db, "account_updated", actor_id, user_id,
          f"changed={','.join(changed) or 'details'}; role={role}; active={active}")
    return {"account": updated}


def reset_password(db, actor_id, user_id):
    """Issue a new temporary password, which also clears any lockout."""
    get_account(db, user_id)
    if user_id == actor_id:
        raise APIError(409, "Use Change password for your own account.")
    password = temporary_password()
    db.execute("""UPDATE accounts SET password_hash = ?, must_change_password = 1,
        failed_attempts = 0, locked_until = 0 WHERE user_id = ?""", (hash_password(password), user_id))
    revoke_sessions(db, user_id)
    audit(db, "password_reset", actor_id, user_id)
    return {"temporary_password": password}
