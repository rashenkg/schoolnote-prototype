"use strict";

// Healthcare provider portal: redeem a parent's code and send one document.
let doctorCode = "";
let doctorCorrection = null;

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
  $("doctor-keep-file").hidden = !doctorCorrection || doctorCorrection.mime_type === "text/plain";
}
function resetDoctorForm() {
  doctorCode = "";
  doctorCorrection = null;
  $("doctor-code-form").reset();
  $("doctor-note-form").reset();
  $("doctor-note-form").hidden = true;
  $("doctor-code-form").hidden = false;
  $("doctor-student").textContent = "";
  $("doctor-title").textContent = "Submit a document";
  $("doctor-correction").hidden = true;
  $("doctor-correction-comment").textContent = "";
  $("doctor-send").textContent = "Send to school";
  $("doctor-cancel").textContent = "Use another code";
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
      const actions = el("div", "button-row");
      actions.append(link);
      if (note.can_resubmit) {
        const revise = el("button", "view-button", "Revise and resubmit");
        revise.type = "button";
        revise.addEventListener("click", () => startDoctorCorrection(note.note_id, revise));
        actions.append(revise);
      }
      return [day(note.submitted_at), fullName(note), dateList(note.claimed_dates),
        badge(note.review_status, reviewLabels), note.review_comment || "—", actions];
    })));
}

async function startDoctorCorrection(noteId, button) {
  button.disabled = true;
  showDoctorError("");
  try {
    const { note } = await api("/api/doctor/notes/" + noteId + "/correction");
    resetDoctorForm();
    doctorCorrection = note;
    $("doctor-success").hidden = true;
    $("doctor-title").textContent = "Revise document " + note.note_id;
    $("doctor-student").textContent = "Student: " + fullName(note) + " · Grade " + note.grade;
    $("doctor-correction").hidden = false;
    $("doctor-correction-comment").textContent = note.correction_request.comment;
    $("doctor-start").value = note.claimed_dates[0] || "";
    $("doctor-end").value = note.claimed_dates[note.claimed_dates.length - 1] || "";
    $("doctor-reason").value = note.statement;
    const method = note.mime_type === "text/plain" ? "template" : "scan";
    document.querySelector(`input[name="doctor-method"][value="${method}"]`).checked = true;
    $("doctor-keep-file").textContent = "Leave the file empty to keep " + note.filename + ".";
    $("doctor-send").textContent = "Resubmit for review";
    $("doctor-cancel").textContent = "Cancel correction";
    $("doctor-code-form").hidden = true;
    $("doctor-note-form").hidden = false;
    updateDoctorFields();
    $("doctor-title").focus();
  } catch (error) {
    showDoctorError(error.message);
  } finally { button.disabled = false; }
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
  const correction = doctorCorrection;
  const start = $("doctor-start").value;
  const end = $("doctor-end").value;
  const file = $("doctor-file").files[0];
  let problem = "";
  if (!start || !end) problem = "Enter the first and last day missed.";
  else if (start > end) problem = "The first day missed must be on or before the last day missed.";
  else if (method === "scan" && !file && (!correction || correction.mime_type === "text/plain")) problem = "Choose a PDF, PNG, or JPEG file.";
  else if (method === "scan" && file && file.size > MAX_UPLOAD_BYTES) problem = "The file must be 5 MB or smaller.";
  else if (method === "template" && !$("doctor-reason").value.trim()) problem = "Enter the provider statement.";
  else if (!$("doctor-confirm").checked) problem = "Confirm the student and your authorization.";
  showDoctorError(problem);
  if (problem) return;
  $("doctor-send").disabled = true;
  try {
    const payload = { method, start_date: start, end_date: end };
    if (correction) payload.correction_review_id = correction.correction_request.review_id;
    else payload.code = doctorCode;
    if (method === "scan") {
      if (file) {
        payload.filename = file.name;
        payload.file_data = await fileToBase64(file);
      }
    } else payload.reason = $("doctor-reason").value;
    const endpoint = "/api/doctor/notes" + (correction ? "/" + correction.note_id + "/resubmit" : "");
    const { note } = await post(endpoint, payload);
    resetDoctorForm();
    $("doctor-success").replaceChildren(el("strong", "", "Document " + note.note_id +
      (correction ? " resubmitted." : " sent to the school.")),
      el("p", "", "It is waiting for attendance staff review."));
    $("doctor-success").hidden = false;
    $("doctor-success").focus();
    await loadDoctorNotes();
  } catch (error) { showDoctorError(error.message); }
  finally { $("doctor-send").disabled = false; }
});
