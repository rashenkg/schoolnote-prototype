"use strict";
const element = (id) => document.getElementById(id);

async function request(path, options = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...options });
  return { response, body: await response.json() };
}

async function loadChildren() {
  const { response, body } = await request("/api/children");
  if (!response.ok) throw new Error(body.error);
  element("student").replaceChildren(new Option("All linked children", ""),
    ...body.children.map((child) => new Option(
      `${child.student_fname} ${child.student_lname}`, child.student_id)));
}

async function signIn(userId) {
  element("message").hidden = true;
  try {
    const { response, body } = await request("/api/demo/login", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: userId, role: "parent" })
    });
    if (!response.ok) throw new Error(body.error);
    element("session").textContent = userId === 1 ? "Active demo parent: Maria Bennett" : "Active demo parent: Daniel Reed";
    await loadChildren();
  } catch (error) { showError(error.message); }
}

function showError(message) {
  element("message").textContent = message;
  element("message").hidden = false;
}

async function runQuery(kind, path, key) {
  element(`${kind}-route`).textContent = `GET ${path}`;
  const { response, body } = await request(path);
  const count = response.ok ? ` · ${body[key].length} ${key}` : " · Request rejected";
  element(`${kind}-status`).textContent = `HTTP ${response.status}${count}`;
  element(`${kind}-status`).className = `status ${response.ok ? "success" : "error"}`;
  element(`${kind}-json`).textContent = JSON.stringify(body, null, 2);
}

element("maria").addEventListener("click", () => signIn(1));
element("daniel").addEventListener("click", () => signIn(2));
element("query-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  element("message").hidden = true;
  const query = new URLSearchParams();
  for (const [name, id] of [["student_id", "student"], ["start_date", "from"], ["end_date", "to"]]) {
    if (element(id).value) query.set(name, element(id).value);
  }
  const suffix = query.size ? `?${query}` : "";
  try {
    await Promise.all([runQuery("absence", `/api/absences${suffix}`, "absences"),
      runQuery("note", `/api/notes${suffix}`, "notes")]);
  } catch (error) { showError(error.message); }
});

(async () => {
  try {
    const { response, body } = await request("/api/session");
    if (!response.ok) throw new Error(body.error);
    if (body.parent) {
      element("session").textContent = `Active demo parent: ${body.parent.user_fname} ${body.parent.user_lname}`;
      await loadChildren();
    } else {
      element("session").textContent = "Choose a demo parent to continue";
    }
  } catch (error) { showError(error.message); }
})();
