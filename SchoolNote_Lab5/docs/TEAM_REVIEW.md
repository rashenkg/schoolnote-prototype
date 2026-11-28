# Lab 5 review before submission

This is a proposed review plan based on the team's existing project roles. It does not assign new work on behalf of teammates.

| Reviewer | Proposed check |
| --- | --- |
| Angie | Run the parent portal, check the two selected functions and review the explanation in the report |
| Allen | Compare the database relationships and queries with the team's agreed schema; confirm any integration changes |
| Tavish | Check that notes submitted through the existing workflow appear in the parent search and retain their review status |
| Rashen | Check that school-side decisions remain visible in parent note results and that attendance status stays separate |
| Jason | Review the Lab 5 deliverables, run the demonstration and tests, and coordinate the final package |

## Remaining work

1. Run the package in a teammate's browser and complete a visual check of login, filters, note list and note viewer.
2. Capture the four screenshots in `screenshots/README.md` and insert them into the report.
3. Confirm that the group will use the supplied fictional demonstration database for Lab 5, or finish and test the agreed connection to any different shared database/login.
4. Review wording, names and contribution statements. The report credits the existing team code and does not claim that all inherited features were written for this lab.
5. Recompress the reviewed folder and submit the report, API contract, screenshots and code ZIP by the date shown in the course platform.

## Acceptance example

With Maria Bennett selected, request Noah Bennett's records from October 7 through October 8, 2026. Expect two absence rows, one distinct note, and HTTP 200 from both selected routes. Reverse the dates in the API demonstration and expect HTTP 400. Selecting Daniel Reed must show only his family's records.

The API and web application can start independently. Stopping the service should leave the web page available but cause its API requests to return HTTP 502 with an instruction to start the service. No visual or integration check should be marked as completed until it has actually been run.
