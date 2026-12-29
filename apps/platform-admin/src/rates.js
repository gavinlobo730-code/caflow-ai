// The GST rate list's page (POST-B-107, POST-C-938): each entry of a rate notification, ticked by a person who has read it there.
//
// An entry nobody has ticked says nothing to any firm. The server holds every rule (which entries may be ticked, what a last day settles, what may
// be removed); this page shows the list 25 at a time and sends what was pressed. Text from the server is put on the page as text.

const $ = (id) => document.getElementById(id);
const STATES = [["to check", "To check"], ["open point", "With an open point"], ["checked", "Checked"], ["", "All"]];

export function ratesPage({ api, run, say, cell, labelCells, when }) {
  let page = 1;
  let shown = [];

  const day = (iso) => (iso ? new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${iso}T00:00:00Z`)) : "");
  const words = (n) => (n === 1 ? "1 entry" : `${n} entries`);
  const ticked = () => shown.filter((r) => { const box = $(`rate-${r.id}`); return box && box.checked; }).map((r) => r.id);

  function button(td, label, fn, danger = false) {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = label;
    if (danger) b.className = "danger";
    b.addEventListener("click", () => run(b, fn));
    td.appendChild(b);
  }

  async function endEntry(r, last) {
    if (!last) throw new Error("Choose the last day the entry is in force first.");
    await api(`/api/platform/gst-rates/${encodeURIComponent(r.id)}/end`, { method: "POST", body: { last_day: last } });
    say(`Schedule ${r.schedule} S. No. ${r.serial_no} ends on ${day(last)}.`);
    await read();
  }

  async function settle(r) {
    await api(`/api/platform/gst-rates/${encodeURIComponent(r.id)}/settle`, { method: "POST" });
    say(`Schedule ${r.schedule} S. No. ${r.serial_no} has no open point now. It still waits for its tick.`);
    await read();
  }

  async function remove(r) {
    await api(`/api/platform/gst-rates/${encodeURIComponent(r.id)}`, { method: "DELETE" });
    say(`Schedule ${r.schedule} S. No. ${r.serial_no} was taken off the list.`);
    await read();
  }

  async function mark(checked) {
    const ids = ticked();
    if (ids.length === 0) throw new Error("Tick the box of each entry you have read first.");
    const done = await api("/api/platform/gst-rates/mark", { method: "POST", body: { ids, checked } });
    say(checked ? `${words(done.marked)} marked as checked.` : `The check was taken off ${words(done.marked)}.`);
    await read();
  }

  function draw(data) {
    shown = data.rows || [];
    const c = data.counts || {};
    $("rates-counts").textContent = `${c.checked || 0} checked, ${c["to check"] || 0} to check, ${c["open point"] || 0} with an open point.`;
    const later = $("rates-later");
    later.replaceChildren();
    for (const n of data.unread_later || []) {
      const li = document.createElement("li");
      li.textContent = `${n.notification_no} (${n.dated}): ${n.says}`;
      later.appendChild(li);
    }
    const schedules = $("rates-schedule");
    if (schedules.options.length === 1) {
      for (const s of data.schedules || []) { const o = document.createElement("option"); o.value = s; o.textContent = `Schedule ${s}`; schedules.appendChild(o); }
    }
    const body = $("rates");
    body.replaceChildren();
    for (const r of shown) {
      const row = document.createElement("tr");
      const first = cell(row, "");
      first.textContent = "";
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox"; box.id = `rate-${r.id}`;
      box.disabled = r.state === "open point"; // it cannot be checked until the open point is settled, so "all on this page" leaves it out
      label.append(box, document.createTextNode(` ${r.schedule}, S. No. ${r.serial_no}`));
      first.appendChild(label);
      cell(row, r.codes_as_printed); cell(row, r.description); cell(row, r.rate);
      cell(row, `${day(r.effective_from)}${r.effective_to ? ` to ${day(r.effective_to)}` : ""}`);
      const state = cell(row, r.state === "checked" ? `Checked ${when(r.checked_at)} by ${r.checked_by_email}` : r.state === "open point" ? r.open_point : "To check");
      if (r.any_chapter) state.appendChild(Object.assign(document.createElement("p"), { className: "hint", textContent: "It reaches every code, so nothing is said to anybody until it is checked." }));
      const actions = cell(row, "");
      actions.textContent = "";
      const last = document.createElement("input");
      last.type = "date"; last.value = r.effective_to || ""; last.setAttribute("aria-label", `Last day of Schedule ${r.schedule} S. No. ${r.serial_no}`);
      actions.appendChild(last);
      button(actions, "Save its last day", () => endEntry(r, last.value));
      if (r.state === "open point") button(actions, "Nothing changes it", () => settle(r));
      if (r.added_by_email && r.state !== "checked") button(actions, "Remove", () => remove(r), true);
      body.appendChild(row);
    }
    labelCells(body);
    $("rates-page").textContent = `Page ${data.page} of ${data.pages}, ${words(data.total)}`;
    $("rates-back").disabled = data.page <= 1;
    $("rates-next").disabled = data.page >= data.pages;
    $("rates-all").checked = false;
  }

  async function read() {
    const q = new URLSearchParams({ page: String(page) });
    if ($("rates-state").value) q.set("state", $("rates-state").value);
    if ($("rates-schedule").value) q.set("schedule", $("rates-schedule").value);
    const code = $("rates-code").value.replace(/\D/g, "");
    if (code) q.set("code", code);
    draw(await api(`/api/platform/gst-rates?${q}`));
  }

  async function add(form) {
    const rate = $("rate-new-rate").value.trim();
    if (!/^\d{1,2}(\.\d{1,2})?$/.test(rate)) throw new Error("Type the whole rate as a percentage: 5, 18, 0.25.");
    const [whole, part = ""] = rate.split(".");
    await api("/api/platform/gst-rates", { method: "POST", body: {
      notification_no: $("rate-new-notification").value, notification_date: $("rate-new-dated").value, schedule: $("rate-new-schedule").value,
      serial_no: $("rate-new-serial").value, codes: $("rate-new-codes").value, description: $("rate-new-words").value,
      rate_bps: Number(whole) * 100 + Number(part.padEnd(2, "0")), effective_from: $("rate-new-from").value } });
    form.reset();
    say("The entry is on the list. It says nothing until it is checked.");
    await read();
  }

  function start() {
    const states = $("rates-state");
    for (const [value, text] of STATES) { const o = document.createElement("option"); o.value = value; o.textContent = text; states.appendChild(o); }
    const again = () => { page = 1; run(states, read); };
    for (const id of ["rates-state", "rates-schedule"]) $(id).addEventListener("change", again);
    $("rates-find").addEventListener("submit", (event) => { event.preventDefault(); again(); });
    $("rates-back").addEventListener("click", () => run($("rates-back"), () => { page -= 1; return read(); }));
    $("rates-next").addEventListener("click", () => run($("rates-next"), () => { page += 1; return read(); }));
    $("rates-all").addEventListener("change", () => { for (const r of shown) { const box = $(`rate-${r.id}`); if (!box.disabled) box.checked = $("rates-all").checked; } });
    $("rates-check").addEventListener("click", () => run($("rates-check"), () => mark(true)));
    $("rates-uncheck").addEventListener("click", () => run($("rates-uncheck"), () => mark(false)));
    $("rate-new").addEventListener("submit", (event) => { event.preventDefault(); run(event.submitter || $("rates-check"), () => add(event.target)); });
  }

  function clear() { shown = []; $("rates").replaceChildren(); page = 1; }

  return { start, read, clear };
}
