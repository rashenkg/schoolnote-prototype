"""Password authentication, server-side sessions and the audit trail."""
import hashlib
import hmac
import re
import secrets
import time

from common import APIError, connect

ITERATIONS = 600_000
MIN_PASSWORD = 12
MAX_PASSWORD = 128
MAX_FAILED_ATTEMPTS = 5
LOCK_SECONDS = 15 * 60
SESSION_SECONDS = 8 * 60 * 60
IDLE_SECONDS = 30 * 60
COOKIE = "schoolnote_session"
EMAIL_PATTERN = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(\.[a-z0-9-]+)+")
# One message for every failure, so sign-in never reveals which accounts exist.
LOGIN_FAILED = ("The email or password is incorrect, or the account is unavailable. "
                "After several failed attempts, wait 15 minutes.")
_dummy_hashes = {}


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        _, iterations, salt, expected = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, UnicodeError):
        return False


def dummy_hash():
    """Spend the same time on unknown emails as on real ones."""
    if ITERATIONS not in _dummy_hashes:
        _dummy_hashes[ITERATIONS] = hash_password(secrets.token_urlsafe(16))
    return _dummy_hashes[ITERATIONS]


def temporary_password():
    return secrets.token_urlsafe(12)


def normalize_email(value):
    if not isinstance(value, str):
        raise APIError(400, "Enter a valid email address.")
    email = value.strip().lower()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise APIError(400, "Enter a valid email address.")
    return email


def check_password_policy(password, email):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise APIError(400, f"Use a password of at least {MIN_PASSWORD} characters.")
    if len(password) > MAX_PASSWORD:
        raise APIError(400, f"Use a password of {MAX_PASSWORD} characters or fewer.")
    if len(set(password)) < 5:
        raise APIError(400, "Use a less repetitive password.")
    local = email.split("@")[0]
    lowered = password.lower()
    if (len(local) >= 4 and local in lowered) or "password" in lowered or "schoolnote" in lowered:
        raise APIError(400, "Do not base the password on your email, 'password' or 'schoolnote'.")


def audit(db, action, actor=None, target=None, detail=""):
    db.execute("""INSERT INTO audit_log (happened_at, actor_user_id, action, target_user_id, detail)
        VALUES (?, ?, ?, ?, ?)""", (int(time.time()), actor, action, target, detail[:300]))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db, user_id):
    token, csrf, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), int(time.time())
    db.execute("DELETE FROM auth_sessions WHERE created_at <= ? OR last_seen_at <= ?",
               (now - SESSION_SECONDS, now - IDLE_SECONDS))
    db.execute("""INSERT INTO auth_sessions (token_hash, user_id, csrf_token, created_at, last_seen_at)
        VALUES (?, ?, ?, ?, ?)""", (token_hash(token), user_id, csrf, now, now))
    return token


def revoke_sessions(db, user_id, keep_hash=""):
    db.execute("DELETE FROM auth_sessions WHERE user_id = ? AND token_hash <> ?", (user_id, keep_hash))


def end_session(db, token):
    db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash(token),))


def load_session(db, token):
    """Return the signed-in account for a token, or None. Checks expiry every time."""
    if not token:
        return None
    now = int(time.time())
    row = db.execute("""SELECT s.token_hash, s.csrf_token, s.last_seen_at, a.user_id, a.email,
            a.role, a.must_change_password, u.user_fname, u.user_lname
        FROM auth_sessions s
        JOIN accounts a ON a.user_id = s.user_id
        JOIN users u ON u.user_id = a.user_id
        WHERE s.token_hash = ? AND a.active = 1 AND s.created_at > ? AND s.last_seen_at > ?""",
        (token_hash(token), now - SESSION_SECONDS, now - IDLE_SECONDS)).fetchone()
    if row is None:
        return None
    # Write at most once a minute to avoid a database write on every request.
    if now - row["last_seen_at"] >= 60:
        db.execute("UPDATE auth_sessions SET last_seen_at = ? WHERE token_hash = ?",
                   (now, row["token_hash"]))
        db.commit()
    return dict(row)


def login(db_path, email, password):
    """Verify a password and open a session. Returns the session token."""
    if not isinstance(email, str) or not isinstance(password, str) or len(password) > MAX_PASSWORD:
        raise APIError(401, LOGIN_FAILED)
    email = email.strip().lower()
    now = int(time.time())
    # The attempt is counted and committed BEFORE the slow hash check, so
    # parallel guesses cannot all slip in under the limit.
    with connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        account = db.execute("SELECT * FROM accounts WHERE email = ?", (email,)).fetchone()
        usable = account is not None and account["active"] and account["locked_until"] <= now
        if usable:
            attempts = account["failed_attempts"] + 1
            if attempts >= MAX_FAILED_ATTEMPTS:
                db.execute("UPDATE accounts SET failed_attempts = 0, locked_until = ? WHERE user_id = ?",
                           (now + LOCK_SECONDS, account["user_id"]))
            else:
                db.execute("UPDATE accounts SET failed_attempts = ? WHERE user_id = ?",
                           (attempts, account["user_id"]))
    matches = verify_password(password, account["password_hash"] if usable else dummy_hash())
    with connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        # Re-read: an administrator may have disabled or reset it while we hashed.
        current = usable and matches and db.execute(
            "SELECT 1 FROM accounts WHERE user_id = ? AND active = 1 AND password_hash = ?",
            (account["user_id"], account["password_hash"])).fetchone()
        if current:
            db.execute("""UPDATE accounts SET failed_attempts = 0, locked_until = 0, last_login_at = ?
                WHERE user_id = ?""", (now, account["user_id"]))
            audit(db, "login", account["user_id"])
            return create_session(db, account["user_id"])
        audit(db, "login_failed", target=account["user_id"] if account else None)
    raise APIError(401, LOGIN_FAILED)


def change_password(db, session, payload):
    current, new = payload.get("current_password"), payload.get("new_password")
    stored = db.execute("SELECT password_hash FROM accounts WHERE user_id = ?",
                        (session["user_id"],)).fetchone()[0]
    if not isinstance(current, str) or len(current) > MAX_PASSWORD or not verify_password(current, stored):
        raise APIError(400, "The current password is incorrect.")
    check_password_policy(new, session["email"])
    if new == current:
        raise APIError(400, "Choose a password different from the current one.")
    db.execute("""UPDATE accounts SET password_hash = ?, must_change_password = 0 WHERE user_id = ?""",
               (hash_password(new), session["user_id"]))
    if not db.execute("SELECT 1 FROM auth_sessions WHERE token_hash = ?",
                      (session["token_hash"],)).fetchone():
        # An administrator reset or disabled the account meanwhile; undo.
        raise APIError(401, "Sign in to continue.")
    revoke_sessions(db, session["user_id"])
    audit(db, "password_changed", session["user_id"], session["user_id"])
    # A fresh token replaces the one used to make this change.
    return create_session(db, session["user_id"])
