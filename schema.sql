-- Standalone classroom DEMO schema. This is NOT a migration for the team's DB.
-- Existing campus/users/notes names are preserved. Foreign keys target users.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS campus (
    campus_id INTEGER PRIMARY KEY,
    campus_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    user_fname TEXT NOT NULL,
    user_lname TEXT NOT NULL,
    user_email TEXT NOT NULL,
    user_phone TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS campus_user_assoc (
    campus_id INTEGER NOT NULL REFERENCES campus(campus_id),
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    role TEXT NOT NULL,
    PRIMARY KEY (campus_id, user_id)
);

CREATE TABLE IF NOT EXISTS notes (
    note_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    campus_id INTEGER NOT NULL REFERENCES campus(campus_id),
    note BLOB NOT NULL
);

-- Shared relationships for the Task 4 parent and Task 5 school views.
CREATE TABLE IF NOT EXISTS students (
    student_id INTEGER PRIMARY KEY,
    campus_id INTEGER NOT NULL REFERENCES campus(campus_id),
    student_fname TEXT NOT NULL,
    student_lname TEXT NOT NULL,
    grade TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS parent_student_assoc (
    parent_user_id INTEGER NOT NULL REFERENCES users(user_id),
    student_id INTEGER NOT NULL REFERENCES students(student_id),
    PRIMARY KEY (parent_user_id, student_id)
);

CREATE TABLE IF NOT EXISTS absences (
    absence_id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES students(student_id),
    absence_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('excused', 'pending', 'unexcused')),
    UNIQUE (student_id, absence_date)
);

CREATE TABLE IF NOT EXISTS note_metadata (
    note_id INTEGER PRIMARY KEY REFERENCES notes(note_id),
    note_type TEXT NOT NULL CHECK (note_type IN ('parent', 'doctor')),
    review_status TEXT NOT NULL CHECK (review_status IN
        ('accepted', 'pending', 'approved', 'rejected', 'needs_correction', 'withdrawn')),
    submitted_at TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime_type TEXT NOT NULL CHECK (mime_type IN
        ('text/plain', 'application/pdf', 'image/png', 'image/jpeg'))
);

-- Task 5 review events preserve each decision and its staff comment.
CREATE TABLE IF NOT EXISTS note_review_history (
    review_id INTEGER PRIMARY KEY,
    note_id INTEGER NOT NULL REFERENCES notes(note_id),
    reviewer_user_id INTEGER NOT NULL REFERENCES users(user_id),
    review_status TEXT NOT NULL CHECK (review_status IN
        ('pending', 'approved', 'rejected', 'needs_correction')),
    comment TEXT NOT NULL,
    reviewed_at TEXT NOT NULL
);

-- A single note may explain more than one absence date for ONE student.
CREATE TABLE IF NOT EXISTS absence_note_assoc (
    absence_id INTEGER NOT NULL REFERENCES absences(absence_id),
    note_id INTEGER NOT NULL REFERENCES notes(note_id),
    PRIMARY KEY (absence_id, note_id)
);

-- Dates written on a submitted note are kept separate from school attendance.
CREATE TABLE IF NOT EXISTS note_claimed_dates (
    note_id INTEGER NOT NULL REFERENCES notes(note_id),
    claimed_date TEXT NOT NULL,
    PRIMARY KEY (note_id, claimed_date)
);

-- Prevent an association from attaching a file to a different campus/student.
CREATE TRIGGER IF NOT EXISTS validate_note_student_insert
BEFORE INSERT ON absence_note_assoc
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM absences a
        JOIN students s ON s.student_id = a.student_id
        JOIN notes n ON n.note_id = NEW.note_id
        WHERE a.absence_id = NEW.absence_id AND n.campus_id = s.campus_id
    ) THEN RAISE(ABORT, 'Note and absence must belong to the same campus') END;
    SELECT CASE WHEN EXISTS (
        SELECT 1 FROM absence_note_assoc link
        JOIN absences old_absence ON old_absence.absence_id = link.absence_id
        JOIN absences new_absence ON new_absence.absence_id = NEW.absence_id
        WHERE link.note_id = NEW.note_id
          AND old_absence.student_id <> new_absence.student_id
    ) THEN RAISE(ABORT, 'A note may cover only one student') END;
END;

CREATE TRIGGER IF NOT EXISTS validate_note_student_update
BEFORE UPDATE ON absence_note_assoc
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM absences a
        JOIN students s ON s.student_id = a.student_id
        JOIN notes n ON n.note_id = NEW.note_id
        WHERE a.absence_id = NEW.absence_id AND n.campus_id = s.campus_id
    ) THEN RAISE(ABORT, 'Note and absence must belong to the same campus') END;
    SELECT CASE WHEN EXISTS (
        SELECT 1 FROM absence_note_assoc link
        JOIN absences old_absence ON old_absence.absence_id = link.absence_id
        JOIN absences new_absence ON new_absence.absence_id = NEW.absence_id
        WHERE link.note_id = NEW.note_id
          AND (link.absence_id <> OLD.absence_id OR link.note_id <> OLD.note_id)
          AND old_absence.student_id <> new_absence.student_id
    ) THEN RAISE(ABORT, 'A note may cover only one student') END;
END;

CREATE INDEX IF NOT EXISTS idx_absences_student_date ON absences(student_id, absence_date);
CREATE INDEX IF NOT EXISTS idx_absence_notes_note ON absence_note_assoc(note_id);
CREATE INDEX IF NOT EXISTS idx_note_review_history_note ON note_review_history(note_id, review_id);
CREATE INDEX IF NOT EXISTS idx_note_claimed_dates_date ON note_claimed_dates(claimed_date);
