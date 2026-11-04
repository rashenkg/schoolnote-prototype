# Attendly — Task 4 parent portal

Prepared for Angie Castellanos, CSC430. This is a runnable **standalone implementation of Task 4**, not a claim of integration with the team's application. All records are fictional.

## Run

Python 3.10+; standard library only. Verified on Python 3.12.

```bash
python3 server.py
```

Open http://127.0.0.1:8000. For another local port: `python3 server.py --port 8001`.

Use Maria Bennett or Daniel Reed through the clearly labeled demo account selector. Stop with Ctrl+C. Data is generated in `data/task4_demo.sqlite3`; the server never opens an arbitrary team database.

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

Absence `status`: `excused`, `pending`, `unexcused`. Note `review_status`: `accepted`, `pending`, `rejected`. A note's presence or acceptance does not change the absence status. Only the school-side workflow should set attendance status. “Missing notes” means absence rows without a linked document; it is not a total of unexcused absences.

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
| `absence_note_assoc` | Links documents to days; supports a single document covering multiple dates |

`notes.user_id` is interpreted here as the submitting user, not the student. Document authorization follows the associated student and their parent relationships. Confirm this interpretation with the team before integration.

**This schema is not a migration.** Do not execute it on the team's database and assume existing tables will change. `CREATE TABLE IF NOT EXISTS` does not repair existing foreign keys or add columns. Agree on the final model and write an explicit migration after inspecting the existing schema. This demo intentionally refuses to seed an unrelated database.

Notes are constrained to one student and that student's campus when inserting/updating a document association. The demo has no mutation API for student/campus records. The team's write services must preserve these invariants, validate ISO dates and enforce who may upload a document; those services are outside Task 4.

## HTTP contract

The vanilla JavaScript frontend uses relative same-origin URLs and no frontend framework. It can be mounted in the team's web application, with equivalent backend endpoints. If the team is using a desktop application or a different stack, treat this as a reference implementation and adapt its behavior and data contract.

| Method and route | Response / behavior |
| --- | --- |
| `GET /api/session` | `{parent, demo_accounts, demo}`; fictional accounts only |
| `POST /api/demo/login` | Demo-only JSON `{user_id: 1}`; sets a signed local cookie |
| `POST /api/logout` | Clears the local session |
| `GET /api/children` | `{children: [...]}` for active parent |
| `GET /api/absences` | `{absences: [...]}` with linked note summaries |
| `GET /api/notes` | `{notes: [...]}`; one object per document |
| `GET /api/notes/{id}` | `{note: {...}}`; authorized metadata and optional text preview |
| `GET /api/notes/{id}/file` | Authorized BLOB as attachment |
| `GET /api/notes/{id}/file?view=1` | Authorized inline document response |

Record-list filters: optional `student_id`, `q`, `start_date`, `end_date`, `status`. Both dates use `YYYY-MM-DD` and inclusively filter the **absence date**, not the submission timestamp. Empty dates mean no bound. `q` is literal case-insensitive student-name search. Unknown/out-of-family child IDs return 404. Invalid filters return 400. Missing/invalid session returns 401. Unknown/out-of-family documents return 404 on both detail and download.

Child objects include `student_id`, `student_fname`, `student_lname`, `grade`, `campus_name`. Absence objects additionally include `absence_id`, `absence_date`, `status`, and `notes: [{note_id, note_type, review_status}]`. Note objects include `note_id`, `student_id`, names, `note_type`, `review_status`, `submitted_at`, `filename`, `mime_type`, and `absence_dates`.

### Integration responsibilities

1. **Allen / database:** map the agreed schema to these endpoint responses; migrate existing data deliberately.
2. **Tavish / submission:** store the uploaded BLOB, MIME type, filename, submitting user and exact student/day relationships. This portal does not generate or upload notes.
3. **Shared login:** replace `/api/demo/login` and the account selector with the project's verified parent identity. Never accept a parent ID from a query string as proof of identity.
4. **Rashen / school:** persist the school's review and attendance decisions; Task 4 reads them.
5. **Jason / testing:** run the automated and manual checks against the integrated version.

## Verification

```bash
python3 -m unittest discover -s tests -v
```

Tests use their own temporary SQLite database and an ephemeral local HTTP port. They do not modify the user's demonstration data. JavaScript syntax can also be checked with `node --check web/app.js` if Node is installed; Node is not needed to run the app.

Expected unfiltered Maria data: 3 children, 9 absences (4 excused, 2 pending, 3 unexcused), 2 missing notes, 6 distinct notes. Noah: 5 absences. Lily: zero absences. October 7–8: 2 absence rows, 1 document. Daniel: 1 child, 2 absences, 1 note. Verify responsive layout, filtering, modal open/close, download, empty state and account switching in the browser; see the Spanish walkthrough in `EMPIEZA_AQUI.md`.

### Checks completed for this standalone package

- 18 automated database/API tests passed.
- Python compilation and JavaScript syntax checks passed.
- Desktop Chrome: opened the dashboard; verified Lily's zero-record state, October 7–8 inclusive filtering, one distinct note for both dates, the full note preview, and switching to Daniel's family with cleared filters.
- Responsive CSS is included; a physical mobile-device check remains for the group. PDF/image rendering still needs the real upload integration described below.

## Boundaries

This is a **classroom-only local prototype**. Selecting a demo account is not authentication. The signed cookie demonstrates server-side scoping, but anybody using the demo can select either fictional family. Do not deploy this server or use real student/health information. Production authentication, HTTPS, school authorization, upload validation and deployment infrastructure must come from the shared application.

The example documents are explicitly fictional UTF-8 text. The viewer includes PDF/PNG/JPEG handling, but the team's actual upload/scan flow and browser PDF behavior require integration testing with those files. The API loads the small demo dataset in memory; paging would be needed for larger datasets.

## References

- SQLite foreign-key guidance: https://www.sqlite.org/foreignkeys.html
- Python sqlite3 parameter binding: https://docs.python.org/3/library/sqlite3.html
- Python HTTP development server documentation: https://docs.python.org/3/library/http.server.html
