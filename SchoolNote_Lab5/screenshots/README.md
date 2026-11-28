# Required screenshot evidence

The screenshots are still to be captured. Use the running application so the images show real results. Add the PNG files to this folder and insert them at the marked locations in the report.

Run `python3 run.py` from the package folder. Open http://127.0.0.1:8000 in a browser. On a Mac, use Shift+Command+4 to select the application area, or Shift+Command+5 for screenshot options. Keep headings, active filters and result counts readable.

## 1 Parent dashboard

- Select Parent, Maria Bennett and Open demo portal.
- Leave the filters empty and select Absence history.
- Capture the dashboard with its filters and summary counts: 9 total absence days, 4 excused, 2 pending and 2 missing notes.
- Save as `01_parent_dashboard.png`.

## 2 Filtered attendance results

- Set From to October 7, 2026, and To to October 8, 2026.
- The table should show two absence rows for Noah Bennett.
- Capture the filters and both rows. Save as `02_filtered_absences.png`.

## 3 One note covering both days

- Keep the same dates and click Submitted notes in the sidebar.
- The list should show one document for October 7 and 8.
- Open View note if a second close-up helps show the covered dates and review status.
- Save the main list capture as `03_submitted_notes.png`.

## 4 Web application consuming the service

- Visit http://127.0.0.1:8000/api-demo.
- Click Use Maria Bennett. Select Noah Bennett.
- Use From 2026-10-07 and To 2026-10-08, then Run both queries.
- Capture both actual JSON responses and their HTTP 200 labels. Expect 2 absences and 1 note.
- Save as `04_api_responses.png`.

## Optional error evidence

On the API demonstration page, reverse the date order and run both queries. Capture the HTTP 400 response if the group wants evidence of validation.

The required screenshots should come from the final reviewed version. If the group changes the seed data, update the expected counts and report captions to match the actual results.
