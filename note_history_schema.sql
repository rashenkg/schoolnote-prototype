-- F6: parents edit or withdraw a pending note, and every earlier version is kept.
-- Additive only: safe to run repeatedly against an existing SchoolNote demo DB.
BEGIN;

-- A copy of the note is saved here before every parent edit or withdrawal,
-- so the original submission and each earlier version stay in the note's history.
CREATE TABLE IF NOT EXISTS note_versions (
    version_id INTEGER PRIMARY KEY,
    note_id INTEGER NOT NULL REFERENCES notes(note_id),
    version_number INTEGER NOT NULL,
    note BLOB NOT NULL,
    note_type TEXT NOT NULL CHECK (note_type IN ('parent', 'doctor')),
    filename TEXT NOT NULL,
    mime_type TEXT NOT NULL CHECK (mime_type IN
        ('text/plain', 'application/pdf', 'image/png', 'image/jpeg')),
    claimed_dates TEXT NOT NULL,
    change_type TEXT NOT NULL CHECK (change_type IN ('edited', 'withdrawn')),
    changed_by INTEGER NOT NULL REFERENCES users(user_id),
    changed_at TEXT NOT NULL,
    UNIQUE (note_id, version_number)
);
CREATE INDEX IF NOT EXISTS idx_note_versions_note ON note_versions(note_id, version_number);

CREATE TRIGGER IF NOT EXISTS note_versions_no_update
BEFORE UPDATE ON note_versions
BEGIN
    SELECT RAISE(ABORT, 'Saved note versions cannot be changed');
END;

CREATE TRIGGER IF NOT EXISTS note_versions_no_delete
BEFORE DELETE ON note_versions
BEGIN
    SELECT RAISE(ABORT, 'Saved note versions cannot be deleted');
END;

-- Once a note has a final decision or was withdrawn, its document is locked.
-- The API only lets parents change pending notes; these triggers are the backstop.
-- Needs Correction is left open so F3 can let senders revise those notes.
CREATE TRIGGER IF NOT EXISTS lock_final_note_document
BEFORE UPDATE OF note ON notes
WHEN (SELECT review_status FROM note_metadata WHERE note_id = OLD.note_id)
     IN ('approved', 'accepted', 'rejected', 'withdrawn')
BEGIN
    SELECT RAISE(ABORT, 'This note is final and cannot be changed');
END;

CREATE TRIGGER IF NOT EXISTS lock_final_note_status
BEFORE UPDATE ON note_metadata
WHEN OLD.review_status IN ('approved', 'accepted', 'rejected', 'withdrawn')
BEGIN
    SELECT RAISE(ABORT, 'This note is final and cannot be changed');
END;

CREATE TRIGGER IF NOT EXISTS withdraw_only_pending
BEFORE UPDATE OF review_status ON note_metadata
WHEN NEW.review_status = 'withdrawn' AND OLD.review_status <> 'pending'
BEGIN
    SELECT RAISE(ABORT, 'Only a pending note can be withdrawn');
END;

COMMIT;
