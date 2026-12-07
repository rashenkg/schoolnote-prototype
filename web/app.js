"use strict";

// All data comes from the Python API. No student records are hard-coded here.
const $ = (id) => document.getElementById(id);
const state = { user: null, csrf: null, parent: null, staff: null, children: [], absences: [], notes: [], staffData: null, view: "absences" };
const attendanceLabels = { excused: "Excused", pending: "Pending review", unexcused: "Unexcused" };
const reviewLabels = { accepted: "Approved", pending: "Pending", approved: "Approved", rejected: "Rejected", needs_correction: "Needs Correction" };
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
  const route = location.hash.slice(1);
  state.view = ["submit", "absences", "notes", "guide", "access"].includes(route) ? route : "absences";
  const titles = {
  submit: "Submit a note",
  absences: "Absence history",
  notes: "Submitted notes",
  guide: "Portal guide",
  access: "Doctor access"
};
$("breadcrumb").textContent = titles[state.view];
  $("record-area").hidden = ["guide", "submit", "access"].includes(state.view);
  $("guide").hidden = state.view !== "guide";
  $("submit").hidden = state.view !== "submit";
  $("access").hidden = state.view !== "access";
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
    ["Missing notes", state.absences.filter((a) => !a.notes.length).length, "Absences with no document", "note"]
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
      if (record.notes.length) {
        record.notes.forEach((note) => {
          const kind = el("span", "note-kind");
          kind.append(icon("note"), el("span", "", (note.note_type === "doctor" ? "Doctor" : "Parent") + " · " + reviewLabels[note.review_status]));
          linked.append(kind);
          actionWrap.append(viewButton(note));
        });
      } else {
        linked.append(el("span", "subtle", "No note attached"));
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
}
function defaultSigner() {
  $("submit-signer").value = $("submit-type").value === "parent" && state.parent ? fullName(state.parent) : "";
}
function showSubmitError(message) {
  $("submit-error").textContent = message || "";
  $("submit-error").hidden = !message;
  if (message) $("submit-error").focus();
}
function showSubmitSuccess(note) {
  const box = $("submit-success");
  const details = "Linked to " + dateList(note.linked_dates) + ". Review status: Pending.";
  const link = el("a", "text-button", "View submitted notes");
  link.href = "#notes";
  box.replaceChildren(el("strong", "", "Note " + note.note_id + " submitted."), el("p", "", details));
  if (note.unmatched_dates.length) {
    box.append(el("p", "", "The school has no absence recorded on " + dateList(note.unmatched_dates) + ". Staff will see this when they review the note."));
  }
  box.append(link);
  box.hidden = false;
  // The message sits above the form, so bring it into view after a long scroll.
  box.focus();
}
function resetSubmitForm() {
  $("submit-form").reset();
  showSubmitError("");
  $("submit-success").hidden = true;
  updateSubmitFields();
  defaultSigner();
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
    if (!file) return "Choose a PDF, PNG, or JPEG file.";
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
    const payload = {
      method,
      student_id: Number($("submit-student").value),
      note_type: $("submit-type").value,
      start_date: $("submit-start").value,
      end_date: $("submit-end").value
    };
    if (method === "scan") {
      const file = $("submit-file").files[0];
      payload.filename = file.name;
      payload.file_data = await fileToBase64(file);
    } else {
      payload.signer = $("submit-signer").value;
      payload.clinic = $("submit-clinic").value;
      payload.reason = $("submit-reason").value;
    }
    const { note } = await post("/api/notes", payload);
    resetSubmitForm();
    showSubmitSuccess(note);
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
        item.reviewer_fname + " " + item.reviewer_lname + " · " + day(item.reviewed_at.slice(0, 10))),
        el("p", "", item.comment));
      return li;
    }) : [el("li", "subtle", "No staff review has been recorded.")]));
    const terminal = ["approved", "accepted", "rejected"].includes(note.review_status);
    $("staff-review-form").hidden = terminal;
    $("staff-review-comment").value = "";
    $("staff-review-form").dataset.noteId = note.note_id;
    if (!$("staff-review-dialog").open) $("staff-review-dialog").showModal();
    $("staff-review-comment").focus();
  } catch (error) {
    showStaffError(error.message);
  } finally { button.disabled = false; }
}
async function openNote(id, button) {
  button.disabled = true;
  noteController?.abort();
  noteController = new AbortController();
  try {
    const { note } = await api("/api/notes/" + id, { signal: noteController.signal });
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
    if (!$("note-dialog").open) $("note-dialog").showModal();
  } catch (error) {
    if (error.name !== "AbortError") showError(error.message);
  } finally { button.disabled = false; }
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
  await refreshStaff();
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
    await post("/api/staff/notes/" + noteId + "/review", { review_status: decision, comment });
    $("staff-review-dialog").close();
    await refreshStaff();
  } catch (error) {
    showStaffError(error.message);
  } finally { $("staff-review-form").setAttribute("aria-busy", "false"); }
});
$("filters").addEventListener("submit", (event) => { event.preventDefault(); clearTimeout(searchTimer); refresh(); });
for (const id of ["start-date", "end-date", "status"]) $(id).addEventListener("change", refresh);
$("search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(refresh, 250); });
$("sort").addEventListener("change", render);
for (const id of ["reset-filters", "empty-reset"]) $(id).addEventListener("click", () => { clearTimeout(searchTimer); clearFilters(); refresh(); });
$("submit-form").addEventListener("submit", submitNote);
document.querySelectorAll('input[name="submit-method"]').forEach((radio) => radio.addEventListener("change", updateSubmitFields));
$("submit-type").addEventListener("change", () => { updateSubmitFields(); defaultSigner(); });
$("close-note").addEventListener("click", () => $("note-dialog").close());
$("note-dialog").addEventListener("click", (event) => {
  const r = $("note-dialog").getBoundingClientRect();
  if (event.target === $("note-dialog") && (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom)) $("note-dialog").close();
});
window.addEventListener("hashchange", setView);
document.addEventListener("DOMContentLoaded", initialize);
