# SchoolNote Lab 5 web service component

CSC430, Fall 2026, Professor Zhanyang Zhang. Prepared for Angie Castellanos and Team Kobe Beef to review.

This package extends the team's SchoolNote code with two independent projects: a REST service and a consuming web application. The selected Lab 5 functions are **attendance search** and **submitted note search**. Both use SQLite records. The existing parent submission and attendance staff workflows remain available in the copied application.

Open `SchoolNote_Lab5.code-workspace` in VS Code to view both projects in one workspace, or use the commands below. Python is permitted by the assignment; a Visual Studio `.sln` is not needed for this implementation.

## Run the two projects

Python 3.9 or later. The application uses only the Python standard library; no pip installation or API key is required.

```bash
python3 run.py
```

Open http://127.0.0.1:8000. Choose **Parent**, **Maria Bennett**, then **Open demo portal**. The API demonstration is at http://127.0.0.1:8000/api-demo. Press Ctrl+C in Terminal to stop both projects.

If either default port is busy:

```bash
python3 run.py --web-port 8010 --service-port 8011
```

Open http://127.0.0.1:8010 for that command.

## Run each project separately

In Terminal 1, from this package folder:

```bash
python3 service/server.py --port 8001
```

In Terminal 2, from the same folder:

```bash
python3 web_app/server.py --port 8000 --service-port 8001
```

The service's health endpoint is http://127.0.0.1:8001/api/health. Its root URL returns 404 because this project exposes the API only. The consuming web application serves the presentation layer.

## Architecture

| Component | Responsibility |
| --- | --- |
| Browser | Displays the parent portal and sends requests to the web application |
| `web_app/server.py` | Serves HTML, CSS and JavaScript; calls the separate REST service over HTTP |
| `service/server.py` | Handles API routes, input checks, demo sessions and database business logic |
| `service/data/lab5_demo.sqlite3` | Stores the fictional demonstration records |

The web project does not import SQLite, the service's Python module or its business functions. It is an HTTP client of the service. Browser requests to `/api/...` reach the web application first; the application forwards them to the service and returns the service's status, JSON or file response. Cookies and downloads work through this boundary without cross-origin browser configuration.

## Selected functions

1. **Attendance search:** `GET /api/absences` returns one row per school absence day and linked note summaries.
2. **Submitted note search:** `GET /api/notes` returns one row per document, including review status and matching absence dates.

Both accept optional `student_id`, `q`, `start_date`, `end_date` and `status` filters. `status` means school attendance status. Date boundaries are inclusive and refer to absence days, not the date a note was submitted.

## Demonstration

1. Open `/api-demo` and choose **Use Maria Bennett**.
2. Select **Noah Bennett** and the dates **2026-10-07** through **2026-10-08**.
3. Click **Run both queries**. The responses must show **HTTP 200, 2 absences** and **HTTP 200, 1 notes**. The document is note 1002 and covers both days.
4. In the parent portal, set the same dates and open **Submitted notes**. One document should be listed; **View note** opens its details.
5. In the API demonstration, reverse the dates. The service returns HTTP 400 with a date-order explanation.

See `docs/API.md` for the complete selected API contract, `docs/openapi.json` for a machine-readable contract and `docs/examples/` for actual responses captured through the consuming web application.

## Verification

From the package folder:

```bash
python3 -m unittest discover -s service/tests -v
python3 -m unittest discover -s tests -v
```

**34 automated tests passed**: 20 service/database tests and 14 tests of the HTTP connection between the projects. Python compilation and JavaScript syntax checks also passed. A separate startup check confirmed that the launcher starts both projects, serves the portal, returns two absence rows and one note, and stops both child servers cleanly. `docs/TEST_RESULTS.txt` contains the test output.

Browser verification was completed on November 28, 2026. The four required screenshots and three supporting captures are in `screenshots/` and embedded in the final report. The desktop portal, filters, distinct note list, note viewer, HTTP 200 and HTTP 400 responses, second-family selection, and phone layout were checked. See `docs/VERIFICATION.md` for the results.

## Team review

The final report, API, source code, schema, fictional demo records, test evidence and screenshots are included. This Lab 5 submission uses the supplied SQLite database and demo account selector. Connecting a different shared database or production login is separate integration work. Teammates can optionally repeat the included startup and verification steps before submitting.

The packaged database contains generated fictional records. Its initializer creates a dedicated demo database and refuses unrelated populated databases. The database schema is a reference for this prototype, not a migration to apply to an existing team database. Selecting a demo account is not production authentication. This package demonstrates the two Lab 5 functions locally; it does not implement every requirement in the team's final-project report.

## Source and contribution

The baseline is the team's repository at https://github.com/rashenkg/schoolnote-prototype. The exact copied file hashes and local changes are recorded in `docs/SOURCE_PROVENANCE.json`. The new work separates the service and web projects, adds the consuming HTTP layer, launcher, API demonstration, contract documentation and integration tests. Inherited functionality is credited as existing team work.
