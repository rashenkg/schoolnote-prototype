"use strict";

// All data comes from the Python API. No student records are hard-coded here.
const $ = (id) => document.getElementById(id);
const state = {
  user: null, csrf: null, parent: null, staff: null, children: [], absences: [], notes: [], staffData: null, view: "absences",
  // Note being edited or corrected, or null for a new submission.
  editing: null, currentNote: null,
  // F9: help requests, and which staff page is showing.
  supportRequests: [], staffSupport: null, staffView: "staff-overview", openSupport: null
};
const attendanceLabels = { excused: "Excused", pending: "Pending review", unexcused: "Unexcused" };
const reviewLabels = { accepted: "Approved", pending: "Pending", approved: "Approved", rejected: "Rejected", needs_correction: "Needs Correction", withdrawn: "Withdrawn" };
const supportCategoryLabels = { sign_in: "Signing in or my password", submitting: "Submitting a note", uploading: "Uploading a scan", viewing: "Viewing absences or notes", other: "Something else" };
const supportStatusLabels = { open: "Open", in_progress: "In progress", resolved: "Resolved" };
// A withdrawn note stays visible in history but no longer explains the absence.
const activeNotes = (notes) => notes.filter((note) => note.review_status !== "withdrawn");
let loadController;
let searchTimer;
let noteController;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.classList.add("icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  return svg;
}
function initials(person) {
  return (person.student_fname || person.user_fname)[0] + (person.student_lname || person.user_lname)[0];
}
function fullName(person) {
  return (person.student_fname || person.user_fname) + " " + (person.student_lname || person.user_lname);
}
function day(iso) {
  return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" })
    .format(new Date(iso + "T12:00:00"));
}
function dateList(dates) { return dates.map(day).join(" · "); }
// Timestamps are stored in UTC; show them on the viewer's local calendar day.
function when(isoTimestamp) {
  return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" })
    .format(new Date(isoTimestamp));
}
function badge(status, labels) { return el("span", "badge " + status, labels[status] || status); }
function showError(message) {
  $("global-error").textContent = message || "";
  $("global-error").hidden = !message;
}
async function api(path, options = {}) {
  const headers = { ...options.headers };
  if (options.method === "POST") {
    headers["Content-Type"] = "application/json";
    if (state.csrf) headers["X-CSRF-Token"] = state.csrf;
  }
  const response = await fetch(path, { credentials: "same-origin", ...options, headers });
  const data = await response.json();
  if (!response.ok) {
    // A signed-in page that gets 401 has lost its session. Reloading clears
    // every record held in memory or on screen.
    if (response.status === 401 && state.user) {
      sessionStorage.setItem("schoolnote-notice", "Your session ended. Sign in again.");
      location.reload();
    }
    throw new Error(data.error || "Something went wrong. Please try again.");
  }
  return data;
}
function post(path, body) {
  return api(path, { method: "POST", body: JSON.stringify(body || {}) });
}
function clearFilters() {
  $("filters").reset();
  $("sort").value = "newest";
}
function setView() {
  if (state.staff) return setStaffView();
  const route = location.hash.slice(1);
  state.view = ["submit", "absences", "notes", "guide", "access", "help"].includes(route) ? route : "absences";
  const titles = {
    submit: state.editing?.correctionId ? "Revise a note" : state.editing ? "Edit a note" : "Submit a note",
    absences: "Absence history",
    notes: "Submitted notes",
    guide: "Portal guide",
    access: "Doctor access",
    help: "Get help"
  };
  // Leaving the form ends an edit, so the next visit starts a new note.
  if (state.view !== "submit" && state.editing) resetSubmitForm();
  $("breadcrumb").textContent = titles[state.view];
  $("record-area").hidden = ["guide", "submit", "access", "help"].includes(state.view);
  $("guide").hidden = state.view !== "guide";
  $("submit").hidden = state.view !== "submit";
  $("access").hidden = state.view !== "access";
  $("help").hidden = state.view !== "help";
  if (state.view === "help" && state.parent) loadSupport();
  $("access-new").hidden = true;
  $("access-new").replaceChildren();
  if (state.view === "access" && state.parent) loadCodes();
  document.querySelectorAll("[data-view]").forEach((link) => {
    const active = link.dataset.view === state.view;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  render();
}
function renderSummary() {
  const counts = [
    ["Total absences", state.absences.length, "Days missed in this view", "calendar"],
    ["Excused", state.absences.filter((a) => a.status === "excused").length, "School attendance status", "check"],
    ["Pending review", state.absences.filter((a) => a.status === "pending").length, "School attendance status", "clock"],
    ["Missing notes", state.absences.filter((a) => !activeNotes(a.notes).length).length, "Absences with no document", "note"]
  ];
  $("summary").replaceChildren(...counts.map(([label, count, caption, symbol]) => {
    const article = el("article", "stat");
    const top = el("div", "stat-top");
    top.append(el("span", "", label), icon(symbol));
    article.append(top, el("div", "stat-value", count), el("p", "stat-caption", caption));
    return article;
  }));
}
function studentCell(record) {
  const cell = el("td");
  const wrap = el("div", "student-cell");
  const text = el("span");
  const child = state.children.find((c) => c.student_id === record.student_id);
  text.append(el("strong", "", fullName(record)), el("small", "", child ? "Grade " + child.grade : (record.grade ? "Grade " + record.grade : "")));
  wrap.append(el("span", "avatar", initials(record)), text);
  cell.append(wrap);
  return cell;
}
function viewButton(note) {
  const button = el("button", "view-button", "View note ↗");
  button.type = "button";
  button.setAttribute("aria-label", "View " + note.note_type + " note " + note.note_id);
  button.addEventListener("click", () => openNote(note.note_id, button));
  return button;
}
function render() {
  renderSummary();
  const isNotes = state.view === "notes";
  const records = [...(isNotes ? state.notes : state.absences)];
  const key = isNotes ? "submitted_at" : "absence_date";
  records.sort((a, b) => $("sort").value === "oldest" ? a[key].localeCompare(b[key]) : b[key].localeCompare(a[key]));
  $("records-title").textContent = isNotes ? "Submitted notes" : "Absence history";
  $("records-count").textContent = records.length + (isNotes ? " document" : " absence") + (records.length === 1 ? "" : "s") + " in this view";
  $("empty").hidden = records.length > 0;
  $("records").hidden = records.length === 0;
  const table = el("table");
  const caption = el("caption", "sr-only", isNotes ? "Notes matching current filters" : "Absences matching current filters");
  const head = el("thead");
  const headings = isNotes ? ["SUBMITTED", "STUDENT", "ABSENCE DATES", "NOTE REVIEW", "DOCUMENT"] : ["ABSENCE DATE", "STUDENT", "ATTENDANCE", "LINKED NOTE", "DOCUMENT"];
  const headerRow = el("tr");
  headings.forEach((label) => { const th = el("th", "", label); th.scope = "col"; headerRow.append(th); });
  head.append(headerRow);
  const body = el("tbody");
  records.forEach((record) => {
    const tr = el("tr");
    tr.append(el("td", "date-cell", day(record[key])), studentCell(record));
    if (isNotes) {
      tr.append(el("td", "", dateList(record.absence_dates)));
      const review = el("td"); review.append(badge(record.review_status, reviewLabels));
      const document = el("td"); document.append(viewButton(record));
      tr.append(review, document);
    } else {
      const attendance = el("td"); attendance.append(badge(record.status, attendanceLabels));
      const linked = el("td");
      const actions = el("td");
      const actionWrap = el("div", "note-actions");
      record.notes.forEach((note) => {
        const kind = el("span", "note-kind");
        kind.append(icon("note"), el("span", "", (note.note_type === "doctor" ? "Doctor" : "Parent") + " · " + reviewLabels[note.review_status]));
        linked.append(kind);
        actionWrap.append(viewButton(note));
      });
      // An absence whose only notes were withdrawn needs a new note.
      if (!activeNotes(record.notes).length) {
        if (!record.notes.length) linked.append(el("span", "subtle", "No note attached"));
        const submit = el("button", "view-button", "Submit note ↗");
        submit.type = "button";
        submit.setAttribute("aria-label", "Submit a note for " + fullName(record) + " on " + day(record.absence_date));
        submit.addEventListener("click", () => startNoteFor(record));
        actionWrap.append(submit);
      }
      actions.append(actionWrap);
      tr.append(attendance, linked, actions);
    }
    body.append(tr);
  });
  table.append(caption, head, body);
  $("records").replaceChildren(table);
}
async function refresh() {
  if (!state.parent) return;
  loadController?.abort();
  loadController = new AbortController();
  const signal = loadController.signal;
  const query = new URLSearchParams();
  for (const [key, id] of [["start_date", "start-date"], ["end_date", "end-date"], ["status", "status"], ["q", "search"]]) {
    if ($(id).value) query.set(key, $(id).value);
  }
  if ($("start-date").value && $("end-date").value && $("start-date").value > $("end-date").value) {
    document.querySelector(".records-panel").setAttribute("aria-busy", "false");
    state.absences = []; state.notes = []; render();
    showError("The start date must be on or before the end date.");
    return;
  }
  showError("");
  document.querySelector(".records-panel").setAttribute("aria-busy", "true");
  try {
    const [absenceData, noteData] = await Promise.all([
      api("/api/absences?" + query, { signal }), api("/api/notes?" + query, { signal })
    ]);
    if (signal.aborted) return;
    state.absences = absenceData.absences;
    state.notes = noteData.notes;
    render();
  } catch (error) {
    if (error.name !== "AbortError") {
      state.absences = []; state.notes = []; render();
      showError(error.message);
    }
  } finally {
    if (!signal.aborted) document.querySelector(".records-panel").setAttribute("aria-busy", "false");
  }
}
const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
function submitMethod() {
  return document.querySelector('input[name="submit-method"]:checked').value;
}
function updateSubmitFields() {
  const scan = submitMethod() === "scan";
  const doctor = $("submit-type").value === "doctor";
  $("submit-template-fields").hidden = scan;
  $("submit-scan-fields").hidden = !scan;
  $("submit-clinic-field").hidden = !doctor;
  $("submit-signer-label").textContent = doctor ? "Doctor or provider name" : "Parent or guardian name";
  $("submit-keep-file").hidden = !(scan && canKeepFile());
}
// When editing a scanned note, the parent may leave the file empty to keep it.
function canKeepFile() {
  return Boolean(state.editing) && state.editing.mime_type !== "text/plain";
}
function defaultSigner() {
  $("submit-signer").value = $("submit-type").value === "parent" && state.parent ? fullName(state.parent) : "";
}
function showSubmitError(message) {
  $("submit-error").textContent = message || "";
  $("submit-error").hidden = !message;
  if (message) $("submit-error").focus();
}
function showSubmitSuccess(note, editing) {
  const box = $("submit-success");
  const details = "Linked to " + dateList(note.linked_dates) + ". Review status: Pending.";
  const link = el("a", "text-button", "View submitted notes");
  link.href = "#notes";
  const result = editing?.correctionId ? " resubmitted." : editing ? " updated." : " submitted.";
  box.replaceChildren(el("strong", "", "Note " + note.note_id + result), el("p", "", details));
  if (editing) box.append(el("p", "", "The earlier version is saved in the note's history."));
  if (note.unmatched_dates.length) {
    box.append(el("p", "", "The school has no absence recorded on " + dateList(note.unmatched_dates) + ". Staff will see this when they review the note."));
  }
  box.append(link);
  box.hidden = false;
  // The message sits above the form, so bring it into view after a long scroll.
  box.focus();
}
function resetSubmitForm() {
  state.editing = null;
  $("submit-form").reset();
  $("submit-student").disabled = false;
  $("submit-type").disabled = false;
  $("submit-correction").hidden = true;
  $("submit-title").textContent = "New absence note";
  $("submit-intro").textContent = "Use fictional information only. The school reviews each note and sets the attendance status.";
  $("submit-button").textContent = "Submit note";
  $("cancel-edit").hidden = true;
  showSubmitError("");
  $("submit-success").hidden = true;
  updateSubmitFields();
  defaultSigner();
}
// F6: load a pending note into the submit form so the parent can change it.
function startEdit(note) {
  resetSubmitForm();
  const request = note.correction_request;
  state.editing = { note_id: note.note_id, mime_type: note.mime_type, correctionId: request?.review_id };
  const dates = note.claimed_dates.length ? note.claimed_dates : note.absence_dates;
  $("submit-student").value = String(note.student_id);
  $("submit-student").disabled = true;  // the child can't change; withdraw and resubmit instead
  $("submit-type").value = note.note_type;
  $("submit-type").disabled = Boolean(request);
  $("submit-start").value = dates[0];
  $("submit-end").value = dates[dates.length - 1];
  const scan = note.mime_type !== "text/plain";
  document.querySelector(`input[name="submit-method"][value="${scan ? "scan" : "template"}"]`).checked = true;
  const fields = note.template_fields || { signer: "", clinic: "", reason: "" };
  $("submit-signer").value = fields.signer;
  $("submit-clinic").value = fields.clinic;
  $("submit-reason").value = fields.reason;
  $("submit-keep-file").textContent = "Leave the file empty to keep " + note.filename + ".";
  $("submit-title").textContent = (request ? "Revise note " : "Edit note ") + note.note_id;
  $("submit-intro").textContent = request
    ? "Send the corrected note back to the school for review. The previous version stays in your history."
    : "You can change a note until the school reviews it. Your changes replace the current note, and the earlier version is saved in its history.";
  $("submit-correction").hidden = !request;
  $("submit-correction-comment").textContent = request?.comment || "";
  $("submit-button").textContent = request ? "Resubmit for review" : "Save changes";
  $("cancel-edit").hidden = false;
  updateSubmitFields();
  if ($("note-dialog").open) $("note-dialog").close();
  // pushState does not fire hashchange, so show the form now and move focus to it.
  if (location.hash !== "#submit") history.pushState(null, "", "#submit");
  setView();
  $("submit-title").focus();
}
function startNoteFor(absence) {
  resetSubmitForm();
  $("submit-student").value = String(absence.student_id);
  $("submit-start").value = absence.absence_date;
  $("submit-end").value = absence.absence_date;
  location.hash = "#submit";
}
function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1] || "");
    reader.onerror = () => reject(new Error("The file could not be read. Choose it again."));
    reader.readAsDataURL(file);
  });
}
function submissionProblem() {
  const start = $("submit-start").value;
  const end = $("submit-end").value;
  if (!$("submit-student").value) return "Choose a child.";
  if (!start || !end) return "Enter the first and last day missed.";
  if (start > end) return "The first day missed must be on or before the last day missed.";
  if (submitMethod() === "scan") {
    const file = $("submit-file").files[0];
    if (!file) return canKeepFile() ? "" : "Choose a PDF, PNG, or JPEG file.";
    if (file.size > MAX_UPLOAD_BYTES) return "The file must be 5 MB or smaller.";
    return "";
  }
  const doctor = $("submit-type").value === "doctor";
  if (!$("submit-signer").value.trim()) return doctor ? "Enter the doctor or provider name." : "Enter the parent or guardian name.";
  if (doctor && !$("submit-clinic").value.trim()) return "Enter the clinic name.";
  if (!$("submit-reason").value.trim()) return "Enter the reason for the absence.";
  return "";
}
async function submitNote(event) {
  event.preventDefault();
  $("submit-success").hidden = true;
  const problem = submissionProblem();
  showSubmitError(problem);
  if (problem) return;
  $("submit-button").disabled = true;
  try {
    const method = submitMethod();
    const editing = state.editing;
    const payload = {
      method,
      note_type: $("submit-type").value,
      start_date: $("submit-start").value,
      end_date: $("submit-end").value
    };
    if (!editing) payload.student_id = Number($("submit-student").value);
    if (method === "scan") {
      const file = $("submit-file").files[0];
      if (file) {  // when editing, no file means keep the current one
        payload.filename = file.name;
        payload.file_data = await fileToBase64(file);
      }
    } else {
      payload.signer = $("submit-signer").value;
      payload.clinic = $("submit-clinic").value;
      payload.reason = $("submit-reason").value;
    }
    let endpoint = "/api/notes";
    if (editing) endpoint += "/" + editing.note_id + (editing.correctionId ? "/resubmit" : "/edit");
    if (editing?.correctionId) payload.correction_review_id = editing.correctionId;
    const { note } = await post(endpoint, payload);
    resetSubmitForm();
    showSubmitSuccess(note, editing);
    await refresh();
  } catch (error) {
    showSubmitError(error.message);
  } finally { $("submit-button").disabled = false; }
}
function renderStaffStudents() {
  const data = state.staffData || { students: [], absences: [] };
  $("staff-student-count").textContent = data.students.length + (data.students.length === 1 ? " student" : " students");
  const counts = new Map();
  data.absences.forEach((absence) => counts.set(absence.student_id, (counts.get(absence.student_id) || 0) + 1));
  $("staff-students").replaceChildren(...data.students.map((student) => {
    const card = el("article", "staff-student-card");
    card.append(el("span", "avatar", initials(student)));
    const identity = el("span");
    identity.append(el("strong", "", fullName(student)), el("small", "", "Grade " + student.grade + " · " + student.campus_name));
    card.append(identity, el("span", "student-absence-count", (counts.get(student.student_id) || 0) + " absence days"));
    return card;
  }));
}
function renderStaffSummary() {
  const absences = state.staffData?.absences || [];
  const notes = new Map();
  absences.forEach((absence) => absence.notes.forEach((note) => notes.set(note.note_id, note)));
  const noteList = [...notes.values()];
  const stats = [
    ["Students", state.staffData?.students.length || 0, "In your assigned school", "home"],
    ["Absence days", absences.length, "School attendance records", "calendar"],
    ["Pending notes", noteList.filter((note) => note.review_status === "pending").length, "Awaiting a staff decision", "clock"],
    ["Needs correction", noteList.filter((note) => note.review_status === "needs_correction").length, "Sender action requested", "note"]
  ];
  $("staff-summary").replaceChildren(...stats.map(([label, count, caption, symbol]) => {
    const article = el("article", "stat");
    const top = el("div", "stat-top");
    top.append(el("span", "", label), icon(symbol));
    article.append(top, el("div", "stat-value", count), el("p", "stat-caption", caption));
    return article;
  }));
}
function renderStaffRecords() {
  const absences = [...(state.staffData?.absences || [])];
  $("staff-record-count").textContent = absences.length + (absences.length === 1 ? " absence day" : " absence days") + " in this view";
  $("staff-empty").hidden = absences.length > 0;
  $("staff-records").hidden = absences.length === 0;
  if (!absences.length) { $("staff-records").replaceChildren(); return; }
  const table = el("table");
  const caption = el("caption", "sr-only", "School absence records and linked note review status");
  const head = el("thead");
  const row = el("tr");
  ["ABSENCE DATE", "STUDENT", "ATTENDANCE STATUS", "LINKED NOTE REVIEW", "ACTION"].forEach((label) => {
    const th = el("th", "", label); th.scope = "col"; row.append(th);
  });
  head.append(row);
  const body = el("tbody");
  absences.forEach((absence) => {
    const tr = el("tr");
    tr.append(el("td", "date-cell", day(absence.absence_date)), studentCell(absence));
    const attendance = el("td"); attendance.append(badge(absence.status, attendanceLabels)); tr.append(attendance);
    const noteCell = el("td");
    const actionCell = el("td");
    const actions = el("div", "note-actions");
    if (absence.notes.length) {
      absence.notes.forEach((note) => {
        const noteLine = el("div", "staff-note-line");
        noteLine.append(el("span", "note-kind", (note.note_type === "doctor" ? "Doctor" : "Parent") + " note · " + (reviewLabels[note.review_status] || note.review_status)));
        const button = el("button", "view-button", "Review note " + note.note_id);
        button.type = "button";
        button.addEventListener("click", () => openStaffNote(note.note_id, button));
        actions.append(button);
        noteCell.append(noteLine);
      });
    } else {
      noteCell.append(el("span", "subtle", "No note linked"));
      actions.append(el("span", "subtle", "—"));
    }
    actionCell.append(actions);
    tr.append(noteCell, actionCell);
    body.append(tr);
  });
  table.append(caption, head, body);
  $("staff-records").replaceChildren(table);
}
function renderStaff() {
  renderStaffSummary();
  renderStaffRecords();
}
async function refreshStaff() {
  if (!state.staff) return;
  const start = $("staff-start").value;
  const end = $("staff-end").value;
  if (start && end && start > end) {
    showStaffError("The start date must be on or before the end date.");
    state.staffData = { students: [], absences: [] }; renderStaff(); return;
  }
  showStaffError("");
  const query = new URLSearchParams();
  for (const [key, id] of [["q", "staff-search"], ["start_date", "staff-start"], ["end_date", "staff-end"], ["attendance_status", "staff-attendance"], ["review_status", "staff-review"]]) {
    if ($(id).value) query.set(key, $(id).value);
  }
  $("staff-records").setAttribute("aria-busy", "true");
  try {
    state.staffData = await api("/api/staff/overview?" + query);
    $("staff-campus-banner").textContent = state.staffData.campus_names.join(" · ") || "School view";
    renderStaff();
  } catch (error) {
    state.staffData = { students: [], absences: [] }; renderStaff();
    showStaffError(error.message);
  } finally { $("staff-records").setAttribute("aria-busy", "false"); }
}
function showStaffError(message) {
  $("staff-error").textContent = message || "";
  $("staff-error").hidden = !message;
}
function noteSource(note) {
  if (note.provider) {
    return "Sent by provider account: " + note.provider.provider_name + ", " + note.provider.clinic +
      " (license " + note.provider.license_number + ").";
  }
  return note.note_type === "doctor" ? "Entered by a parent. The provider has not been verified." : "Entered by a parent.";
}
async function openStaffNote(id, button) {
  button.disabled = true;
  try {
    const { note } = await api("/api/staff/notes/" + id);
    $("staff-note-title").textContent = (note.note_type === "doctor" ? "Doctor" : "Parent") + " note · " + fullName(note);
    $("staff-note-meta").replaceChildren(
      badge(note.review_status, reviewLabels),
      el("p", "", "Note ID: " + note.note_id + " · Submitted: " + day(note.submitted_at)),
      el("p", "", "Student: " + fullName(note) + " · Grade " + note.grade)
    );
    if (note.review_status === "pending" && note.versions[0]?.change_type === "resubmitted") {
      $("staff-note-meta").append(el("p", "date-match", "Corrected note received"));
    }
    const schoolDates = new Map(note.absence_records.map((record) => [record.absence_date, record]));
    const allDates = [...new Set([...note.claimed_dates, ...note.absence_records.map((record) => record.absence_date)])].sort();
    const comparison = el("table");
    const tableHead = el("thead");
    const header = el("tr");
    ["DATE", "CLAIMED ON NOTE", "SCHOOL ATTENDANCE", "COMPARISON"].forEach((label) => {
      const th = el("th", "", label); th.scope = "col"; header.append(th);
    });
    tableHead.append(header);
    const tableBody = el("tbody");
    allDates.forEach((iso) => {
      const record = schoolDates.get(iso);
      const claimed = note.claimed_dates.includes(iso);
      const row = el("tr");
      row.append(el("td", "", day(iso)), el("td", "", claimed ? "Yes" : "No"));
      const attendance = el("td");
      attendance.append(record ? badge(record.status, attendanceLabels) : el("span", "subtle", "No attendance record"));
      row.append(attendance);
      row.append(el("td", claimed && record ? "date-match" : "date-missing",
        claimed && record ? "Date linked to a school record" :
          claimed ? "Note claims a date with no school record" : "School record not claimed by note"));
      tableBody.append(row);
    });
    comparison.append(tableHead, tableBody);
    $("staff-date-comparison").replaceChildren(comparison);
    const fileUrl = "/api/staff/notes/" + note.note_id + "/file";
    let preview;
    if (note.preview_text !== null) preview = el("pre", "", note.preview_text);
    else if (["image/png", "image/jpeg"].includes(note.mime_type)) {
      preview = el("img"); preview.src = fileUrl + "?view=1"; preview.alt = "Submitted note for " + fullName(note);
    } else {
      preview = el("iframe"); preview.src = fileUrl + "?view=1"; preview.title = "Submitted absence note PDF";
    }
    $("staff-note-preview").replaceChildren(preview);
    $("staff-note-source").textContent = noteSource(note);
    const history = note.review_history || [];
    $("staff-review-history").replaceChildren(...(history.length ? history.map((item) => {
      const li = el("li");
      li.append(el("strong", "", (reviewLabels[item.review_status] || item.review_status) + " · " +
        item.reviewer_fname + " " + item.reviewer_lname + " · " + when(item.reviewed_at)),
        el("p", "", item.comment));
      return li;
    }) : [el("li", "subtle", "No staff review has been recorded.")]));
    $("staff-version-history").replaceChildren(...versionItems(note.versions || [], "/api/staff/notes/" + note.note_id));
    const canReview = note.review_status === "pending";
    $("staff-correction-wait").hidden = note.review_status !== "needs_correction";
    $("staff-review-form").hidden = !canReview;
    $("staff-review-comment").value = "";
    $("staff-review-error").hidden = true;
    $("staff-review-form").dataset.noteId = note.note_id;
    $("staff-review-form").dataset.revision = note.revision;
    if (!$("staff-review-dialog").open) $("staff-review-dialog").showModal();
    if (canReview) $("staff-review-comment").focus();
  } catch (error) {
    showStaffError(error.message);
  } finally { button.disabled = false; }
}
// F6: list the saved earlier versions of a note, newest first, with a download link for each.
function versionItems(versions, noteUrl) {
  if (!versions.length) return [el("li", "subtle", "No changes since this note was submitted.")];
  return versions.map((version) => {
    const li = el("li");
    const action = { withdrawn: "Withdrawn", edited: "Edited", resubmitted: "Resubmitted" }[version.change_type];
    const description = { withdrawn: " as it was when withdrawn", edited: " as it was before the edit",
      resubmitted: " as it was before resubmission" }[version.change_type];
    li.append(el("strong", "", action + " by " + version.changed_by_fname + " " +
      version.changed_by_lname + " · " + when(version.changed_at)));
    li.append(el("p", "", "Saved copy: version " + version.version_number + description +
      " · " + (version.note_type === "doctor" ? "Doctor" : "Parent") + " note" +
      (version.claimed_dates.length ? " · " + dateList(version.claimed_dates) : "")));
    const link = el("a", "text-button", "Download version " + version.version_number);
    link.href = noteUrl + "/versions/" + version.version_number + "/file";
    link.download = version.filename;
    li.append(link);
    return li;
  });
}
function renderNoteChange(note) {
  $("withdraw-confirm").hidden = true;
  $("note-change-error").hidden = true;
  $("note-change-actions").hidden = !note.can_change;
  $("note-correction").hidden = !note.correction_request;
  $("note-correction-comment").textContent = note.correction_request?.comment || "";
  let text = "The school has reviewed this note, so it can no longer be changed.";
  if (note.can_change) text = "You can edit or withdraw this note until the school reviews it.";
  else if (note.review_status === "withdrawn") text = "This note was withdrawn. It is kept here for your records.";
  else if (note.review_status === "pending") text = note.submitted_by_you
    ? "This corrected note is waiting for staff review." : "Only the person who submitted this note can change it.";
  else if (note.correction_request) text = "The school is waiting for your corrected note.";
  else if (note.review_status === "needs_correction") text = "The school requested a correction from the original sender.";
  $("note-change-text").textContent = text;
}
async function openNote(id, button) {
  if (button) button.disabled = true;
  noteController?.abort();
  noteController = new AbortController();
  try {
    const { note } = await api("/api/notes/" + id, { signal: noteController.signal });
    state.currentNote = note;
    $("note-title").textContent = (note.note_type === "doctor" ? "Doctor" : "Parent") + " note · " + fullName(note);
    $("note-meta").replaceChildren(badge(note.review_status, reviewLabels), el("p", "", "Covers: " + dateList(note.absence_dates)), el("p", "", "Submitted: " + day(note.submitted_at)));
    const fileUrl = "/api/notes/" + note.note_id + "/file";
    let preview;
    if (note.preview_text !== null) preview = el("pre", "", note.preview_text);
    else if (["image/png", "image/jpeg"].includes(note.mime_type)) {
      preview = el("img"); preview.src = fileUrl + "?view=1"; preview.alt = "Submitted absence note for " + fullName(note);
    } else {
      preview = el("iframe"); preview.src = fileUrl + "?view=1"; preview.title = "Submitted absence note PDF";
    }
    $("note-preview").replaceChildren(preview);
    $("note-source").textContent = noteSource(note);
    $("download-note").href = fileUrl;
    $("download-note").download = note.filename;
    $("note-history").replaceChildren(...versionItems(note.versions, "/api/notes/" + note.note_id));
    renderNoteChange(note);
    if (!$("note-dialog").open) $("note-dialog").showModal();
  } catch (error) {
    if (error.name !== "AbortError") showError(error.message);
  } finally { if (button) button.disabled = false; }
}
async function withdrawCurrentNote() {
  const note = state.currentNote;
  if (!note) return;
  $("withdraw-yes").disabled = true;
  try {
    await post("/api/notes/" + note.note_id + "/withdraw");
    await openNote(note.note_id);  // reload to show the Withdrawn status and history
    await refresh();
  } catch (error) {
    $("note-change-error").textContent = error.message;
    $("note-change-error").hidden = false;
  } finally { $("withdraw-yes").disabled = false; }
}

// ---- F9: technical help requests ------------------------------------------
function statCards(stats) {
  return stats.map(([label, count, caption, symbol]) => {
    const article = el("article", "stat");
    const top = el("div", "stat-top");
    top.append(el("span", "", label), icon(symbol));
    article.append(top, el("div", "stat-value", count), el("p", "stat-caption", caption));
    return article;
  });
}
function showHelpError(message) {
  $("help-error").textContent = message || "";
  $("help-error").hidden = !message;
  if (message) $("help-error").focus();
}
async function loadSupport() {
  try {
    state.supportRequests = (await api("/api/support")).requests;
  } catch (error) {
    state.supportRequests = [];
    showHelpError(error.message);
  }
  renderSupport();
}
function renderSupport() {
  const requests = state.supportRequests;
  $("help-count").textContent = requests.length + (requests.length === 1 ? " request" : " requests");
  $("help-empty").hidden = requests.length > 0;
  $("help-list").hidden = requests.length === 0;
  $("help-list").replaceChildren(...requests.map((request) => {
    const card = el("article", "support-card");
    const top = el("div", "support-card-top");
    top.append(el("strong", "", request.subject), badge(request.status, supportStatusLabels));
    card.append(top, el("p", "subtle", supportCategoryLabels[request.category] + " · Sent " +
      when(request.created_at) + " · " + request.message_count +
      (request.message_count === 1 ? " message" : " messages")));
    if (request.last_author_role === "attendance_staff" && request.status !== "resolved") {
      card.append(el("span", "support-new", "Staff replied"));
    }
    const open = el("button", "view-button", "Open request ↗");
    open.type = "button";
    open.addEventListener("click", () => openSupport(request.request_id, open));
    card.append(open);
    return card;
  }));
}
async function sendHelpRequest(event) {
  event.preventDefault();
  $("help-success").hidden = true;
  const category = $("help-category").value;
  const subject = $("help-subject").value.trim();
  const message = $("help-message").value.trim();
  const problem = !category ? "Choose what you need help with." : !subject ? "Enter a subject." :
    !message ? "Describe the problem." : "";
  showHelpError(problem);
  if (problem) return;
  $("help-button").disabled = true;
  try {
    const { request } = await post("/api/support", { category, subject, message });
    $("help-form").reset();
    const box = $("help-success");
    box.replaceChildren(el("strong", "", "Request sent."),
      el("p", "", "Staff at " + request.campus_name + " will reply here. You can find it under Your help requests."));
    box.hidden = false;
    box.focus();
    await loadSupport();
  } catch (error) {
    showHelpError(error.message);
  } finally { $("help-button").disabled = false; }
}
async function openSupport(id, button) {
  const staff = Boolean(state.staff);
  if (button) button.disabled = true;
  try {
    const { request } = await api((staff ? "/api/staff/support/" : "/api/support/") + id);
    renderSupportDialog(request);
    if (!$("support-dialog").open) $("support-dialog").showModal();
    if (!$("support-reply-form").hidden) $("support-reply").focus();
  } catch (error) {
    if (staff) showStaffError(error.message); else showHelpError(error.message);
  } finally { if (button) button.disabled = false; }
}
function renderSupportDialog(request) {
  const staff = Boolean(state.staff);
  state.openSupport = request;
  $("support-title").textContent = request.subject;
  const meta = [badge(request.status, supportStatusLabels), el("p", "", supportCategoryLabels[request.category]),
    el("p", "", "Sent " + when(request.created_at) + " to " + request.campus_name)];
  if (staff) {
    meta.push(el("p", "", "From " + request.parent_fname + " " + request.parent_lname + " · " +
      request.parent_email + " · " + request.parent_phone));
  }
  $("support-meta").replaceChildren(...meta);
  $("support-thread").replaceChildren(...request.messages.map((message) => {
    const fromParent = message.author_role === "parent";
    const li = el("li", "support-message " + (fromParent ? "from-parent" : "from-staff"));
    const name = message.author_fname + " " + message.author_lname;
    const who = fromParent ? (staff ? name + " (parent)" : "You") : name + " (school staff)";
    li.append(el("strong", "", who + " · " + when(message.created_at)), el("p", "", message.body));
    return li;
  }));
  // Parents can't reply once staff resolve a request; staff can always reply or reopen.
  const closed = !staff && request.status === "resolved";
  $("support-reply-form").hidden = closed;
  $("support-closed").hidden = !closed;
  $("support-status-field").hidden = !staff;
  if (staff) $("support-status").value = request.status === "open" ? "in_progress" : request.status;
  $("support-reply").value = "";
  $("support-reply-error").hidden = true;
}
async function sendSupportReply(event) {
  event.preventDefault();
  const request = state.openSupport;
  if (!request) return;
  const staff = Boolean(state.staff);
  const message = $("support-reply").value.trim();
  if (!message) {
    $("support-reply-error").textContent = "Write a reply first.";
    $("support-reply-error").hidden = false;
    return;
  }
  const body = { message };
  if (staff) body.status = $("support-status").value;
  $("support-send").disabled = true;
  try {
    const data = await post((staff ? "/api/staff/support/" : "/api/support/") + request.request_id + "/messages", body);
    renderSupportDialog(data.request);
    if (staff) await refreshStaffSupport(); else await loadSupport();
  } catch (error) {
    $("support-reply-error").textContent = error.message;
    $("support-reply-error").hidden = false;
  } finally { $("support-send").disabled = false; }
}
function setStaffView() {
  state.staffView = location.hash.slice(1) === "staff-help" ? "staff-help" : "staff-overview";
  const help = state.staffView === "staff-help";
  $("staff-overview-area").hidden = help;
  $("staff-help").hidden = !help;
  $("staff-breadcrumb").textContent = help ? "Help requests" : "School overview";
  document.querySelectorAll("[data-staff-view]").forEach((link) => {
    const active = link.dataset.staffView === state.staffView;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  if (help) refreshStaffSupport();
}
async function refreshStaffSupport() {
  if (!state.staff) return;
  const query = new URLSearchParams();
  if ($("staff-help-status").value) query.set("status", $("staff-help-status").value);
  $("staff-help-records").setAttribute("aria-busy", "true");
  try {
    state.staffSupport = await api("/api/staff/support?" + query);
  } catch (error) {
    state.staffSupport = null;
    showStaffError(error.message);
  } finally { $("staff-help-records").setAttribute("aria-busy", "false"); }
  renderStaffSupport();
}
function renderStaffSupport() {
  const data = state.staffSupport || { requests: [], counts: { open: 0, in_progress: 0, resolved: 0 } };
  $("staff-help-count").textContent = data.counts.open;
  $("staff-help-count").hidden = !data.counts.open;
  $("staff-help-summary").replaceChildren(...statCards([
    ["Open", data.counts.open, "Waiting for a first reply", "clock"],
    ["In progress", data.counts.in_progress, "Staff have replied", "note"],
    ["Resolved", data.counts.resolved, "Closed requests", "check"]
  ]));
  const requests = data.requests;
  $("staff-help-records-count").textContent = requests.length + (requests.length === 1 ? " request" : " requests") + " in this view";
  $("staff-help-empty").hidden = requests.length > 0;
  $("staff-help-records").hidden = requests.length === 0;
  $("staff-help-records").replaceChildren(makeTable("Help requests from parents",
    ["RECEIVED", "PARENT", "TOPIC", "SUBJECT", "STATUS", "ACTION"],
    requests.map((request) => {
      const open = el("button", "view-button", "Open request " + request.request_id);
      open.type = "button";
      open.addEventListener("click", () => openSupport(request.request_id, open));
      return [when(request.created_at), request.parent_fname + " " + request.parent_lname,
        supportCategoryLabels[request.category], request.subject, badge(request.status, supportStatusLabels), open];
    })));
}
async function startPortal(session) {
  state.parent = session.user;
  state.staff = null;
  document.querySelector(".skip-link").href = "#main";
  $("staff-portal").hidden = true;
  const { children } = await api("/api/children");
  state.children = children;
  state.absences = []; state.notes = [];
  $("profile-name").textContent = fullName(state.parent);
  $("profile-avatar").textContent = initials(state.parent);
  $("submit-student").replaceChildren(new Option("Choose a child", ""), ...children.map((c) => new Option(fullName(c), c.student_id)));
  $("access-student").replaceChildren(...children.map((c) => new Option(fullName(c), c.student_id)));
  resetSubmitForm();
  clearFilters();
  state.supportRequests = [];
  $("help-form").reset();
  $("help-success").hidden = true;
  $("help-error").hidden = true;
  $("portal").hidden = false;
  setView();
  await refresh();
}
async function startStaffPortal(session) {
  state.staff = session.user;
  state.parent = null;
  document.querySelector(".skip-link").href = "#staff-main";
  state.children = [];
  state.absences = [];
  state.notes = [];
  $("portal").hidden = true;
  $("staff-name").textContent = fullName(state.staff);
  $("staff-avatar").textContent = initials(state.staff);
  $("staff-portal").hidden = false;
  $("staff-search").value = "";
  $("staff-start").value = "";
  $("staff-end").value = "";
  $("staff-attendance").value = "";
  $("staff-review").value = "";
  $("staff-help-status").value = "";
  setStaffView();
  await refreshStaff();
  // Load help requests on every start so the sidebar shows the open count.
  if (state.staffView !== "staff-help") await refreshStaffSupport();
}
async function loadCodes() {
  try {
    const { codes } = await api("/api/provider-codes");
    if (!codes.length) {
      $("access-codes").replaceChildren(el("p", "subtle", "No codes yet."));
      return;
    }
    const labels = { active: "Waiting for doctor", used: "Used", expired: "Expired", cancelled: "Cancelled" };
    $("access-codes").replaceChildren(makeTable("Doctor access codes", ["CHILD", "CREATED", "EXPIRES", "STATE", "ACTION"],
      codes.map((code) => {
        let action = el("span", "subtle", "—");
        if (code.state === "active") {
          action = el("button", "view-button", "Cancel code");
          action.type = "button";
          action.addEventListener("click", async () => {
            action.disabled = true;
            try {
              await post("/api/provider-codes/" + code.code_id + "/revoke");
              $("access-new").hidden = true;
              await loadCodes();
            } catch (error) { showAccessError(error.message); action.disabled = false; }
          });
        }
        return [fullName(code), timestamp(code.created_at), timestamp(code.expires_at), labels[code.state], action];
      })));
  } catch (error) { showAccessError(error.message); }
}
function showAccessError(message) {
  $("access-error").textContent = message || "";
  $("access-error").hidden = !message;
}
function timestamp(seconds) {
  return new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: "short" }).format(new Date(seconds * 1000));
}
// Cells may be text or elements. Text is always inserted as text, never HTML.
function makeTable(captionText, headings, rows) {
  const table = el("table");
  const head = el("thead");
  const headerRow = el("tr");
  headings.forEach((label) => { const th = el("th", "", label); th.scope = "col"; headerRow.append(th); });
  head.append(headerRow);
  const body = el("tbody");
  rows.forEach((cells) => {
    const tr = el("tr");
    cells.forEach((cell) => { const td = el("td"); td.append(cell); tr.append(td); });
    body.append(tr);
  });
  table.append(el("caption", "sr-only", captionText), head, body);
  return table;
}
function showPortalFor(role) {
  const ids = { parent: "portal", attendance_staff: "staff-portal", admin: "admin-portal", doctor: "doctor-portal" };
  Object.values(ids).forEach((id) => { $(id).hidden = id !== ids[role]; });
}
function showPasswordPage(forced) {
  document.querySelectorAll(".app-shell").forEach((shell) => { shell.hidden = true; });
  $("login").hidden = true;
  $("password-form").reset();
  $("password-error").hidden = true;
  $("password-intro").textContent = forced
    ? "You signed in with a temporary password. Choose your own to continue."
    : "Changing your password signs you out everywhere else.";
  $("password-cancel").textContent = forced ? "Sign out" : "Cancel";
  $("password-cancel").dataset.forced = forced ? "yes" : "";
  $("password-page").hidden = false;
  $("password-current").focus();
}
async function start() {
  const session = await api("/api/session");
  state.user = session.user;
  state.csrf = session.csrf_token;
  $("password-page").hidden = true;
  if (!session.user) { $("login").hidden = false; return; }
  $("login").hidden = true;
  if (session.user.must_change_password) { showPasswordPage(true); return; }
  document.querySelectorAll("[data-demo-inbox]").forEach((link) => {
    link.toggleAttribute("hidden", !session.user.demo_inbox);
  });
  showPortalFor(session.user.role);
  if (session.user.role === "parent") await startPortal(session);
  else if (session.user.role === "attendance_staff") await startStaffPortal(session);
  else if (session.user.role === "admin") await startAdminPortal(session);
  else await startDoctorPortal(session);
}
function showLoginError(message) {
  $("login-error").textContent = message || "";
  $("login-error").hidden = !message;
}
async function signOut() {
  try {
    await post("/api/logout");
    location.hash = "";
    location.reload();
  } catch (error) { alert(error.message); }
}
async function initialize() {
  const notice = sessionStorage.getItem("schoolnote-notice");
  sessionStorage.removeItem("schoolnote-notice");
  $("login-notice").textContent = notice || "";
  $("login-notice").hidden = !notice;
  try { await start(); }
  catch (error) { $("login").hidden = false; showLoginError(error.message); }
}
$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("login-form").querySelector("button");
  button.disabled = true;
  showLoginError("");
  $("login-notice").hidden = true;
  try {
    await post("/api/auth/login", { email: $("login-email").value, password: $("login-password").value });
    $("login-form").reset();
    await start();
  } catch (error) {
    $("login-password").value = "";
    showLoginError(error.message);
  } finally { button.disabled = false; }
});
$("password-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const show = (message) => { $("password-error").textContent = message; $("password-error").hidden = false; };
  if ($("password-new").value !== $("password-confirm").value) { show("The new passwords do not match."); return; }
  const button = $("password-form").querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    await post("/api/auth/password", { current_password: $("password-current").value, new_password: $("password-new").value });
    $("password-form").reset();
    await start();
  } catch (error) { show(error.message); }
  finally { button.disabled = false; }
});
$("password-cancel").addEventListener("click", async () => {
  if ($("password-cancel").dataset.forced) { await signOut(); return; }
  $("password-page").hidden = true;
  showPortalFor(state.user.role);
});
document.querySelectorAll('[data-action="sign-out"]').forEach((button) => button.addEventListener("click", signOut));
document.querySelectorAll('[data-action="password"]').forEach((button) => button.addEventListener("click", () => showPasswordPage(false)));
$("access-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("access-form").querySelector("button");
  button.disabled = true;
  showAccessError("");
  try {
    const result = await post("/api/provider-codes", { student_id: Number($("access-student").value) });
    $("access-new").replaceChildren(el("strong", "", "New code for " + $("access-student").selectedOptions[0].text),
      el("p", "secret-value", result.code),
      el("p", "", "Copy it now: it is not shown again. Expires " + timestamp(result.expires_at) + "."));
    $("access-new").hidden = false;
    $("access-new").focus();
    await loadCodes();
  } catch (error) { showAccessError(error.message); }
  finally { button.disabled = false; }
});
$("staff-filters").addEventListener("submit", (event) => { event.preventDefault(); refreshStaff(); });
for (const id of ["staff-start", "staff-end", "staff-attendance", "staff-review"]) $(id).addEventListener("change", refreshStaff);
$("staff-search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(refreshStaff, 250); });
$("staff-reset").addEventListener("click", () => {
  $("staff-filters").reset();
  refreshStaff();
});
$("close-staff-review").addEventListener("click", () => $("staff-review-dialog").close());
$("staff-review-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const decision = event.submitter?.value;
  const noteId = $("staff-review-form").dataset.noteId;
  const comment = $("staff-review-comment").value.trim();
  if (!decision || !comment) return;
  $("staff-review-form").setAttribute("aria-busy", "true");
  try {
    await post("/api/staff/notes/" + noteId + "/review", {
      review_status: decision, comment, revision: Number($("staff-review-form").dataset.revision)
    });
    $("staff-review-dialog").close();
    await refreshStaff();
  } catch (error) {
    $("staff-review-error").textContent = error.message;
    $("staff-review-error").hidden = false;
    $("staff-review-error").focus();
  } finally { $("staff-review-form").setAttribute("aria-busy", "false"); }
});
$("filters").addEventListener("submit", (event) => { event.preventDefault(); clearTimeout(searchTimer); refresh(); });
for (const id of ["start-date", "end-date", "status"]) $(id).addEventListener("change", refresh);
$("search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(refresh, 250); });
$("sort").addEventListener("change", render);
for (const id of ["reset-filters", "empty-reset"]) $(id).addEventListener("click", () => { clearTimeout(searchTimer); clearFilters(); refresh(); });
$("submit-form").addEventListener("submit", submitNote);
// F6: edit and withdraw from the note viewer.
$("edit-note").addEventListener("click", () => { if (state.currentNote) startEdit(state.currentNote); });
$("revise-note").addEventListener("click", () => { if (state.currentNote?.correction_request) startEdit(state.currentNote); });
$("withdraw-note").addEventListener("click", () => {
  $("note-change-actions").hidden = true;
  $("withdraw-confirm").hidden = false;
  $("withdraw-cancel").focus();
});
$("withdraw-cancel").addEventListener("click", () => {
  $("withdraw-confirm").hidden = true;
  $("note-change-actions").hidden = false;
  $("withdraw-note").focus();
});
$("withdraw-yes").addEventListener("click", withdrawCurrentNote);
$("cancel-edit").addEventListener("click", () => {
  const backTo = state.editing?.correctionId ? "#notes" : "#absences";
  resetSubmitForm();
  location.hash = backTo;
});
// F9: help requests for parents and staff.
$("help-form").addEventListener("submit", sendHelpRequest);
$("support-reply-form").addEventListener("submit", sendSupportReply);
$("close-support").addEventListener("click", () => $("support-dialog").close());
$("staff-help-status").addEventListener("change", refreshStaffSupport);
document.querySelectorAll('input[name="submit-method"]').forEach((radio) => radio.addEventListener("change", updateSubmitFields));
$("submit-type").addEventListener("change", () => { updateSubmitFields(); defaultSigner(); });
$("close-note").addEventListener("click", () => $("note-dialog").close());
$("note-dialog").addEventListener("click", (event) => {
  const r = $("note-dialog").getBoundingClientRect();
  if (event.target === $("note-dialog") && (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom)) $("note-dialog").close();
});
window.addEventListener("hashchange", setView);
document.addEventListener("DOMContentLoaded", initialize);
