# Task 5 — School attendance view and review handoff

> **Later change:** the demo role selector and `/api/demo/login` described below were replaced by password sign-in, user management and a doctor portal. See `README.md` for the current sign-in and HTTP contract.

## Purpose

Task 5 in the initial plan is: “Develop the interface that allows the school to see all the kids status and absences.” This branch adds a runnable attendance staff view to the existing SchoolNote classroom prototype. It builds on the Python standard-library server, vanilla JavaScript frontend, and SQLite demo used by Task 4.

This is a local classroom demonstration with fictional data. The role selector, signed cookie, campus scoping, and review actions illustrate intended behavior; they do not provide production authentication, deployment security, or integration with the group's real database.

## What the staff view does

- Lists every student assigned to the signed-in demo staff member's campus, including students with no absences.
- Shows absence days and the school's attendance status: `excused`, `pending`, or `unexcused`.
- Filters by student name, inclusive absence-date interval, attendance status, and note review status.
- Opens a note and compares note-claimed dates with linked school absence records. The sample for note `1001` claims October 22–23, while the school record contains October 22 only.
- Lets attendance staff mark a pending note Approved, Rejected, or Needs Correction. Each decision requires a comment. Approved and Rejected are terminal.
- Preserves decisions, comments, reviewer, and timestamp in `note_review_history`.
- Scopes staff overview, note detail, attachment preview/download, and review writes to campus assignments checked by the server.
- Keeps note review status separate from attendance status. Reviewing a note never changes `absences.status`.

The parent portal remains available and continues to show only children associated with its selected demo parent. This branch does not add a teacher screen or expose attachments to teachers.

## Status and data contract

### Attendance status

`absences.status` remains `excused`, `pending`, or `unexcused`. It describes the school's attendance record.

### Note review status

`note_metadata.review_status` supports `pending`, `approved`, `rejected`, and `needs_correction`. The old Task 4 value `accepted` remains readable and is displayed as Approved. New staff decisions use the handoff status names.

### Claimed dates and attendance dates

`note_claimed_dates` stores dates written on the note independently of the school attendance ledger. `absence_note_assoc` links the note to school absence records. The staff comparison can therefore show a claimed date with no matching school record. The submission component must populate claimed dates when integrated; agree on its final name and format with the database and submission owners.

### Review history

`note_review_history` stores one event per staff decision: note ID, reviewer user ID, review status, comment, and UTC timestamp. It supplements the current status in `note_metadata`; it does not replace note versions or sender revisions.

In the root portal, F8 also queues an email in the review transaction. The sender receives the status and the staff comment. Keep comments brief and leave out diagnoses and other private details. The README describes the demo inbox and SMTP delivery modes.

## Demo API contract

All routes are local-demo routes in `server.py`.

| Method and route | Purpose |
| --- | --- |
| `GET /api/session` | Returns active `parent` or `staff` identity and separate fictional account lists. |
| `POST /api/demo/login` | Accepts `{user_id, role}`; role must match `campus_user_assoc`. |
| `GET /api/staff/overview` | Returns campus names, matching students, absence records, attendance statuses, and linked note summaries. |
| `GET /api/staff/notes/{id}` | Returns campus-authorized note metadata, claimed dates, linked school records, and review history. |
| `GET /api/staff/notes/{id}/file` | Returns an authorized attachment, inline when `?view=1` is supplied. |
| `POST /api/staff/notes/{id}/review` | Accepts `{review_status, comment}` for `approved`, `rejected`, or `needs_correction`. |

`/api/staff/overview` accepts `q`, `start_date`, `end_date`, `attendance_status`, and `review_status`. Dates are ISO `YYYY-MM-DD` and filter absence dates inclusively. Invalid filters return 400. Parent sessions receive 401 for staff endpoints. A staff member outside a note's campus receives 404 for that note.

## Files changed for Task 5

- `web/index.html` — role selector, school overview, filters, note comparison and review dialog.
- `web/app.js` — staff session startup, rendering, filtering, note comparison, and review submission.
- `web/style.css` — responsive staff cards, comparison table, and review dialog.
- `server.py` — role checks, campus-scoped staff routes, and review writes.
- `schema.sql` — claimed dates and review history in the new demo schema.
- `seed_demo.py` — fictional staff account and one mismatched-date sample.
- `README.md` — shared API and integration notes.
- `EMPIEZA_AQUI.md` — updated Spanish run guide and teammate handoff.

## Team integration responsibilities

1. **Database owner (Allen):** compare `students`, `absences`, note-to-student relationships, claimed dates, campus membership, and review history with the team's actual schema. Do not run this demo schema against the shared database. Produce a deliberate migration only after agreeing on the model.
2. **Submission owner (Tavish):** store each submitted note's student, claimed dates, attachment metadata, and linked school records. Define how corrections create a new version while preserving the earlier submission.
3. **Authentication/integration owner:** replace the demo role selector with verified parent and attendance staff sessions. Derive user and campus authorization from the server session; never trust a client-supplied user or campus ID.
4. **School interface owner (Rashen):** adapt the staff screen and decision flow to the shared services. Confirm whether the school component or another service owns attendance-status writes; this demo only records note review decisions.
5. **Testing owner (Jason):** lead the later group test phase using the checklist below against the integrated app and the team's agreed data model.

## Open questions for the team

- Is the final stored note review status `approved` or `accepted`? This demo displays the old `accepted` value as Approved and writes `approved` for new decisions.
- Which component owns changes to attendance status, and what reconciliation rules apply when note dates do not match the attendance ledger?
- Must rejection comments be required? This demo requires a comment for all three staff decisions to honor the handoff's “with comments” requirement.
- What exact date format and source should Task 2 use for the dates claimed by an uploaded or templated note?
- How should a sender's corrected note link to the original note and its history?
- What campus roles and staff-to-campus relationships will production authentication supply?

## Walkthrough checklist for the upcoming testing phase

These are planned checks, not test results.

1. Sign in as Casey Morgan; confirm Noah, Emma, and Lily appear, including Lily with zero absences.
2. Confirm Daniel Reed and Lucas Reed are outside Casey's school view.
3. Search by student name and filter by date, attendance status, and note review status. Verify date bounds are inclusive and Reset clears all filters.
4. Open note 1001. Confirm October 22 matches a school absence and October 23 has no school attendance record.
5. Verify a missing note, a note covering multiple dates, each attendance status, and every note review status.
6. Try each staff decision with an empty comment and with a valid comment. Confirm the current status changes and the history keeps the decision, reviewer, timestamp, and comment.
7. Confirm Approved and Rejected notes cannot be changed. Confirm a Needs Correction note can be reviewed after the separate sender revision flow is connected.
8. Sign in as Maria Bennett and confirm parent access remains limited to linked children. Attempt staff endpoints with a parent session and confirm access is denied.
9. Open and download a fictional attachment as staff. Confirm real student data is never used in the local demo.
10. Check keyboard operation, narrow phone layout, screen-reader labels, and visible feedback for empty and invalid-filter states.

## Run the classroom demo

From the repository root, run `python3 server.py` and open `http://127.0.0.1:8000`. Choose **Attendance staff** and **Casey Morgan**. Use only fictional records. The database is `data/db.sqlite3`.

To test against an alternative database path, run:

```bash
python3 server.py --db path/to/database.sqlite3
```
