"use strict";

// Administrator portal: user accounts and the activity log.
const roleLabels = { admin: "Administrator", attendance_staff: "Attendance staff", parent: "Parent", doctor: "Doctor" };
const adminState = { users: [], campuses: [], students: [], editing: null };

function showAdminError(message) {
  $("admin-error").textContent = message || "";
  $("admin-error").hidden = !message;
}
function showTemporaryPassword(email, password) {
  const dismiss = el("button", "text-button", "I have copied it");
  dismiss.type = "button";
  dismiss.addEventListener("click", () => { $("admin-secret").replaceChildren(); $("admin-secret").hidden = true; });
  $("admin-secret").replaceChildren(
    el("strong", "", "Temporary password for " + email),
    el("p", "secret-value", password),
    el("p", "", "Give it to this person directly. It is shown only once and must be changed at first sign-in."),
    dismiss);
  $("admin-secret").hidden = false;
  $("admin-secret").focus();
}
function accountState(user) {
  if (!user.active) return "Disabled";
  if (user.locked) return "Locked";
  return user.must_change_password ? "Temporary password" : "Active";
}
function renderUsers() {
  const term = $("admin-search").value.trim().toLowerCase();
  const users = adminState.users.filter((u) => (fullName(u) + " " + u.email).toLowerCase().includes(term));
  $("admin-count").textContent = users.length + (users.length === 1 ? " account" : " accounts");
  $("admin-users").replaceChildren(makeTable("User accounts", ["NAME", "EMAIL", "ROLE", "STATE", "LAST SIGN-IN", "ACTION"],
    users.map((user) => {
      const button = el("button", "view-button", "Manage");
      button.type = "button";
      button.setAttribute("aria-label", "Manage " + user.email);
      button.addEventListener("click", () => openUser(user));
      return [fullName(user), user.email, roleLabels[user.role], accountState(user),
        user.last_login_at ? timestamp(user.last_login_at) : "Never", button];
    })));
}
async function loadUsers() {
  const [users, directory] = await Promise.all([api("/api/admin/users"), api("/api/admin/directory")]);
  adminState.users = users.users;
  adminState.campuses = directory.campuses;
  adminState.students = directory.students;
  renderUsers();
}
async function loadAudit() {
  const { entries } = await api("/api/admin/audit");
  $("admin-audit").replaceChildren(makeTable("Activity log", ["WHEN", "EVENT", "BY", "ACCOUNT", "DETAIL"],
    entries.map((e) => [timestamp(e.happened_at), e.action.replaceAll("_", " "), e.actor_email || "—",
      e.target_email || "—", e.detail || "—"])));
}
async function showAdminTab(tab) {
  document.querySelectorAll("[data-admin-tab]").forEach((button) => {
    const active = button.dataset.adminTab === tab;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  $("admin-users-view").hidden = tab !== "users";
  $("admin-audit-view").hidden = tab !== "audit";
  showAdminError("");
  try { await (tab === "users" ? loadUsers() : loadAudit()); }
  catch (error) { showAdminError(error.message); }
}
function checkboxes(container, items, selected) {
  $(container).replaceChildren(...items.map(([value, text]) => {
    const label = el("label", "check-row");
    const input = el("input");
    input.type = "checkbox";
    input.value = value;
    input.checked = selected.includes(value);
    label.append(input, el("span", "", text));
    return label;
  }));
}
function checkedValues(container) {
  return [...$(container).querySelectorAll("input:checked")].map((input) => Number(input.value));
}
function updateRoleFields() {
  const role = $("user-role").value;
  $("user-campuses-field").hidden = role !== "attendance_staff";
  $("user-students-field").hidden = role !== "parent";
  $("user-doctor-field").hidden = role !== "doctor";
}
function openUser(user) {
  adminState.editing = user;
  $("user-form").reset();
  $("user-error").hidden = true;
  $("user-dialog-title").textContent = user ? "Manage " + fullName(user) : "Add account";
  $("user-first").value = user?.user_fname || "";
  $("user-last").value = user?.user_lname || "";
  $("user-email").value = user?.email || "";
  $("user-phone").value = user?.user_phone || "";
  $("user-clinic").value = user?.clinic || "";
  $("user-license").value = user?.license_number || "";
  const self = user?.user_id === state.user.user_id;
  const staff = ["admin", "attendance_staff"];
  // Only administrator and attendance staff roles can be exchanged on an existing account.
  [...$("user-role").options].forEach((option) => {
    option.disabled = Boolean(user) && option.value !== user.role && !(staff.includes(user.role) && staff.includes(option.value));
  });
  $("user-role").value = user?.role || "attendance_staff";
  $("user-role").disabled = self;
  $("user-active").checked = user ? user.active : true;
  $("user-active").disabled = !user || self;
  $("user-reset").hidden = !user || self;
  checkboxes("user-campuses", adminState.campuses.map((c) => [c.campus_id, c.campus_name]), user?.campus_ids || []);
  checkboxes("user-students", adminState.students.map((s) => [s.student_id,
    fullName(s) + " · Grade " + s.grade + " · " + s.campus_name]), user?.student_ids || []);
  updateRoleFields();
  $("user-dialog").showModal();
}
function showUserError(message) {
  $("user-error").textContent = message;
  $("user-error").hidden = false;
  $("user-error").focus();
}
async function startAdminPortal(session) {
  $("admin-name").textContent = fullName(session.user);
  $("admin-avatar").textContent = initials(session.user);
  await showAdminTab("users");
}

document.querySelectorAll("[data-admin-tab]").forEach((button) =>
  button.addEventListener("click", () => showAdminTab(button.dataset.adminTab)));
$("admin-search").addEventListener("input", renderUsers);
$("admin-new").addEventListener("click", () => openUser(null));
$("close-user").addEventListener("click", () => $("user-dialog").close());
$("user-role").addEventListener("change", updateRoleFields);
$("user-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const user = adminState.editing;
  const payload = {
    first_name: $("user-first").value, last_name: $("user-last").value, email: $("user-email").value,
    phone: $("user-phone").value, role: $("user-role").value, active: $("user-active").checked,
    campus_ids: checkedValues("user-campuses"), student_ids: checkedValues("user-students"),
    clinic: $("user-clinic").value, license_number: $("user-license").value
  };
  $("user-save").disabled = true;
  try {
    const result = await post("/api/admin/users" + (user ? "/" + user.user_id : ""), payload);
    $("user-dialog").close();
    if (!user) showTemporaryPassword(result.account.email, result.temporary_password);
    await loadUsers();
  } catch (error) { showUserError(error.message); }
  finally { $("user-save").disabled = false; }
});
$("user-reset").addEventListener("click", async () => {
  const user = adminState.editing;
  if (!confirm("Reset the password for " + user.email + "? They will be signed out.")) return;
  $("user-reset").disabled = true;
  try {
    const result = await post("/api/admin/users/" + user.user_id + "/reset-password");
    $("user-dialog").close();
    showTemporaryPassword(user.email, result.temporary_password);
    await loadUsers();
  } catch (error) { showUserError(error.message); }
  finally { $("user-reset").disabled = false; }
});
