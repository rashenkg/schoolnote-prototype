-- Accounts, sessions, audit trail and provider submissions.
-- Additive only: safe to run repeatedly against an existing SchoolNote demo DB.
CREATE TABLE IF NOT EXISTS accounts (
    user_id INTEGER PRIMARY KEY REFERENCES users(user_id),
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'attendance_staff', 'parent', 'doctor')),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    must_change_password INTEGER NOT NULL DEFAULT 1 CHECK (must_change_password IN (0, 1)),
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    last_login_at INTEGER
);

-- Only a hash of each session token is stored, so a copied database cannot be
-- replayed as a signed-in browser.
CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES accounts(user_id),
    csrf_token TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    last_seen_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id INTEGER PRIMARY KEY,
    happened_at INTEGER NOT NULL,
    actor_user_id INTEGER REFERENCES users(user_id),
    action TEXT NOT NULL,
    target_user_id INTEGER REFERENCES users(user_id),
    detail TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS doctor_profiles (
    user_id INTEGER PRIMARY KEY REFERENCES accounts(user_id),
    clinic TEXT NOT NULL,
    license_number TEXT NOT NULL
);

-- A parent's one-time permission for a provider to submit a note for one child.
CREATE TABLE IF NOT EXISTS provider_codes (
    code_id INTEGER PRIMARY KEY,
    code_hash TEXT NOT NULL UNIQUE,
    student_id INTEGER NOT NULL REFERENCES students(student_id),
    parent_user_id INTEGER NOT NULL REFERENCES users(user_id),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    used_at INTEGER,
    revoked_at INTEGER
);

-- Snapshot of the provider at submission time; later profile edits do not rewrite it.
CREATE TABLE IF NOT EXISTS note_provider (
    note_id INTEGER PRIMARY KEY REFERENCES notes(note_id),
    doctor_user_id INTEGER NOT NULL REFERENCES users(user_id),
    code_id INTEGER NOT NULL UNIQUE REFERENCES provider_codes(code_id),
    provider_name TEXT NOT NULL,
    clinic TEXT NOT NULL,
    license_number TEXT NOT NULL
);
