-- F9: technical help requests from parents to staff at their child's school.
-- Additive only: safe to run repeatedly against an existing SchoolNote demo DB.
BEGIN;

CREATE TABLE IF NOT EXISTS support_requests (
    request_id INTEGER PRIMARY KEY,
    parent_user_id INTEGER NOT NULL REFERENCES users(user_id),
    campus_id INTEGER NOT NULL REFERENCES campus(campus_id),
    category TEXT NOT NULL CHECK (category IN
        ('sign_in', 'submitting', 'uploading', 'viewing', 'other')),
    subject TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'in_progress', 'resolved')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS support_messages (
    message_id INTEGER PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES support_requests(request_id),
    author_user_id INTEGER NOT NULL REFERENCES users(user_id),
    author_role TEXT NOT NULL CHECK (author_role IN ('parent', 'attendance_staff')),
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_support_requests_campus ON support_requests(campus_id, status);
CREATE INDEX IF NOT EXISTS idx_support_requests_parent ON support_requests(parent_user_id);
CREATE INDEX IF NOT EXISTS idx_support_messages_request ON support_messages(request_id, message_id);

COMMIT;
