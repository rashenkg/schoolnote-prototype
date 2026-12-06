"""Tests for verifying the database in data/db.sqlite3 and server connection."""
import sqlite3
import unittest
from pathlib import Path

from seed_demo import ROOT, DEMO_FILENAME, initialize_demo
from server import connect, PortalServer


class DatabaseIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The local database is not committed, so create it on a fresh checkout.
        initialize_demo(ROOT / "data" / DEMO_FILENAME)

    def setUp(self):
        self.db_path = ROOT / "data" / DEMO_FILENAME

    def test_database_file_exists(self):
        self.assertTrue(self.db_path.is_file(), f"Database file not found at {self.db_path}")

    def test_database_schema_and_tables(self):
        with connect(self.db_path) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            expected_tables = {
                "campus", "users", "campus_user_assoc", "students",
                "parent_student_assoc", "absences", "notes", "note_metadata",
                "note_review_history", "absence_note_assoc", "note_claimed_dates",
                "schoolnote_demo_marker", "accounts", "auth_sessions", "audit_log",
                "doctor_profiles", "provider_codes", "note_provider",
            }
            self.assertTrue(expected_tables.issubset(tables), f"Missing tables: {expected_tables - tables}")

    def test_foreign_keys_valid(self):
        with connect(self.db_path) as db:
            violations = db.execute("PRAGMA foreign_key_check").fetchall()
            self.assertEqual(violations, [], f"Foreign key violations found: {violations}")

    def test_initial_seed_records(self):
        with connect(self.db_path) as db:
            campus_count = db.execute("SELECT count(*) FROM campus").fetchone()[0]
            users_count = db.execute("SELECT count(*) FROM users").fetchone()[0]
            students_count = db.execute("SELECT count(*) FROM students").fetchone()[0]
            absences_count = db.execute("SELECT count(*) FROM absences").fetchone()[0]
            notes_count = db.execute("SELECT count(*) FROM notes").fetchone()[0]

            self.assertGreaterEqual(campus_count, 2)
            self.assertGreaterEqual(users_count, 3)
            self.assertGreaterEqual(students_count, 4)
            self.assertGreaterEqual(absences_count, 11)
            self.assertGreaterEqual(notes_count, 7)

    def test_initialize_demo_is_idempotent(self):
        # Calling initialize_demo again on data/db.sqlite3 must be a no-op because marker exists
        with connect(self.db_path) as db:
            notes_before = db.execute("SELECT count(*) FROM notes").fetchone()[0]
        initialize_demo(self.db_path)
        with connect(self.db_path) as db:
            notes_after = db.execute("SELECT count(*) FROM notes").fetchone()[0]
        self.assertEqual(notes_before, notes_after)

    def test_server_defaults_to_data_db(self):
        server = PortalServer(("127.0.0.1", 0), self.db_path)
        self.assertEqual(server.db_path.resolve(), (ROOT / "data" / "db.sqlite3").resolve())
        server.server_close()


if __name__ == "__main__":
    unittest.main()
