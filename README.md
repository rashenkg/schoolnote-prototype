# SchoolNote — Parent and Attendance Staff Portal

Prepared for CSC430. This is a runnable **standalone classroom prototype** for Task 2 (note submission by template or scan), Task 4 (parent absence and note views) and Task 5 (attendance staff school view and note review). It is not integrated with the team's production application. All records are fictional.

## Run

Python 3.9+; standard library only. This Task 5 walkthrough ran on Python 3.9.6; the earlier Task 4 checks used Python 3.12.

```bash
python3 server.py
```

Open http://127.0.0.1:8000. For another local port: `python3 server.py --port 8001`.

Choose Parent or Attendance staff in the demo account selector. Use Maria Bennett or Daniel Reed for the parent view, or Casey Morgan for the school view. Stop with Ctrl+C. Data is generated in `data/schoolnote_demo.sqlite3`; the server never opens an arbitrary team database.

To exercise the project database scaffold without changing the tracked file, copy it and point the server at the copy:

```bash
cp data/db.sqlite3 data/schoolnote-local.sqlite3
python3 server.py --db data/schoolnote-local.sqlite3
```

The initializer accepts a new empty database or this exact empty four-table scaffold. It rebuilds only the copy because the original scaffold's user foreign keys target a missing singular `user` table. Non-empty or unrecognized databases are refused.

## Task 2 note submission

Sign in as a demo parent and open **Submit a note**, or select **Submit note** on an absence that has no note. A parent chooses a linked child, a parent or doctor note, and the first and last day missed, then does one of the following:

- **Fill in a template.** The server generates a `text/plain` note from the reason and signer name. A doctor note also needs a clinic name.
- **Upload a scan.** Attach a PDF, PNG, or JPEG of up to 5 MB. The file type is detected from its first bytes. Dates are entered by hand because there is no text recognition.

Each submission is saved in one transaction with `review_status` set to `pending`:

| Table | What is stored |
| --- | --- |
| `notes` | The document BLOB, the submitting parent as `user_id`, and the student's campus |
| `note_metadata` | Note type, review status, submission date, filename, and detected MIME type |
| `note_claimed_dates` | Every weekday in the entered range |
| `absence_note_assoc` | One link for each claimed date that has a school absence record |

Rules to confirm with the team:

- **At least one claimed date must match a school absence, or the note is refused with a 409.** Every note view reaches notes through a linked absence, so an unlinked note would be invisible. Submission never creates or changes attendance records. Other claimed dates are kept and appear as mismatches in the staff comparison.
- **Doctor notes are entered by the parent.** There are no doctor accounts yet, so a generated doctor note states that the provider's identity has not been verified.
- **Weekends are left out of claimed dates**, and one note can span at most 31 calendar days.

Not included in this release: doctor accounts, correction resubmission and note versions, text recognition, and phone camera capture. The server listens only on `127.0.0.1`, so a phone cannot reach it.

## Task 4 acceptance criteria

| Requirement | Implementation |
| --- | --- |
| View children associated with parent | Child cards and dropdown, server-side relationship lookup |
| View absences | One row per student/day, school-assigned status |
| View submitted notes | Distinct documents, review status, covered dates, preview/download |
| Search by student and date | Literal name search, child selector, inclusive absence-date interval |
| View only linked children | Parent filtering on all record, detail and binary-file endpoints |
| Handle edge cases | Empty student, no matching records, missing document, rejected note, invalid dates, multi-day note |

### Status semantics

Absence `status`: `excused`, `pending`, `unexcused`. Note `review_status`: `pending`, `approved`, `rejected`, `needs_correction`; the legacy value `accepted` is read as Approved for compatibility. A note review decision does not change attendance status. “Missing notes” means absence rows without a linked document; it is not a total of unexcused absences.

Counts always refer to **absence days matching the active filters**. The notes table counts distinct documents linked to those matching days. A note detail displays all covered days for that student, even if only one day matched the search. The notes table's “Absence dates” column shows matching covered dates; open the note to see its complete date range.

## Database contract to agree with Allen

The plan's foreign keys use `REFERENCES user(user_id)` but the table is named `users`. They must target the actual table name. SQLite foreign-key enforcement must be enabled on **every connection**.

The initial four tables cannot determine whose child a student is or which day a note covers. `schema.sql` supplies a fresh demonstration schema preserving their names and original fields, plus these proposed relationships:

| Relation | Purpose |
| --- | --- |
| `students` | Child identity, grade and campus |
| `parent_student_assoc` | Authorized parent-to-child relationship (supports multiple guardians) |
| `absences` | One record per student/date and school attendance status |
| `note_metadata` | Type, review, submission date, filename and MIME type for the stored BLOB |
| `absence_note_assoc` | Links documents to school absence records; supports one note covering multiple days |
| `note_claimed_dates` | Stores dates written on a note separately from school attendance records |
| `note_review_history` | Preserves attendance staff decisions, comments, and timestamps |

`notes.user_id` is interpreted here as the submitting user, not the student. Document authorization follows the associated student and their parent relationships. Confirm this interpretation with the team before integration.

**This schema is not a migration for a populated team database.** `CREATE TABLE IF NOT EXISTS` does not repair existing foreign keys or add columns. Agree on the final model and write an explicit migration after inspecting the existing schema. The demo initializer refuses to change any non-empty or unrecognized database.

Notes are constrained to one student and that student's campus when inserting/updating a document association. The demo has no mutation API for student/campus records. The team's write services must preserve these invariants, validate ISO dates and enforce who may upload a document; those services are outside Task 4.

## HTTP contract

The vanilla JavaScript frontend uses relative same-origin URLs and no frontend framework. It can be mounted in the team's web application, with equivalent backend endpoints. If the team is using a desktop application or a different stack, treat this as a reference implementation and adapt its behavior and data contract.

| Method and route | Response / behavior |
| --- | --- |
| `GET /api/session` | `{parent, staff, demo_accounts, demo_staff_accounts, demo}`; fictional accounts only |
| `POST /api/demo/login` | Demo-only JSON `{user_id: 1, role: "parent"}` or `{user_id: 3, role: "attendance_staff"}`; sets a signed local cookie |
| `POST /api/logout` | Clears the local session |
| `GET /api/children` | `{children: [...]}` for active parent |
| `GET /api/absences` | `{absences: [...]}` with linked note summaries |
| `GET /api/notes` | `{notes: [...]}`; one object per document |
| `POST /api/notes` | Parent submission. Returns 201 with `{note: {note_id, claimed_dates, linked_dates, unmatched_dates, ...}}` |
| `GET /api/notes/{id}` | `{note: {...}}`; authorized metadata and optional text preview |
| `GET /api/notes/{id}/file` | Authorized BLOB as attachment |
| `GET /api/notes/{id}/file?view=1` | Authorized inline document response |
| `GET /api/staff/overview` | All students and matching absence records for the signed-in demo staff member's campus |
| `GET /api/staff/notes/{id}` | Campus-authorized note, claimed dates, linked school records, and review history |
| `GET /api/staff/notes/{id}/file` | Campus-authorized attachment download or inline preview |
| `POST /api/staff/notes/{id}/review` | Demo-only review decision (`approved`, `rejected`, or `needs_correction`) with a required comment |

`POST /api/notes` takes JSON with `method` (`template` or `scan`), `student_id`, `note_type` (`parent` or `doctor`), `start_date`, and `end_date`. Templates add `signer`, `reason`, and, for doctor notes, `clinic`. Scans add `filename` and base64 `file_data`. Invalid input returns 400, a missing session 401, a child not linked to the parent 404, dates with no school absence 409, and a file or request that is too large 413.

Record-list filters: optional `student_id`, `q`, `start_date`, `end_date`, `status`. Both dates use `YYYY-MM-DD` and inclusively filter the **absence date**, not the submission timestamp. Empty dates mean no bound. `q` is literal case-insensitive student-name search. Unknown/out-of-family child IDs return 404. Invalid filters return 400. Missing/invalid session returns 401. Unknown/out-of-family documents return 404 on both detail and download.

Child objects include `student_id`, `student_fname`, `student_lname`, `grade`, `campus_name`. Absence objects additionally include `absence_id`, `absence_date`, `status`, and `notes: [{note_id, note_type, review_status}]`. Note objects include `note_id`, `student_id`, names, `note_type`, `review_status`, `submitted_at`, `filename`, `mime_type`, and `absence_dates`.

Staff overview filters are `q`, `start_date`, `end_date`, `attendance_status`, and `review_status`. Dates filter school absence days inclusively. Staff detail compares note-claimed dates to school absence records. The fictional note 1001 claims October 22–23 while the school ledger has October 22 only, to demonstrate a mismatch. All staff reads, downloads, and review writes are checked against the demo staff member's campus on the server.

Review comments are required for every decision and limited to 1,000 characters. Approved and Rejected notes are terminal. A Needs Correction note can be reviewed again after the sender's separate resubmission workflow exists. This prototype records review events; it does not implement parent revisions or alter attendance status.

### Integration responsibilities

1. **Allen / database:** compare the demo relationships, claimed note dates, and review-history contract with the agreed team schema; write an explicit migration only after inspecting the real database.
2. **Tavish / submission:** the demo route stores the BLOB, MIME type, filename, submitting user, claimed dates and student/day relationships. Move it to the shared services when the team integrates, and define how corrections create a new version.
3. **Shared login:** replace `/api/demo/login` and the account selector with verified parent and attendance staff identities. Never accept a user ID from a query string as proof of identity.
4. **Rashen / school:** adapt the staff view and review endpoint to the shared authorization and database services; agree with Allen which component owns attendance-status writes.
5. **Jason / testing:** run the automated and manual checks against the integrated version.

## Verification

```bash
python3 -m unittest discover -s tests -v
```

Tests use their own temporary SQLite database and an ephemeral local HTTP port. They do not modify the user's demonstration data. JavaScript syntax can also be checked with `node --check web/app.js` if Node is installed; Node is not needed to run the app.

Expected unfiltered Maria data: 3 children, 9 absences (4 excused, 2 pending, 3 unexcused), 2 missing notes, 6 distinct notes. Noah: 5 absences. Lily: zero absences. October 7–8: 2 absence rows, 1 document. Daniel: 1 child, 2 absences, 1 note. Verify responsive layout, filtering, modal open/close, download, empty state and account switching in the browser; see the Spanish walkthrough in `EMPIEZA_AQUI.md`.

Task 5's school walkthrough and acceptance checklist are in `docs/task-5-handoff.md`. The new staff workflow has not been through the team's testing phase.

### Checks completed for this standalone package

- 39 automated database/API tests passed: 18 portal tests and 21 note submission tests.
- Python compilation and JavaScript syntax checks passed.
- Desktop Chrome: opened the dashboard; verified Lily's zero-record state, October 7–8 inclusive filtering, one distinct note for both dates, the full note preview, and switching to Daniel's family with cleared filters.
- Responsive CSS is included; a physical mobile-device check remains for the group.

## Boundaries

This is a **classroom-only local prototype**. Selecting a demo account is not authentication. The signed cookie demonstrates server-side scoping, but anybody using the demo can select either fictional family. Do not deploy this server or use real student/health information. Production authentication, HTTPS, school authorization, production-grade upload scanning and deployment infrastructure must come from the shared application.

The seeded example documents are explicitly fictional UTF-8 text. Uploaded PDF, PNG and JPEG files were checked in desktop Chrome only; Safari, Firefox and phones still need testing. The API loads the small demo dataset in memory; paging would be needed for larger datasets.

## References

- SQLite foreign-key guidance: https://www.sqlite.org/foreignkeys.html
- Python sqlite3 parameter binding: https://docs.python.org/3/library/sqlite3.html
- Python HTTP development server documentation: https://docs.python.org/3/library/http.server.html
