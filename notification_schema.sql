-- Add the delivery queue to a new or existing SchoolNote demo database.
BEGIN;

CREATE TABLE IF NOT EXISTS note_notifications (
    notification_id INTEGER PRIMARY KEY,
    message_key TEXT NOT NULL UNIQUE DEFAULT (lower(hex(randomblob(16)))),
    note_id INTEGER NOT NULL REFERENCES notes(note_id),
    review_id INTEGER UNIQUE REFERENCES note_review_history(review_id),
    created_at INTEGER NOT NULL DEFAULT (CAST(strftime('%s', 'now') AS INTEGER)),
    deliver_after INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    claim_token TEXT,
    delivery_channel TEXT CHECK (delivery_channel IN ('capture', 'smtp')),
    delivered_to TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS one_receipt_per_note
    ON note_notifications(note_id) WHERE review_id IS NULL;
CREATE INDEX IF NOT EXISTS pending_note_notifications
    ON note_notifications(deliver_after, notification_id) WHERE delivery_channel IS NULL;

COMMIT;
