# Lab 5 verification

Verification date: November 28, 2026. Baseline: PR #3, branch angie-lab5, commit f23f615ebbaa457d3f56e8d7a8b22f7171765eb5. Environment: macOS with Python 3.9; browser desktop 1440 × 1000 and phone 390 × 844.

## Automated results

20 service/database tests and 14 HTTP integration tests passed after fixing the web client's upstream timeout from ten to three seconds. The initial unavailable-service test timed out at five seconds on macOS; the fixed client returns the documented HTTP 502 within that deadline. Full rerun output is in TEST_RESULTS.txt. Tests use temporary databases, including a test that changes a database value and observes it through the consuming application.

## Browser observations

- Maria Bennett's unfiltered portal displayed 9 absences, 4 excused, 2 pending and 2 without notes.
- October 7–8, 2026 displayed two Noah Bennett absence rows and one distinct approved note 1002.
- The note viewer displayed both covered dates and the fictional text document.
- The consuming web application's API demonstration displayed HTTP 200 with two absences and one note.
- Reversing the dates returned HTTP 400 with a date-order explanation from both routes.
- Switching to Daniel Reed listed Lucas Reed only; his unfiltered portal displayed two absence days. Cross-family denial is also covered by automated tests.
- At phone width the filters and summary cards fit the page; the records table scrolls horizontally to expose remaining columns.

These are local implementation checks, not a team meeting, external user study, or production certification. The Lab 5 package intentionally uses fictional SQLite data and demo identities; the broader project's production authentication, encryption, backups, and performance guarantees are not claimed.
