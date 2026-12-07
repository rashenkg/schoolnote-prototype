"""Fictional data for the standalone Tasks 4 and 5 demo. Never use a team's DB."""
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEMO_FILENAME = "db.sqlite3"
PROJECT_SCAFFOLD_TABLES = {"campus", "campus_user_assoc", "notes", "users"}


# F6 adds the 'withdrawn' review status. SQLite cannot change a CHECK constraint
# in place, so an older note_metadata table is rebuilt with every row copied.
REBUILD_NOTE_METADATA = """
BEGIN;
DROP TRIGGER IF EXISTS lock_final_note_document;
CREATE TABLE note_metadata_rebuilt (
    note_id INTEGER PRIMARY KEY REFERENCES notes(note_id),
    note_type TEXT NOT NULL CHECK (note_type IN ('parent', 'doctor')),
    review_status TEXT NOT NULL CHECK (review_status IN
        ('accepted', 'pending', 'approved', 'rejected', 'needs_correction', 'withdrawn')),
    submitted_at TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime_type TEXT NOT NULL CHECK (mime_type IN
        ('text/plain', 'application/pdf', 'image/png', 'image/jpeg'))
);
INSERT INTO note_metadata_rebuilt (note_id, note_type, review_status, submitted_at, filename, mime_type)
    SELECT note_id, note_type, review_status, submitted_at, filename, mime_type FROM note_metadata;
DROP TABLE note_metadata;
ALTER TABLE note_metadata_rebuilt RENAME TO note_metadata;
COMMIT;
"""


def allow_withdrawn_status(db):
    """Let an older demo database store withdrawn notes (F6), keeping every record.

    Runs in one transaction, so a failure leaves the database unchanged. Later
    starts see the new constraint and skip it.
    """
    table_sql = db.execute("""SELECT sql FROM sqlite_master
        WHERE type = 'table' AND name = 'note_metadata'""").fetchone()[0]
    if "'withdrawn'" in table_sql:
        return
    db.commit()
    db.execute("PRAGMA foreign_keys = OFF")
    try:
        db.executescript(REBUILD_NOTE_METADATA)
    except sqlite3.Error:
        db.rollback()
        raise
    finally:
        db.execute("PRAGMA foreign_keys = ON")
    problems = db.execute("PRAGMA foreign_key_check").fetchall()
    if problems:
        raise ValueError(f"Database upgrade found broken references: {problems[:5]}")


def apply_extension_tables(db):
    """Add account, notification, note history (F6) and help request (F9) tables
    while preserving existing demo records."""
    allow_withdrawn_status(db)
    for filename in ("auth_schema.sql", "notification_schema.sql",
                     "note_history_schema.sql", "support_schema.sql", "correction_schema.sql"):
        db.executescript((ROOT / filename).read_text(encoding="utf-8"))
    # Keep the original receipt constraint and add one receipt per correction.
    # Change the column and indexes together without touching existing queue rows.
    with db:
        db.execute("BEGIN IMMEDIATE")
        columns = {row[1] for row in db.execute("PRAGMA table_info(note_notifications)")}
        if "resubmission_review_id" not in columns:
            db.execute("""ALTER TABLE note_notifications ADD COLUMN resubmission_review_id
                INTEGER REFERENCES note_resubmissions(correction_review_id)""")
            db.execute("DROP INDEX one_receipt_per_note")
            db.execute("""CREATE UNIQUE INDEX one_receipt_per_note ON note_notifications(note_id)
                WHERE review_id IS NULL AND resubmission_review_id IS NULL""")
            db.execute("""CREATE UNIQUE INDEX one_receipt_per_resubmission
                ON note_notifications(resubmission_review_id) WHERE resubmission_review_id IS NOT NULL""")


def initialize_demo(path):
    """Initialize a new DB or rebuild the exact empty project scaffold.

    The original four-table scaffold has no records and its user foreign keys
    target a non-existent singular user table. It is safe to replace only
    when those four are the complete user-table set and every one is empty.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if tables:
            if "schoolnote_demo_marker" in tables and db.execute(
                    "SELECT version FROM schoolnote_demo_marker").fetchone() == (1,):
                apply_extension_tables(db)
                return
            counts = {table: db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
                      for table in tables}
            if tables != PROJECT_SCAFFOLD_TABLES or any(counts.values()):
                raise ValueError(
                    "Refusing to initialize a non-empty or unrecognized database. "
                    "Use a new demo file or a copy of the empty four-table project scaffold.")
            db.execute("PRAGMA foreign_keys = OFF")
            for table in ("notes", "campus_user_assoc", "campus", "users"):
                db.execute(f'DROP TABLE "{table}"')
            db.commit()
        db.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
        # Marker and seed records commit together, so an interrupted seed is not
        # mistaken for a complete demo the next time the program starts.
        db.execute("BEGIN")
        db.execute("CREATE TABLE schoolnote_demo_marker (version INTEGER NOT NULL)")
        db.execute("INSERT INTO schoolnote_demo_marker VALUES (1)")
        db.executemany("INSERT INTO campus VALUES (?, ?)", [
            (1, "Maple Grove School"), (2, "Riverbend School")])
        db.executemany("INSERT INTO users VALUES (?, ?, ?, ?, ?)", [
            (1, "Maria", "Bennett", "maria@example.test", "000-000-0000"),
            (2, "Daniel", "Reed", "daniel@example.test", "000-000-0000"),
            (3, "Casey", "Morgan", "casey.staff@example.test", "000-000-0000")])
        db.executemany("INSERT INTO campus_user_assoc VALUES (?, ?, ?)", [
            (1, 1, "parent"), (2, 2, "parent"), (1, 3, "attendance_staff")])
        db.executemany("INSERT INTO students VALUES (?, ?, ?, ?, ?)", [
            (101, 1, "Noah", "Bennett", "8"),
            (102, 1, "Emma", "Bennett", "5"),
            (103, 1, "Lily", "Bennett", "2"),
            (201, 2, "Lucas", "Reed", "7")])
        db.executemany("INSERT INTO parent_student_assoc VALUES (?, ?)", [
            (1, 101), (1, 102), (1, 103), (2, 201)])
        db.executemany("INSERT INTO absences VALUES (?, ?, ?, ?)", [
            (1, 101, "2026-10-22", "pending"),
            (2, 101, "2026-10-08", "excused"),
            (3, 101, "2026-10-07", "excused"),
            (4, 101, "2026-09-28", "unexcused"),
            (5, 101, "2026-09-14", "excused"),
            (6, 102, "2026-10-26", "pending"),
            (7, 102, "2026-10-19", "excused"),
            (8, 102, "2026-10-13", "unexcused"),
            (9, 102, "2026-09-30", "unexcused"),
            (10, 201, "2026-10-21", "excused"),
            (11, 201, "2026-10-12", "unexcused")])
        records = [
            (1001, 1, 1, "doctor", "pending", "2026-10-23", "Noah Bennett", "October 22"),
            (1002, 1, 1, "parent", "approved", "2026-10-09", "Noah Bennett", "October 7–8"),
            (1003, 1, 1, "doctor", "approved", "2026-09-15", "Noah Bennett", "September 14"),
            (1004, 1, 1, "parent", "pending", "2026-10-27", "Emma Bennett", "October 26"),
            (1005, 1, 1, "doctor", "approved", "2026-10-20", "Emma Bennett", "October 19"),
            (1006, 1, 1, "parent", "rejected", "2026-10-14", "Emma Bennett", "October 13"),
            (2001, 2, 2, "parent", "approved", "2026-10-22", "Lucas Reed", "October 21"),
        ]
        for note_id, parent, campus, kind, status, submitted, child, days in records:
            content = (
                "CLASSROOM DEMO — FICTIONAL SAMPLE\n"
                "Not a medical document or a valid school excuse.\n\n"
                f"Student: {child}\nAbsence date(s): {days}, 2026\n"
                f"Category: {kind.title()} note\n\n"
                "This sample represents a document previously submitted to the school.\n"
                "Its purpose is to demonstrate the parent portal's document viewer.\n"
                "No medical details, real signatures, or real student records are included.\n"
            ).encode("utf-8")
            db.execute("INSERT INTO notes VALUES (?, ?, ?, ?)",
                       (note_id, parent, campus, content))
            db.execute("INSERT INTO note_metadata VALUES (?, ?, ?, ?, ?, ?)",
                       (note_id, kind, status, submitted, f"sample_note_{note_id}.txt", "text/plain"))
        db.executemany("INSERT INTO absence_note_assoc VALUES (?, ?)", [
            (1, 1001), (2, 1002), (3, 1002), (5, 1003),
            (6, 1004), (7, 1005), (8, 1006), (10, 2001)])
        # One deliberately mismatched date lets staff demonstrate comparison
        # with the attendance ledger without altering that ledger.
        db.executemany("INSERT INTO note_claimed_dates VALUES (?, ?)", [
            (1001, "2026-10-22"), (1001, "2026-10-23"),
            (1002, "2026-10-07"), (1002, "2026-10-08"),
            (1003, "2026-09-14"), (1004, "2026-10-26"),
            (1005, "2026-10-19"), (1006, "2026-10-13"),
            (2001, "2026-10-21")])
        db.commit()
        apply_extension_tables(db)
    finally:
        db.close()
