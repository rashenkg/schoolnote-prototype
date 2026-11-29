# SchoolNote Lab 5 API

## Service and client

- Service base URL: `http://127.0.0.1:8001`.
- Consuming web application: `http://127.0.0.1:8000`.
- The browser uses the web application's `/api/...` routes. The web application makes a separate HTTP request to the service.
- Normal responses use `application/json; charset=utf-8`. File routes return the stored document's content type.

## Demo session

Call `POST /api/demo/login` with JSON:

```json
{"user_id": 1, "role": "parent"}
```

A successful request returns HTTP 200, `{"ok": true}`, and an HttpOnly, SameSite=Strict cookie named `schoolnote_demo_session`. Preserve this cookie when calling the protected routes. The web application forwards Set-Cookie and Cookie headers. Demo parent 1 is Maria Bennett; demo parent 2 is Daniel Reed. These selectable fictional identities are for the classroom demonstration.

Use `GET /api/session` to inspect the current demo identity and `POST /api/logout` to clear the browser cookie. Missing or invalid sessions receive HTTP 401 from protected parent routes. Parent identity is obtained from the signed demo cookie, not a `parent_id` query parameter.

## Shared search parameters

All parameters are optional on both selected search endpoints.

| Parameter | Type | Meaning |
| --- | --- | --- |
| `student_id` | Positive integer | Restrict results to a child linked to the current parent |
| `q` | String, at most 100 characters after trimming | Literal case-insensitive student-name search |
| `start_date` | `YYYY-MM-DD` | First absence day to include |
| `end_date` | `YYYY-MM-DD` | Last absence day to include |
| `status` | `excused`, `pending`, `unexcused` | School attendance status |

Both date boundaries are inclusive. An empty value means no constraint. The start date must not follow the end date. Invalid filters receive HTTP 400. An unknown or unrelated child receives HTTP 404. A valid search with no matches returns HTTP 200 and an empty array.

`status` filters **attendance**, including on the note-search route. It is not a note-review filter. For example, an unexcused absence can have a rejected note; the note's presence does not excuse the absence.

## Function 1 Attendance search

**Method and route:** `GET /api/absences`.

**Purpose:** return one row for each school-recorded absence day visible to the parent. Each row includes student identity, campus, attendance status and a list of linked note summaries. The service joins `absences`, `students`, `parent_student_assoc` and `campus`, then reads the linked notes. Parameter binding keeps user values separate from SQL.

**Request example:**

```text
GET /api/absences?student_id=101&start_date=2026-10-07&end_date=2026-10-08
```

**Successful response:** HTTP 200 with an `absences` array. Every object has `absence_id`, `absence_date`, `status`, `student_id`, `student_fname`, `student_lname`, `grade`, `campus_name` and `notes`. Each linked note summary has `note_id`, `note_type` and `review_status`.

See `examples/absences.json` for the actual two-row response captured through the consuming application. Its result dates are October 8 and October 7, 2026, in descending order. Both rows link to note 1002.

## Function 2 Submitted note search

**Method and route:** `GET /api/notes`.

**Purpose:** return distinct submitted documents associated with matching absence days. The service joins the document metadata and absence relationships, then groups the matching days by `note_id`. A document explaining two days appears once.

**Request example:**

```text
GET /api/notes?student_id=101&start_date=2026-10-07&end_date=2026-10-08
```

**Successful response:** HTTP 200 with a `notes` array. Every object has `note_id`, `note_type`, `review_status`, `submitted_at`, `filename`, `mime_type`, `student_id`, `student_fname`, `student_lname` and `absence_dates`.

See `examples/notes.json` for the actual response. It contains one parent note, ID 1002, with review status `approved` and absence dates `2026-10-07` and `2026-10-08`.

The list's `absence_dates` contain the days matching the search. `GET /api/notes/{id}` returns all covered days for that authorized document. Attendance status and review status are separate fields. Note review values include `pending`, `approved`, `rejected` and `needs_correction`; the copied code also accepts the legacy value `accepted`.

## Supporting routes

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Confirm that the service can access the demo database |
| GET | `/api/session` | Current demo session and selectable fictional accounts |
| POST | `/api/demo/login` | Select a demo identity |
| POST | `/api/logout` | Clear the demo cookie |
| GET | `/api/children` | List children linked to the signed-in demo parent |
| GET | `/api/notes/{id}` | Read an authorized note's details and optional text preview |
| GET | `/api/notes/{id}/file` | Download an authorized document |
| GET | `/api/notes/{id}/file?view=1` | Return the document for inline viewing |

The copied team code also contains `POST /api/notes` and attendance staff routes. They support existing submission/review workflows and are outside the two selected Lab 5 functions. Their behavior remains in the source implementation.

## Error contract

Errors have a JSON body such as:

```json
{"error": "The start date must be on or before the end date."}
```

| Status | Meaning |
| --- | --- |
| 400 | Malformed JSON, invalid filters or invalid date order |
| 401 | Missing or invalid demo session on a protected route |
| 403 | Request does not satisfy the local host/origin checks |
| 404 | Route, authorized student or authorized document not found |
| 409 | Conflict in an inherited submission or review workflow |
| 413 | Request exceeds its allowed size |
| 415 | POST request has an unsupported content type |
| 500 | Service cannot read or update the database |
| 502 | Consuming web application cannot reach the separate REST service |

## Direct command-line example

Start both projects, then run these from the package folder. The cookie file is a temporary demo session file; exclude it from the submission ZIP.

```bash
curl -c /tmp/schoolnote-lab5-cookie.txt \
  -H 'Content-Type: application/json' \
  -d '{"user_id":1,"role":"parent"}' \
  http://127.0.0.1:8000/api/demo/login

curl -b /tmp/schoolnote-lab5-cookie.txt \
  'http://127.0.0.1:8000/api/absences?student_id=101&start_date=2026-10-07&end_date=2026-10-08'

curl -b /tmp/schoolnote-lab5-cookie.txt \
  'http://127.0.0.1:8000/api/notes?student_id=101&start_date=2026-10-07&end_date=2026-10-08'
```

Requests sent to port 8000 exercise the consuming application as well as the service. Sending equivalent requests to port 8001 tests the service directly.

## Final verification

The selected routes and supporting session, child, note detail and download routes are documented in `openapi.json`. The consuming application uses a three-second upstream socket timeout and returns HTTP 502 when the service cannot be reached or stops responding. Verified results and screenshots are recorded in `VERIFICATION.md`.
