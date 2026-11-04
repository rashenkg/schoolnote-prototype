"""Fictional data for the standalone Task 4 demo. Never run on a team's DB."""
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEMO_FILENAME = "task4_demo.sqlite3"


def initialize_demo(path):
    """Initialize only a new, empty DB; reject existing unrelated databases."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys = ON")
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if tables:
            if "task4_demo_marker" not in tables or db.execute(
                    "SELECT version FROM task4_demo_marker").fetchone() != (1,):
                raise ValueError("This is not a Task 4 demo database. Use a new empty file.")
            return
        db.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
        # Marker and seed records commit together, so an interrupted seed is not
        # mistaken for a complete demo the next time the program starts.
        db.execute("BEGIN")
        db.execute("CREATE TABLE task4_demo_marker (version INTEGER NOT NULL)")
        db.execute("INSERT INTO task4_demo_marker VALUES (1)")
        db.executemany("INSERT INTO campus VALUES (?, ?)", [
            (1, "Maple Grove School"), (2, "Riverbend School")])
        db.executemany("INSERT INTO users VALUES (?, ?, ?, ?, ?)", [
            (1, "Maria", "Bennett", "maria@example.test", "000-000-0000"),
            (2, "Daniel", "Reed", "daniel@example.test", "000-000-0000")])
        db.executemany("INSERT INTO campus_user_assoc VALUES (?, ?, ?)", [
            (1, 1, "parent"), (2, 2, "parent")])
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
            (1002, 1, 1, "parent", "accepted", "2026-10-09", "Noah Bennett", "October 7–8"),
            (1003, 1, 1, "doctor", "accepted", "2026-09-15", "Noah Bennett", "September 14"),
            (1004, 1, 1, "parent", "pending", "2026-10-27", "Emma Bennett", "October 26"),
            (1005, 1, 1, "doctor", "accepted", "2026-10-20", "Emma Bennett", "October 19"),
            (1006, 1, 1, "parent", "rejected", "2026-10-14", "Emma Bennett", "October 13"),
            (2001, 2, 2, "parent", "accepted", "2026-10-22", "Lucas Reed", "October 21"),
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
