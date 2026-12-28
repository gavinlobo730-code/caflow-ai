// The platform administration site (POST-B-351). One page, no framework and no library: it signs in against the
// sign-in service's own HTTP interface and calls the API's platform routes, and nothing else.
//
// WHAT IT KEEPS: the session token in this page's memory and nowhere else (no cookie, no browser storage), so closing or
// reloading the tab signs out, and every visit needs the password AND the authenticator code (lock 4). Fifteen minutes
// without a click or a key also signs out. Text from the server is put on the page as text, never as markup.
//
// THE LOCKS ARE THE SERVER'S: this page cannot grant anything. The platform list, the second factor, the fresh code before
// a destructive action, the "belongs to no firm" rule and the mail on every sign-in and action are all asked by the API
// (core/platform_auth.py, services/platform_notice.py). What this page adds is asking for a code before each destructive
// action, so that the server's five-minute rule is always met.

import { ratesPage } from "./rates.js";

const CFG = window.PLATFORM_CONFIG || {};
const IDLE_MS = 15 * 60 * 1000;
const IST = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
});
const ACTION_WORDS = {
  platform_sign_in: "Signed in to these pages",
  platform_suspend: "Suspended a firm",
  platform_unsuspend: "Reopened a firm",
  platform_delete: "Deleted a firm (records kept)",
  platform_purge: "Permanently deleted a firm",
  platform_purge_requested: "Asked for a firm to be deleted permanently",
  platform_purge_cancelled: "Cancelled a permanent delete",
  platform_gst_rates_checked: "Checked entries of the GST rate list",
  platform_gst_rates_unchecked: "Took the check off entries of the GST rate list",
  platform_gst_rate_added: "Added an entry to the GST rate list",
  platform_gst_rate_ended: "Gave an entry of the GST rate list its last day",
  platform_gst_rate_settled: "Settled an open point on the GST rate list",
  platform_gst_rate_removed: "Removed an entry from the GST rate list",
  platform_firmless_rule_on: "An account that belongs to no firm was listed: accounts that belong to a firm are refused from now on",
};

let session = null; // { token, factorId, email }
let idleTimer = null;

const $ = (id) => document.getElementById(id);

function show(step) {
  for (const id of ["step-password", "step-code", "console"]) $(id).hidden = id !== step;
  const inside = step === "console";
  // Signed out, the page wears the product's front-door wash (the owner's choice of 15-11-2026, asked for here on 11-12-2026).
  document.body.classList.toggle("front-door", !inside);
  for (const id of ["sign-out", "who", "side", "menu-button"]) $(id).hidden = !inside;
  $("who").textContent = inside && session ? session.email : "";
  openMenu(false);
}

// ── the frame (POST-A-679): the side menu of the site's five parts, a drawer below 1024px ─────────────────────────────
// Below 1024px the menu sits off the window until the Menu button opens it, and is inert while it does, so the keyboard
// does not walk through links nobody can see. A link, the shade behind it or Escape closes it.
const NARROW = window.matchMedia("(max-width: 1023.98px)");

function openMenu(open) {
  const side = $("side");
  side.classList.toggle("open", open);
  $("side-backdrop").classList.toggle("open", open);
  $("side-backdrop").hidden = !open;
  $("menu-button").setAttribute("aria-expanded", String(open));
  side.inert = NARROW.matches && !open;
  if (open) side.querySelector("a").focus();
}

// ── one part at a time (POST-A-923, the owner, 27-12-2026 IST) ────────────────────────────────────────────────────────
// The address says which part is open: #part-platform, #part-firms, #part-purges, #part-rates, #part-activity, or #firm-<id> for one
// firm's people. An address that names none of them, and none at all, is the first part. The opened part's heading takes the
// keyboard, so a screen reader says where it is and Tab goes on from there; the browser's Back and Forward are the address
// changing, so they need nothing of their own.
let firmsById = new Map();
let peopleAsked = 0; // the people list asked for last, so an answer that comes after another firm was opened is dropped

function pageInAddress() {
  let name = "";
  try { name = decodeURIComponent(window.location.hash.slice(1)); } catch { name = ""; }
  if (name.startsWith("firm-")) {
    const firm = firmsById.get(name.slice("firm-".length));
    return firm ? { page: "firm", entry: "part-firms", firm } : { page: "part-firms", entry: "part-firms" };
  }
  const known = [...$("side").querySelectorAll("a[data-part]")].some((a) => a.dataset.part === name);
  const part = known ? name : "part-platform";
  return { page: part, entry: part };
}

/** Show the part the address names, and nothing else of the console. */
async function openPage() {
  if (!session || $("console").hidden) return;
  const { page, entry, firm } = pageInAddress();
  for (const section of $("console").querySelectorAll("section[data-page]")) section.hidden = section.dataset.page !== page;
  for (const a of $("side").querySelectorAll("a[data-part]")) {
    if (a.dataset.part === entry) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  const asked = ++peopleAsked;
  if (firm) {
    $("people-title").textContent = `People in ${firm.name}`;
    $("people-rows").replaceChildren();
  }
  const heading = $(firm ? "people-title" : page);
  document.title = `${heading.textContent} · Platform administration`;
  window.scrollTo(0, 0);
  heading.focus({ preventScroll: true });
  if (firm) await readPeople(firm, asked);
  if (page === "part-rates") await rates.read();
}

function frame() {
  $("menu-button").addEventListener("click", () => openMenu(!$("side").classList.contains("open")));
  $("side-backdrop").addEventListener("click", () => openMenu(false));
  for (const a of $("side").querySelectorAll("a")) {
    // Pressing the entry of the part already open changes no address, so it is opened here: the keyboard goes back to its top.
    a.addEventListener("click", () => { openMenu(false); if (a.hash === window.location.hash) opened(); });
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && $("side").classList.contains("open")) { openMenu(false); $("menu-button").focus(); }
  });
  NARROW.addEventListener("change", () => openMenu(false));
  // A message belongs to the part it was said on, so moving to another part clears it.
  const opened = () => {
    say(""); fail("");
    openPage().catch((e) => { if (e.message !== "signed out") fail(e.message); });
  };
  window.addEventListener("hashchange", opened);
}

// ── a phone's keyboard (the owner's phone check, 11-12-2026 IST) ───────────────────────────────────────────────────────
// The keyboard covers the bottom of the screen. The browser says how much is still visible above it; the page writes that as
// two values the confirmation sits between (--vv-top, --kb-room), and moves a box being typed in that is out of sight into
// the middle of what is left. The same rule as the product's lib/layout/keyboardRoom; on a laptop both stay 0px.
function keyboard() {
  const vv = window.visualViewport;
  if (!vv) return;
  const root = document.documentElement;
  const typing = () => {
    const el = document.activeElement;
    if (!el || !(el instanceof HTMLElement)) return null;
    if (el.tagName === "TEXTAREA" || el.isContentEditable) return el;
    return el.tagName === "INPUT" && !["button", "submit", "checkbox", "radio", "hidden"].includes(el.type) ? el : null;
  };
  const reveal = () => {
    const el = typing();
    if (!el) return;
    const box = el.getBoundingClientRect();
    if (box.bottom > vv.offsetTop + vv.height - 16 || box.top < vv.offsetTop + 16) el.scrollIntoView({ block: "center" });
  };
  const update = () => {
    const room = Math.round(window.innerHeight - vv.height - Math.max(0, vv.offsetTop));
    const open = Number.isFinite(room) && room >= 120;
    root.style.setProperty("--kb-room", `${open ? room : 0}px`);
    root.style.setProperty("--vv-top", `${open ? Math.max(0, Math.round(vv.offsetTop)) : 0}px`);
    if (open) reveal();
  };
  let settle = 0;
  vv.addEventListener("resize", update);
  vv.addEventListener("scroll", update);
  document.addEventListener("focusin", () => { clearTimeout(settle); settle = setTimeout(reveal, 320); });
  update();
}

/** "1 person was", "4 people were": what the server counted, as a person says it. */
function peopleWere(n) { return n === 1 ? "1 person was" : `${n} people were`; }

function say(text) { $("notice").textContent = text || ""; }
function fail(text) { $("error").textContent = text || ""; }

function when(stamp) {
  if (!stamp) return "—";
  const d = new Date(stamp);
  return Number.isNaN(d.getTime()) ? "—" : IST.format(d);
}

function cell(row, text) {
  const td = document.createElement("td");
  td.textContent = text === null || text === undefined || text === "" ? "—" : String(text);
  row.appendChild(td);
  return td;
}

// A firm's status is a chip in its state's colour; the words are the server's, put on the page as text.
function chip(td, status) {
  td.textContent = "";
  const span = document.createElement("span");
  span.className = `chip chip-${["active", "suspended", "deleted"].includes(status) ? status : "other"}`;
  span.textContent = status === null || status === undefined || status === "" ? "—" : String(status);
  td.appendChild(span);
}

// On a phone each row is a card and each cell is shown under its column's heading (style.css reads `data-label`).
// The headings are this page's own markup, never the server's, and they reach the cell as an attribute's text.
function labelCells(body) {
  const heads = [...body.closest("table").querySelectorAll("thead th")].map((th) => th.textContent);
  for (const row of body.rows) [...row.cells].forEach((td, i) => { td.dataset.label = heads[i] || ""; });
}

// ── the sign-in service ─────────────────────────────────────────────────────────────────────────────────────────────
async function auth(path, { method = "GET", body, token } = {}) {
  const res = await fetch(`${CFG.supabaseUrl}/auth/v1${path}`, {
    method,
    headers: {
      // The project's key goes in this header alone: Supabase's newer publishable key is refused as a bearer token (POST-A-893).
      apikey: CFG.supabaseAnonKey,
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
    credentials: "omit",
  });
  let data = {};
  try { data = await res.json(); } catch { data = {}; }
  if (!res.ok) {
    const words = data.msg || data.error_description || data.message || "";
    throw new Error(words ? `The sign-in service refused: ${words}` : `The sign-in service refused (HTTP ${res.status}).`);
  }
  return data;
}

async function verifyCode(code) {
  if (!/^[0-9]{6}$/.test(code || "")) throw new Error("The authenticator code is six digits.");
  const challenge = await auth(`/factors/${session.factorId}/challenge`, { method: "POST", token: session.token, body: {} });
  const verified = await auth(`/factors/${session.factorId}/verify`, {
    method: "POST", token: session.token, body: { challenge_id: challenge.id, code },
  });
  if (!verified.access_token) throw new Error("The sign-in service did not return a session after the code.");
  session.token = verified.access_token;
}

// ── the API ─────────────────────────────────────────────────────────────────────────────────────────────────────────
async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(`${CFG.apiUrl}${path}`, {
    method,
    headers: { Authorization: `Bearer ${session.token}`, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
    credentials: "omit",
  });
  let data = {};
  try { data = await res.json(); } catch { data = {}; }
  if (res.status === 401 || res.status === 404 && path === "/api/platform/stats") {
    signOut("This session is not accepted for the platform pages. Sign in again.");
    throw new Error("signed out");
  }
  if (!res.ok || data.success === false) {
    throw new Error(data.detail || data.error || `The server refused (HTTP ${res.status}).`);
  }
  return data.data;
}

// ── the console ─────────────────────────────────────────────────────────────────────────────────────────────────────
async function load() {
  const [stats, firms, activity, purges] = await Promise.all([api("/api/platform/stats"), api("/api/platform/firms"),
    api("/api/platform/activity"), api("/api/platform/purge-requests")]);
  // The permanent deletes still open: waiting for their 24 hours or a confirmation, under way, or stopped part-way (POST-A-700).
  const open = (purges && purges.open) || [];
  const asked = new Set(open.map((w) => w.firm_id));
  const dl = $("stats");
  dl.replaceChildren();
  for (const [label, key] of [["Firms", "total_firms"], ["Active", "active_firms"], ["Suspended", "suspended_firms"], ["Deleted", "deleted_firms"],
    ["People", "total_users"], ["Clients", "total_clients"]]) {
    const dt = document.createElement("dt"); dt.textContent = label;
    const dd = document.createElement("dd"); dd.textContent = stats && stats[key] !== undefined ? String(stats[key]) : "—";
    const card = document.createElement("div");
    card.append(dt, dd);
    dl.append(card);
  }
  firmsById = new Map((firms || []).map((f) => [String(f.id), f]));
  const body = $("firms");
  body.replaceChildren();
  for (const f of firms || []) {
    const row = document.createElement("tr");
    cell(row, f.name); cell(row, when(f.created_at)); cell(row, f.users); cell(row, f.clients);
    chip(cell(row, ""), f.status);
    const actions = cell(row, "");
    actions.textContent = "";
    const button = (label, fn) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = label;
      if (label.startsWith("Delete")) b.className = "danger";
      b.addEventListener("click", () => run(b, () => fn(f)));
      actions.appendChild(b);
    };
    button("People", openFirm);
    if (f.status === "active") button("Suspend", suspend);
    if (f.status === "suspended") button("Reopen", reopen);
    if (f.status !== "deleted") button("Delete", softDelete);
    // A firm whose permanent delete is already asked for is confirmed or cancelled under Permanent deletes, not asked for again,
    // and its row says so, because that list is on a page of its own.
    if (!asked.has(f.id)) button("Delete permanently", purge);
    else {
      const link = document.createElement("a");
      link.href = "#part-purges";
      link.textContent = "Permanent delete asked for";
      actions.appendChild(link);
    }
    body.appendChild(row);
  }
  labelCells(body);
  // THE PERMANENT DELETES ASKED FOR (POST-B-350): asked for, then 24 hours, then confirmed by an administrator; nothing is deleted
  // by itself. A confirmed delete runs in steps on the server (POST-A-700): the row says how far it has got, and the list refreshes
  // itself while one runs. One that stopped part-way says what it removed and is carried on with the firm's name typed again. The
  // server decides what is allowed and says each state in its own words.
  const purgeRows = $("purges");
  purgeRows.replaceChildren();
  for (const w of open) {
    const row = document.createElement("tr");
    cell(row, w.firm_name); cell(row, w.requested_by); cell(row, when(w.requested_at)); cell(row, w.state_words);
    const actions = cell(row, "");
    actions.textContent = "";
    // A confirmed delete waits thirty minutes before it begins and can be cancelled in them (POST-A-701); once due with nothing
    // begun (a restart), it is begun with the firm's name typed again.
    const choices = w.status === "waiting"
      ? [["Confirm the delete", confirmPurge, w.can_confirm_now], ["Cancel", cancelPurge, true]]
      : w.status === "scheduled"
        ? (w.can_begin_now ? [["Begin the delete", beginPurge, true], ["Cancel", cancelPurge, true]] : [["Cancel", cancelPurge, true]])
        : w.can_carry_on ? [["Carry on with the delete", carryOnPurge, true]] : [];
    if (choices.length === 0) actions.textContent = "Under way";
    for (const [label, fn, ready] of choices) {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = label; b.disabled = !ready;
      if (fn !== cancelPurge) b.className = "danger";
      if (!ready) b.title = `It can be confirmed from ${w.wipe_after_words}.`;
      b.addEventListener("click", () => run(b, () => fn(w)));
      actions.appendChild(b);
    }
    purgeRows.appendChild(row);
  }
  labelCells(purgeRows);
  // The count stands beside the menu entry, so an open delete is seen from every part.
  $("purges-count").textContent = open.length ? String(open.length) : "";
  $("purges-count").hidden = open.length === 0;
  $("purges-empty").hidden = open.length > 0;
  $("purges").closest(".table-card").hidden = open.length === 0;
  refreshWhileUnderWay(open.some((w) => w.under_way || w.status === "scheduled"));
  const log = $("activity");
  log.replaceChildren();
  for (const a of activity || []) {
    const row = document.createElement("tr");
    cell(row, when(a.at)); cell(row, ACTION_WORDS[a.action] || a.action); cell(row, a.firm_name); cell(row, a.by);
    cell(row, a.address);
    log.appendChild(row);
  }
  labelCells(log);
}

// While a permanent delete runs, the list is read again every few seconds so its progress and its end are seen without a reload.
let underWayTimer = null;
function refreshWhileUnderWay(running) {
  if (underWayTimer) { clearTimeout(underWayTimer); underWayTimer = null; }
  if (running) underWayTimer = setTimeout(() => { load().catch(() => {}); }, 4000);
}

const rates = ratesPage({ api, run, say, cell, labelCells, when });

async function run(button, fn) {
  if (button.disabled) return;
  button.disabled = true;
  fail(""); say("");
  try { await fn(); } catch (e) { if (e.message !== "signed out" && e.message !== "cancelled") fail(e.message); }
  finally { button.disabled = false; }
}

function openFirm(f) { window.location.hash = `firm-${encodeURIComponent(f.id)}`; }

async function readPeople(f, asked) {
  const people = await api(`/api/platform/firms/${encodeURIComponent(f.id)}/users`);
  if (asked !== peopleAsked) return;
  const rows = $("people-rows");
  rows.replaceChildren();
  for (const p of people || []) {
    const row = document.createElement("tr");
    cell(row, p.name); cell(row, p.email); cell(row, p.role); cell(row, p.status);
    rows.appendChild(row);
  }
  labelCells(rows);
}

function confirmAction({ title, text, go, reason = false, typedName = null, danger = false }) {
  return new Promise((resolve) => {
    const dialog = $("confirm");
    $("confirm-title").textContent = title;
    $("confirm-text").textContent = text;
    $("confirm-go").textContent = go;
    $("confirm-go").classList.toggle("danger", danger);
    $("confirm-reason-label").hidden = !reason;
    $("confirm-name-label").hidden = typedName === null;
    for (const id of ["confirm-reason", "confirm-name", "confirm-code"]) $(id).value = "";
    $("confirm-error").textContent = "";
    const done = (value) => { if (dialog.open) dialog.close(); resolve(value); };
    $("confirm-cancel").onclick = () => done(null);
    // Escape closes a modal dialog without a click: it is a cancel, or the action's button would stay disabled.
    dialog.oncancel = () => resolve(null);
    $("confirm-form").onsubmit = (event) => {
      event.preventDefault();
      const answer = { reason: $("confirm-reason").value.trim(), code: $("confirm-code").value.trim(), name: $("confirm-name").value };
      // Said inside the dialog: the page's own message line sits behind it.
      if (reason && !answer.reason) { $("confirm-error").textContent = "A reason is required."; return; }
      if (typedName !== null && $("confirm-name").value !== typedName) {
        $("confirm-error").textContent = "The name typed is not the firm's name exactly.";
        return;
      }
      done(answer);
    };
    dialog.showModal();
  });
}

async function withCode(answer, fn) {
  if (!answer) throw new Error("cancelled");
  await verifyCode(answer.code);
  return fn();
}

async function suspend(f) {
  const answer = await confirmAction({ title: `Suspend ${f.name}?`, go: "Suspend", reason: true,
    text: "Everyone in the firm is signed out and cannot sign in until it is reopened." });
  const r = await withCode(answer, () => api(`/api/platform/firms/${encodeURIComponent(f.id)}/suspend`, { method: "POST", body: { reason: answer.reason } }));
  say(`${f.name} was suspended; ${peopleWere(r.sessions_ended)} signed out.`);
  await load();
}

async function reopen(f) {
  const answer = await confirmAction({ title: `Reopen ${f.name}?`, go: "Reopen", text: "Its people can sign in again from now." });
  await withCode(answer, () => api(`/api/platform/firms/${encodeURIComponent(f.id)}/unsuspend`, { method: "POST" }));
  say(`${f.name} was reopened. Its people sign in again.`);
  await load();
}

async function softDelete(f) {
  const answer = await confirmAction({ title: `Delete ${f.name}?`, go: "Delete", danger: true,
    text: "The firm is closed and its people are signed out. Its records are kept." });
  const r = await withCode(answer, () => api(`/api/platform/firms/${encodeURIComponent(f.id)}`, { method: "DELETE" }));
  say(`${f.name} was deleted; ${peopleWere(r.sessions_ended)} signed out. Its records are kept.`);
  await load();
}

// A permanent delete is ASKED FOR here, and carried out only when an administrator confirms it after a 24-hour wait (POST-B-350).
// This page called the immediate delete the server removed on 3-12-2026, so the button answered "Not Found" (found 8-12-2026).
async function purge(f) {
  const answer = await confirmAction({ title: `Ask to delete ${f.name} permanently?`, go: "Ask for the permanent delete", typedName: f.name, danger: true,
    text: "Nothing is deleted now. The delete waits 24 hours and may be cancelled; after that an administrator confirms it, and only "
      + "then are the firm and all of its data removed, which cannot be undone. The database has no daily backup." });
  const made = await withCode(answer, () => api(`/api/platform/firms/${encodeURIComponent(f.id)}/purge-requests`,
    { method: "POST", body: { firm_name: answer.name } }));
  say(`The permanent delete of ${f.name} is asked for. It can be confirmed from ${made && made.wipe_after_words ? made.wipe_after_words : "24 hours from now"}, and cancelled before then, under Permanent deletes.`);
  await load();
}

async function confirmPurge(w) {
  const answer = await confirmAction({ title: `Permanently delete ${w.firm_name}?`, go: "Delete permanently", typedName: w.firm_name, danger: true,
    text: "This removes the firm and all of its data and cannot be undone. The database has no daily backup. The firm's people "
      + "are told it is erased in thirty minutes; it can still be cancelled until then, and then the delete runs in steps and this "
      + "page shows how far it has got." });
  const out = await withCode(answer, () => api(`/api/platform/purge-requests/${encodeURIComponent(w.id)}/confirm`,
    { method: "POST", body: { firm_name: answer.name } }));
  const at = out && out.erase_after_words ? out.erase_after_words : "in thirty minutes";
  say(`The permanent delete of ${w.firm_name} is confirmed and begins at ${at}. Its people have been told; it can be cancelled until then.`);
  await load();
}

// A confirmed delete whose thirty minutes have passed with nothing begun (the server restarted under its timer) is begun here: the
// same confirmation, the name typed again, no second wait (POST-A-701).
async function beginPurge(w) {
  const answer = await confirmAction({ title: `Begin deleting ${w.firm_name} now?`, go: "Begin the delete", typedName: w.firm_name, danger: true,
    text: "This delete was confirmed and its thirty minutes are up. It removes the firm and all of its data and cannot be undone." });
  await withCode(answer, () => api(`/api/platform/purge-requests/${encodeURIComponent(w.id)}/confirm`,
    { method: "POST", body: { firm_name: answer.name } }));
  say(`The permanent delete of ${w.firm_name} has begun; the list below shows how far it has got.`);
  await load();
}

// A delete that stopped part-way (the server said so in words) is finished from where it stopped: the same confirmation, the name
// typed again, no second wait (POST-A-700).
async function carryOnPurge(w) {
  const answer = await confirmAction({ title: `Carry on deleting ${w.firm_name}?`, go: "Carry on with the delete", typedName: w.firm_name, danger: true,
    text: "Part of this firm's data has already been removed. This finishes the delete from where it stopped, and cannot be undone." });
  await withCode(answer, () => api(`/api/platform/purge-requests/${encodeURIComponent(w.id)}/confirm`,
    { method: "POST", body: { firm_name: answer.name } }));
  say(`The permanent delete of ${w.firm_name} is carrying on; the list below shows how far it has got.`);
  await load();
}

async function cancelPurge(w) {
  const answer = await confirmAction({ title: `Cancel the permanent delete of ${w.firm_name}?`, go: "Cancel the delete",
    text: "The firm stays as it is. The request is kept on the record, with who cancelled it and when." });
  await withCode(answer, () => api(`/api/platform/purge-requests/${encodeURIComponent(w.id)}/cancel`, { method: "POST" }));
  say(`The permanent delete of ${w.firm_name} was cancelled.`);
  await load();
}

// ── a first authenticator, for the dedicated account that belongs to no firm and so never sees the product's settings ──
// Offered only to an account the server says is on the platform list (GET /api/platform/me answers that without the
// second factor and is not a platform visit). The secret is shown as text to type into an authenticator app: a picture
// of it would need the page to accept data: images, which its Content-Security-Policy does not.
async function enrol() {
  const res = await fetch(`${CFG.apiUrl}/api/platform/me`, { headers: { Authorization: `Bearer ${session.token}` }, credentials: "omit" });
  let me = {};
  try { me = (await res.json()).data || {}; } catch { me = {}; }
  if (!res.ok || !me.is_platform_admin) {
    signOut("This account is not on the platform list.");
    return;
  }
  const created = await auth("/factors", { method: "POST", token: session.token,
    body: { factor_type: "totp", friendly_name: `platform ${new Date().toISOString()}` } });
  session.factorId = created.id;
  $("enrol-secret").textContent = ((created.totp && created.totp.secret) || "").replace(/(.{4})/g, "$1 ").trim();
  $("enrol-hint").hidden = false;
  show("step-code");
  $("code").focus();
}

// ── signing in and out ──────────────────────────────────────────────────────────────────────────────────────────────
function signOut(reason) {
  const token = session && session.token;
  session = null;
  clearTimeout(idleTimer);
  for (const id of ["firms", "people-rows", "purges", "activity", "stats"]) $(id).replaceChildren();
  rates.clear();
  $("people-title").textContent = "";
  $("purges-count").hidden = true;
  firmsById = new Map();
  peopleAsked += 1;
  document.title = "Platform administration";
  // scope=local: only this session ends, so an account that is also used elsewhere is not signed out there.
  if (token) auth("/logout?scope=local", { method: "POST", token }).catch(() => {});
  show("step-password");
  say(reason || "Signed out.");
}

function touch() {
  if (!session) return;
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => signOut("Signed out after fifteen minutes without activity."), IDLE_MS);
}

function start() {
  if (!CFG.apiUrl || !CFG.supabaseUrl || !CFG.supabaseAnonKey) {
    fail("This site was built without its settings, so it cannot sign anybody in.");
    return;
  }
  frame();
  rates.start();
  keyboard();
  show("step-password");
  for (const kind of ["click", "keydown"]) document.addEventListener(kind, touch);
  $("sign-out").addEventListener("click", () => signOut());

  $("password-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    fail(""); say("");
    const button = event.submitter;
    if (button) button.disabled = true;
    try {
      const email = $("email").value.trim();
      const signedIn = await auth("/token?grant_type=password", { method: "POST", body: { email, password: $("password").value } });
      $("password").value = "";
      const user = await auth("/user", { token: signedIn.access_token });
      const factor = (user.factors || []).find((x) => x.factor_type === "totp" && x.status === "verified");
      session = { token: signedIn.access_token, factorId: factor ? factor.id : null, email };
      if (!factor) {
        await enrol();
        return;
      }
      show("step-code");
      $("code").focus();
    } catch (e) {
      fail(e.message);
    } finally {
      if (button) button.disabled = false;
    }
  });

  $("code-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    fail("");
    const button = event.submitter;
    if (button) button.disabled = true;
    try {
      await verifyCode($("code").value.trim());
      $("code").value = "";
      $("enrol-hint").hidden = true;
      $("enrol-secret").textContent = "";
      show("console");
      touch();
      await openPage();
      await load();
      // An address that names a firm can be answered only once the firms are read.
      if (pageInAddress().firm) await openPage();
    } catch (e) {
      if (e.message !== "signed out") fail(e.message);
    } finally {
      if (button) button.disabled = false;
    }
  });
}

start();
