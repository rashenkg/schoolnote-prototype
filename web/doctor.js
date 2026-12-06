"use strict";

// Healthcare provider portal: redeem a parent's code and send one document.
let doctorCode = "";

function showDoctorError(message) {
  $("doctor-error").textContent = message || "";
  $("doctor-error").hidden = !message;
  if (message) $("doctor-error").focus();
}
function doctorMethod() {
  return document.querySelector('input[name="doctor-method"]:checked').value;
}
function updateDoctorFields() {
  const scan = doctorMethod() === "scan";
  $("doctor-scan-field").hidden = !scan;
  $("doctor-reason-field").hidden = scan;
}
function resetDoctorForm() {
  doctorCode = "";
  $("doctor-code-form").reset();
  $("doctor-note-form").reset();
  $("doctor-note-form").hidden = true;
  $("doctor-code-form").hidden = false;
  $("doctor-student").textContent = "";
  updateDoctorFields();
}
async function loadDoctorNotes() {
  const { profile, notes } = await api("/api/doctor/notes");
  $("doctor-profile").textContent = "Sending as " + fullName(profile) + " · " + profile.clinic +
    " · License " + profile.license_number;
  $("doctor-count").textContent = notes.length + (notes.length === 1 ? " document" : " documents");
  if (!notes.length) {
    $("doctor-notes").replaceChildren(el("p", "empty-line subtle", "You have not sent any documents."));
    return;
  }
  $("doctor-notes").replaceChildren(makeTable("Your submitted documents",
    ["SENT", "STUDENT", "ABSENCE DATES", "REVIEW", "SCHOOL COMMENT", "DOCUMENT"],
    notes.map((note) => {
      const link = el("a", "view-button", "Download");
      link.href = "/api/doctor/notes/" + note.note_id + "/file";
      link.download = note.filename;
      return [day(note.submitted_at), fullName(note), dateList(note.claimed_dates),
        badge(note.review_status, reviewLabels), note.review_comment || "—", link];
    })));
}
async function startDoctorPortal(session) {
  $("doctor-name").textContent = fullName(session.user);
  $("doctor-avatar").textContent = initials(session.user);
  resetDoctorForm();
  showDoctorError("");
  try { await loadDoctorNotes(); }
  catch (error) { showDoctorError(error.message); }
}

document.querySelectorAll('input[name="doctor-method"]').forEach((radio) => radio.addEventListener("change", updateDoctorFields));
$("doctor-cancel").addEventListener("click", () => { resetDoctorForm(); showDoctorError(""); $("doctor-code").focus(); });
$("doctor-code-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("doctor-code-form").querySelector("button");
  button.disabled = true;
  showDoctorError("");
  $("doctor-success").hidden = true;
  try {
    const code = $("doctor-code").value;
    const { student } = await post("/api/doctor/lookup", { code });
    doctorCode = code;
    $("doctor-student").textContent = "Student: " + fullName(student) + " · Grade " + student.grade + " · " + student.campus_name;
    $("doctor-code-form").hidden = true;
    $("doctor-note-form").hidden = false;
    $("doctor-start").focus();
  } catch (error) { showDoctorError(error.message); }
  finally { button.disabled = false; }
});
$("doctor-note-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const method = doctorMethod();
  const start = $("doctor-start").value;
  const end = $("doctor-end").value;
  const file = $("doctor-file").files[0];
  let problem = "";
  if (!start || !end) problem = "Enter the first and last day missed.";
  else if (start > end) problem = "The first day missed must be on or before the last day missed.";
  else if (method === "scan" && !file) problem = "Choose a PDF, PNG, or JPEG file.";
  else if (method === "scan" && file.size > MAX_UPLOAD_BYTES) problem = "The file must be 5 MB or smaller.";
  else if (method === "template" && !$("doctor-reason").value.trim()) problem = "Enter the provider statement.";
  else if (!$("doctor-confirm").checked) problem = "Confirm the student and your authorization.";
  showDoctorError(problem);
  if (problem) return;
  $("doctor-send").disabled = true;
  try {
    const payload = { code: doctorCode, method, start_date: start, end_date: end };
    if (method === "scan") {
      payload.filename = file.name;
      payload.file_data = await fileToBase64(file);
    } else payload.reason = $("doctor-reason").value;
    const { note } = await post("/api/doctor/notes", payload);
    resetDoctorForm();
    $("doctor-success").replaceChildren(el("strong", "", "Document " + note.note_id + " sent to the school."),
      el("p", "", "It is waiting for attendance staff review."));
    $("doctor-success").hidden = false;
    $("doctor-success").focus();
    await loadDoctorNotes();
  } catch (error) { showDoctorError(error.message); }
  finally { $("doctor-send").disabled = false; }
});
