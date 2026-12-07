"""Starting the server on a database from before F6 and F9 must keep every record."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import auth
import manage
from seed_demo import initialize_demo

auth.ITERATIONS = 1000  # Hashing cost is irrelevant here and slows the test.

F6_F9_OBJECTS = ("note_versions", "support_requests", "support_messages", "lock_final_note_status")


def make_pre_f6_database(path):
    """Build a database shaped like the team's before F6 and F9: accounts and
    the email queue exist, but withdrawn is not an allowed review status."""
    initialize_demo(path)
    manage.create_demo_accounts(path)
    db = sqlite3.connect(path)
    db.executescript("""
        PRAGMA foreign_keys = OFF;
        BEGIN;
        DROP TRIGGER lock_final_note_document;
        DROP TRIGGER lock_final_note_status;
        DROP TRIGGER withdraw_only_pending;
        DROP TRIGGER note_versions_no_update;
        DROP TRIGGER note_versions_no_delete;
        DROP TABLE note_versions;
        DROP TABLE support_messages;
        DROP TABLE support_requests;
        CREATE TABLE old_metadata (
            note_id INTEGER PRIMARY KEY REFERENCES notes(note_id),
            note_type TEXT NOT NULL CHECK (note_type IN ('parent', 'doctor')),
            review_status TEXT NOT NULL CHECK (review_status IN
                ('accepted', 'pending', 'approved', 'rejected', 'needs_correction')),
            submitted_at TEXT NOT NULL,
            filename TEXT NOT NULL,
            mime_type TEXT NOT NULL);
        INSERT INTO old_metadata SELECT * FROM note_metadata;
        DROP TABLE note_metadata;
        ALTER TABLE old_metadata RENAME TO note_metadata;
        COMMIT;
    """)
    db.close()


class WithdrawnUpgradeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "old.sqlite3"
        make_pre_f6_database(self.path)

    def snapshot(self):
        db = sqlite3.connect(self.path)
        try:
            tables = [row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
            return {table: db.execute(f'SELECT * FROM "{table}" ORDER BY 1').fetchall() for table in tables}
        finally:
            db.close()

    def test_upgrade_keeps_records_and_allows_withdrawn(self):
        db = sqlite3.connect(self.path)
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE note_metadata SET review_status = 'withdrawn' WHERE note_id = 1004")
        db.close()
        before = self.snapshot()
        initialize_demo(self.path)
        after = self.snapshot()
        for table, rows in before.items():
            self.assertEqual(after[table], rows, table)
        db = sqlite3.connect(self.path)
        try:
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
            self.assertTrue(set(F6_F9_OBJECTS).issubset(names))
            db.execute("UPDATE note_metadata SET review_status = 'withdrawn' WHERE note_id = 1004")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            db.close()

    def test_upgrade_runs_once(self):
        initialize_demo(self.path)
        once = self.snapshot()
        initialize_demo(self.path)
        self.assertEqual(self.snapshot(), once)


if __name__ == "__main__":
    unittest.main()
