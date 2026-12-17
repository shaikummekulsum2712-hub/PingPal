/*
FILE: frontend/app.js
WHAT: Makes the page work: calls the API and draws what comes back.
WHY:  The browser is just another API client, like curl or Postman.
HOW:  fetch() for requests, the token goes in the Authorization header,
      and document.createElement / textContent to show data safely.
*/
const $ = (id) => document.getElementById(id);
let token = localStorage.getItem("pingpal_token");
const statusUser = new URLSearchParams(location.search).get("status");

async function api(path, method = "GET", body) {
  const response = await fetch("/api" + path, {
    method,
    headers: { "Content-Type": "application/json", ...(token && { Authorization: "Bearer " + token }) },
    body: body && JSON.stringify(body),
  });
  if (response.status === 401 && token) logout();
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.error || "Something went wrong");
  return data;
}

// textContent (never innerHTML), so a monitor name can't run code in someone's browser
function el(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

function toast(message) {
  $("toast").textContent = message;
  $("toast").classList.remove("hidden");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => $("toast").classList.add("hidden"), 3500);
}

function button(text, action) {
  const b = el("button", text, "ghost");
  b.onclick = async () => {
    try { await action(); } catch (error) { toast(error.message); }
  };
  return b;
}

function show(id) {
  ["welcome", "app", "status"].forEach((page) => $(page).classList.toggle("hidden", page !== id));
  $("logoutBtn").classList.toggle("hidden", id !== "app");
}

function logout() {
  localStorage.removeItem("pingpal_token");
  token = null;
  show("welcome");
}

function heading(monitor) {
  const row = el("div", "", "row");
  const state = monitor.is_up === null ? "waiting" : monitor.is_up ? "up" : "down";
  row.append(el("b", monitor.name), el("span", monitor.is_active === false ? "paused" : state, "pill " + state));
  return row;
}

const uptime = (value) => (value === null ? "no checks yet" : `${value}% up in 24h`);

async function drawDetails(monitor, box) {
  const [stats, checks, incidents] = await Promise.all([
    api(`/monitors/${monitor.id}/stats`),
    api(`/monitors/${monitor.id}/checks?limit=40`),
    api(`/monitors/${monitor.id}/incidents`),
  ]);
  const bars = el("div", "", "bars");
  const max = Math.max(1, ...checks.map((c) => c.response_ms || 0));
  checks.reverse().forEach((c) => {
    const bar = el("i", "", c.ok ? "" : "bad");
    bar.style.height = c.ok ? `${Math.max(8, (c.response_ms / max) * 100)}%` : "100%";
    bar.title = `${new Date(c.checked_at).toLocaleString()} · ${c.ok ? c.response_ms + " ms" : c.error}`;
    bars.append(bar);
  });
  const average = stats.average_ms === null ? "no timing yet" : `average ${stats.average_ms} ms, slowest ${stats.slowest_ms} ms`;
  box.replaceChildren(bars, el("p", `${stats.total_checks} checks, ${stats.failed_checks} failed, ${average}`, "small"),
    ...incidents.map((i) => el("p", `Down ${new Date(i.started_at).toLocaleString()} (${i.reason}) `
      + (i.ended_at ? `until ${new Date(i.ended_at).toLocaleTimeString()}` : "and still down"), "small")));
}

const openCards = new Set(); // which details stay open across refreshes

async function refresh() {
  if (!token || statusUser) return;
  const [me, monitors] = await Promise.all([api("/me"), api("/monitors")]);

  const cards = await Promise.all(monitors.map(async (m) => {
    const card = el("section", "", "card");
    const details = el("div");
    const actions = el("div", "", "row");
    actions.append(
      button(openCards.has(m.id) ? "Hide" : "Details", async () => {
        openCards.has(m.id) ? openCards.delete(m.id) : openCards.add(m.id);
        await refresh();
      }),
      button("Check now", async () => { await api(`/monitors/${m.id}/check`, "POST"); await refresh(); }),
      button(m.is_active ? "Pause" : "Resume", async () => {
        await api(`/monitors/${m.id}`, "PATCH", { is_active: !m.is_active }); await refresh();
      }),
      button("Delete", async () => {
        if (confirm(`Delete ${m.name}?`)) { await api(`/monitors/${m.id}`, "DELETE"); await refresh(); }
      }),
    );
    card.append(heading(m), el("p", `${m.url} · ${uptime(m.uptime_24h)}`, "small"), actions, details);
    if (openCards.has(m.id)) await drawDetails(m, details);
    return card;
  }));
  $("monitors").replaceChildren(...(cards.length ? cards : [el("p", "Nothing yet. Add your first link above.", "small")]));

  $("webhookState").textContent = me.has_webhook ? "Alerts are on." : "Alerts are off.";
  $("statusLink").href = $("statusLink").textContent = `${location.origin}/?status=${me.username}`;
}

async function drawStatus() {
  show("status");
  $("statusTitle").textContent = `${statusUser}'s status`;
  try {
    const monitors = await api(`/status/${encodeURIComponent(statusUser)}`);
    $("statusList").replaceChildren(...monitors.map((m) => {
      const card = el("section", "", "card");
      card.append(heading(m), el("p", uptime(m.uptime_24h), "small"));
      return card;
    }));
  } catch (error) { $("statusList").replaceChildren(el("p", error.message)); }
}

$("loginForm").onsubmit = async (event) => {
  event.preventDefault();
  const path = event.submitter?.name === "signup" ? "/auth/signup" : "/auth/login";
  try {
    const data = await api(path, "POST", { username: $("username").value.trim(), password: $("password").value });
    token = data.access_token;
    localStorage.setItem("pingpal_token", token);
    $("password").value = "";
    show("app");
    await refresh();
  } catch (error) { toast(error.message); }
};

$("addForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    await api("/monitors", "POST", {
      name: $("name").value.trim(), url: $("url").value.trim(),
      interval_seconds: Number($("interval").value), is_public: $("isPublic").checked,
    });
    $("addForm").reset();
    toast("Added. First check in a few seconds.");
    await refresh();
  } catch (error) { toast(error.message); }
};

$("webhookForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    await api("/me/webhook", "PUT", { url: $("webhook").value.trim() || null });
    $("webhook").value = "";
    await refresh();
    toast("Saved");
  } catch (error) { toast(error.message); }
};

$("testBtn").onclick = async () => {
  try { await api("/me/webhook/test", "POST"); toast("Sent. Look in Discord."); }
  catch (error) { toast(error.message); }
};

$("logoutBtn").onclick = () => { openCards.clear(); logout(); };

if (statusUser) drawStatus();
else {
  show(token ? "app" : "welcome");
  refresh().catch((error) => toast(error.message));
}
setInterval(() => (statusUser ? drawStatus() : refresh().catch(() => {})), 15000);
