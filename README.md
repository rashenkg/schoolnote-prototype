# SchoolNote — Family, School and Provider Portal

Prepared for CSC430. This is a runnable **standalone classroom prototype** with four signed-in portals: parents, attendance staff, healthcare providers and school administrators. It covers Task 2 (note submission by template or scan), Task 4 (parent absence and note views), Task 5 (attendance staff view and review), password authentication, user management and doctor document submission. It is not integrated with the team's production application. All records are fictional.

## Run

Python 3.9+; standard library only.

```bash
python3 server.py
```

Open http://127.0.0.1:8000 and sign in. For another local port: `python3 server.py --port 8001`. Stop with Ctrl+C.

### Demo logins

The server creates these on first start. All use the password **`demo-fall-2026`**.

| Email | Role |
| --- | --- |
| `maria@example.test` | Parent of Noah, Emma and Lily |
| `daniel@example.test` | Parent of Lucas |
| `casey.staff@example.test` | Attendance staff, Maple Grove School |
| `alex.admin@example.test` | Administrator |
| `dr.sam@example.test` | Doctor |

**Doctor walkthrough:** sign in as Maria, open **Doctor access** and create a code for Noah. Sign in as the doctor, enter the code and use September 28, 2026 for both dates. Then sign in as Casey to review the document.

If someone changes a demo password or disables a demo account, `python3 manage.py demo-accounts` restores all five. Accounts that an administrator creates get a random temporary password instead. Other commands:

```bash
python3 manage.py create-admin you@example.test --first-name Your --last-name Name
python3 manage.py reset-password you@example.test
```

The default database is `data/db.sqlite3`. Git ignores it because it holds password hashes. Pass `--db path/to/file.sqlite3` to both `manage.py` (before the command) and `server.py` to use another file. The initializer accepts an existing SchoolNote demo database, a new empty database, or the empty four-table scaffold. An existing demo database gains the account and notification tables while preserving its records.

## F7 and F8 classroom walkthrough

Set up a separate database before presenting:

```bash
python3 server.py --db data/presentation.sqlite3 --mail-mode capture
```

Open http://127.0.0.1:8000. In separate browser profiles, sign in as Maria (`maria@example.test`), Dr. Sam (`dr.sam@example.test`), and Casey (`casey.staff@example.test`). All use the demo password `demo-fall-2026`. For a fresh rehearsal, use a new database filename.

1. As Maria, open **Submit a note** and follow **Read the school absence policy**. Show the three-school-day sample deadline, accepted reasons, and note instructions. The policy opens in a new tab so the form stays available. Its sample rules are for the demo, and the submission form applies the existing date and file checks.
2. Submit a template for Noah Bennett for September 28, 2026. Use a brief fictional reason and keep the note number from the receipt. Open **Demo email inbox** to show **Received**.
3. As Maria, create a Noah Bennett code from **Doctor access**. As Dr. Sam, redeem the code and write a note for October 22, 2026. Show **Received** in Dr. Sam’s inbox.
4. As Casey, find the two notes by their receipt numbers. Approve Maria’s note with “The dates match the attendance record.” Return Dr. Sam’s note for correction with “Please confirm the date on the document.” Reject the seeded pending note **1004** for Emma Bennett with “The document does not support the reported date.”
5. Use **Refresh inbox** in both sender windows. Maria sees **Approved** and **Rejected** with the corresponding comments. Dr. Sam sees **Returned for correction** with the staff comment. Capture mode keeps all messages on the local machine.

### Notification delivery

The note and its receipt event commit together. A staff decision, its review history, and the email event also commit together. A background worker delivers confirmed events using the active submitter’s account email. A doctor who submits directly receives their own updates. A parent who enters a doctor note receives that note’s updates. Messages contain the note number, status, and any staff comment. The note and attachments remain in the portal. Staff should keep comments brief and leave out diagnoses and other private details.

Capture mode is the default. Each parent or doctor can see their own last 50 captured messages. The queue starts empty when an existing demo database gains the new table. A future review of an existing note generates a new email. A restart resumes pending deliveries. Delivery failures retry with increasing delays up to five minutes. An interruption after an SMTP relay accepts a message can cause a retry with the same message ID.

To use a mail relay, use a separate test database with controlled test addresses and start `python3 server.py --mail-mode smtp --db data/smtp-test.sqlite3`. Configure these environment variables before starting:

- `SCHOOLNOTE_SMTP_HOST` and `SCHOOLNOTE_SMTP_FROM` for the relay hostname and sender email.
- `SCHOOLNOTE_SMTP_PORT` for the relay’s STARTTLS port (defaults to 587).
- `SCHOOLNOTE_SMTP_USERNAME` and `SCHOOLNOTE_SMTP_PASSWORD` together if the relay requires authentication.

The server validates the relay’s TLS certificate and negotiates STARTTLS before sending credentials or messages. SMTP mode delivers to the relay and hides the demo inbox. Use a separate database for each mode, since pending messages use the mode of the running server.

## Accounts and sign-in

| Control | Behavior |
| --- | --- |
| Password storage | PBKDF2-HMAC-SHA256, 600,000 iterations, random salt per password |
| Password rules | 12–128 characters, not repetitive, not based on the email, `password` or `schoolnote` |
| Temporary passwords | Issued to administrator-created and reset accounts; nothing else works until changed. Demo logins are exempt |
| Sessions | Random token in an `HttpOnly`, `SameSite=Strict` cookie; only its hash is stored. Ends after 30 idle minutes or 8 hours |
| Revocation | Sign-out, password change, reset, disabling, or a change of email, role, school or child |
| Lockout | 5 failed sign-ins lock the account for 15 minutes; the error never says whether an email exists |
| Cross-site requests | Host and Origin checks, plus a per-session `X-CSRF-Token` on every signed-in change |
| Authorization | Role checked on every route; parents limited to linked children, staff to assigned schools |
| Audit trail | Sign-ins, failures, account changes, resets, provider codes and submissions |

### Administrator portal

Administrators create accounts, edit names and email, assign staff to schools, link parents to children, register doctors with clinic and license number, disable accounts, reset passwords and read the 100 latest audit events. Administrators are district-wide; they do not see absence records or note documents. They cannot disable, demote or reset themselves, so one active administrator always remains. Only the administrator and attendance staff roles can be exchanged on an existing account. Accounts are disabled, not deleted, so review history keeps its authors.

## Doctor portal

1. A parent opens **Doctor access**, picks a child and creates a code such as `K7M2P-QX4RD`.
2. The parent gives the code to the doctor.
3. The doctor signs in, enters the code and sees only that child's name, grade and school.
4. The doctor uploads a PDF, PNG or JPEG (up to 5 MB), or writes a note that SchoolNote stamps with the provider's registered name, clinic and license number.
5. Staff review it like any note. The parent sees it in their history; the doctor sees its status and the latest staff comment.

A code works for one submission, expires after 14 days, can be cancelled, and is stored only as a hash. A parent can have 5 unused codes. Ten bad codes or refused date ranges in 15 minutes block the doctor temporarily. Doctors cannot search students or open any document they did not send.

"Registered provider" means an administrator created the account. **SchoolNote does not verify licenses**; the school must do that first.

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
- **Parents can still enter a doctor note themselves.** Staff and parents see it marked as entered by a parent with an unverified provider, unlike notes sent from the doctor portal.
- **The same absence rule applies to doctors.** A doctor cannot send a note before the school records the absence; the code stays usable.
- **Weekends are left out of claimed dates**, and one note can span at most 31 calendar days.

Not included in this release: correction resubmission and note versions, text recognition, and phone camera capture. The server listens only on `127.0.0.1`, so a phone cannot reach it.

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
| `GET /api/session` | `{user, csrf_token}`; both `null` when signed out |
| `POST /api/auth/login` | `{email, password}`; sets the session cookie |
| `POST /api/auth/password` | `{current_password, new_password}`; replaces the session |
| `POST /api/logout` | Ends the session on the server |
| `GET /api/children` | `{children: [...]}` for active parent |
| `GET /api/absences` | `{absences: [...]}` with linked note summaries |
| `GET /api/notes` | `{notes: [...]}`; one object per document |
| `POST /api/notes` | Parent submission. Returns 201 with `{note: {note_id, claimed_dates, linked_dates, unmatched_dates, ...}}` |
| `GET /api/notes/{id}` | `{note: {...}}`; authorized metadata and optional text preview |
| `GET /api/notes/{id}/file` | Authorized BLOB as attachment |
| `GET /api/notes/{id}/file?view=1` | Authorized inline document response |
| `GET /api/staff/overview` | All students and matching absence records for the signed-in staff member's schools |
| `GET /api/staff/notes/{id}` | Campus-authorized note, claimed dates, linked school records, and review history |
| `GET /api/staff/notes/{id}/file` | Campus-authorized attachment download or inline preview |
| `POST /api/staff/notes/{id}/review` | Review decision (`approved`, `rejected`, or `needs_correction`) with a required comment |
| `GET /api/provider-codes` | Parent's codes and their state |
| `POST /api/provider-codes` | `{student_id}`; returns the new code once |
| `POST /api/provider-codes/{id}/revoke` | Cancels an unused code |
| `POST /api/doctor/lookup` | `{code}`; returns the child's name, grade and school |
| `POST /api/doctor/notes` | `{code, method, start_date, end_date}` plus `reason` or `filename` and `file_data` |
| `GET /api/doctor/notes` | The doctor's profile and own submissions |
| `GET /api/doctor/notes/{id}/file` | A document the doctor sent |
| `GET /api/admin/users`, `/directory`, `/audit` | Accounts; schools and students; recent events |
| `POST /api/admin/users` | Creates an account; returns a temporary password once |
| `POST /api/admin/users/{id}` | Updates details, access or active state |
| `POST /api/admin/users/{id}/reset-password` | Returns a new temporary password |

`POST /api/notes` takes JSON with `method` (`template` or `scan`), `student_id`, `note_type` (`parent` or `doctor`), `start_date`, and `end_date`. Templates add `signer`, `reason`, and, for doctor notes, `clinic`. Scans add `filename` and base64 `file_data`. Invalid input returns 400, a missing session 401, a wrong role or missing CSRF token 403, a child not linked to the parent 404, dates with no school absence 409, and a file or request that is too large 413.

Record-list filters: optional `student_id`, `q`, `start_date`, `end_date`, `status`. Both dates use `YYYY-MM-DD` and inclusively filter the **absence date**, not the submission timestamp. Empty dates mean no bound. `q` is literal case-insensitive student-name search. Unknown/out-of-family child IDs return 404. Invalid filters return 400. Missing/invalid session returns 401; every signed-in `POST` needs the `X-CSRF-Token` header from `/api/session`. Unknown/out-of-family documents return 404 on both detail and download.

Child objects include `student_id`, `student_fname`, `student_lname`, `grade`, `campus_name`. Absence objects additionally include `absence_id`, `absence_date`, `status`, and `notes: [{note_id, note_type, review_status}]`. Note objects include `note_id`, `student_id`, names, `note_type`, `review_status`, `submitted_at`, `filename`, `mime_type`, and `absence_dates`.

Staff overview filters are `q`, `start_date`, `end_date`, `attendance_status`, and `review_status`. Dates filter school absence days inclusively. Staff detail compares note-claimed dates to school absence records. The fictional note 1001 claims October 22–23 while the school ledger has October 22 only, to demonstrate a mismatch. All staff reads, downloads, and review writes are checked against the staff member's assigned schools on the server.

Review comments are required for every decision and limited to 1,000 characters. Approved and Rejected notes are terminal. A Needs Correction note can be reviewed again after the sender's separate resubmission workflow exists. This prototype records review events; it does not implement parent revisions or alter attendance status.

### Integration responsibilities

1. **Allen / database:** compare the demo relationships, claimed note dates, and review-history contract with the agreed team schema; write an explicit migration only after inspecting the real database.
2. **Tavish / submission:** the demo route stores the BLOB, MIME type, filename, submitting user, claimed dates and student/day relationships. Move it to the shared services when the team integrates, and define how corrections create a new version.
3. **Shared login:** password accounts are now built in (`auth.py`). If the team has a district identity provider, replace sign-in with it and keep the server-side role checks.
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

- 64 automated tests passed on Linux with Python 3.14 and 3.9.
- A scripted headless Chrome walkthrough covered demo sign-in for all four roles, parent note submission, code creation, doctor upload, staff approval, the demo inbox, the policy page, account creation with forced password change, disabling, session expiry and a phone-width layout.
- Not checked: Safari, Firefox, physical phones, screen readers.

## Boundaries

This is a **classroom demo**. The demo logins, including the administrator, have a published password. It binds to `127.0.0.1` and uses HTTP (so the session cookie is not marked `Secure`) with a local SQLite database. Use fictional student and health information. A production rollout would require HTTPS, encrypted data storage, upload scanning, verified provider onboarding, and school privacy review. Multi-factor authentication and self-service password recovery remain future work. Anyone who can run commands on the computer can create an administrator.

Students, schools and attendance records still come from the seed data; the administrator portal manages accounts only. The API loads the small dataset in memory; paging would be needed for larger datasets.

`SchoolNote_Lab5/` is the earlier Lab 5 submission and is unchanged.

## References

- SQLite foreign-key guidance: https://www.sqlite.org/foreignkeys.html
- Python sqlite3 parameter binding: https://docs.python.org/3/library/sqlite3.html
- Python HTTP development server documentation: https://docs.python.org/3/library/http.server.html
