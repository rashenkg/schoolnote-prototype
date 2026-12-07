CREATE TABLE IF NOT EXISTS note_resubmissions (
    correction_review_id INTEGER PRIMARY KEY REFERENCES note_review_history(review_id),
    note_id INTEGER NOT NULL,
    version_number INTEGER NOT NULL,
    FOREIGN KEY (note_id, version_number) REFERENCES note_versions(note_id, version_number),
    UNIQUE (note_id, version_number)
);
