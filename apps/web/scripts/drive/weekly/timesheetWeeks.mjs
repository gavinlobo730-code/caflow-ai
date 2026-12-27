/**
 * A WEEK OF TIME IS SENT, APPROVED OR SENT BACK (POST-B-325), driven in a browser against a stand-in server.
 *
 *   1. a member's week shows the server's days, totals and status; sending it asks first, names what is in it, and the button is gone once it waits; taking it
 *      back opens it again;
 *   2. the server's reason is shown where a week cannot be sent, and its note where it was sent back;
 *   3. an approver opens the week a notice names, sees who waits, reads a member's entries for exactly that week, approves with the time they read it at, and
 *      sends one back only with words; hours they may not see are a dash; a week changed since is refused in the server's words and the list is read again;
 *   4. a member who may not approve is offered no such tab, and the address does not open it for them.
 *
 * The weeks are the server's; the browser counts seven days either side and nothing else, so no scenario has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "timesheet-weeks";

const DAYS = ["21", "22", "23", "24", "25", "26", "27"].map((d) => `2026-12-${d}`);
const WORDS = { open: "Not sent yet", submitted: "Waiting for approval", approved: "Approved", returned: "Sent back" };

function myWeek(status, over = {}) {
  return { week_start: "2026-12-21", week_end: "2026-12-27", status, status_words: WORDS[status], note: null, decided_by_name: null, decided_at: null,
    submitted_at: status === "submitted" ? "2026-12-27T10:00:00+00:00" : null, minutes: 150, billable_minutes: 90, entries: 2, running: 0,
    days: DAYS.map((day) => ({ day, minutes: day.endsWith("22") ? 150 : 0, billable_minutes: day.endsWith("22") ? 90 : 0 })),
    can_submit: status === "open" || status === "returned", why_not: null, can_take_back: status === "submitted", ...over };
}

function asMember(env, permissions) {
  env.stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Executive", permissions }) });
}

const member = (user_id, name, status, over = {}) => ({ user_id, name, status, status_words: WORDS[status], submitted_at: status === "submitted" ? "2026-12-27T10:00:00+00:00" : null,
  decided_by_name: null, note: null, minutes: 480, billable_minutes: 420, unpriced: 0, can_approve: status === "submitted", can_send_back: status === "submitted" || status === "approved", why_not: null, ...over });

export const scenarios = [
  {
    id: "a-member-sends-a-week-and-takes-it-back",
    title: "Time, My week: the server's days and totals; sending asks first; the week waits; taking it back opens it again",
    async run(env) {
      const { page, stub } = env;
      asMember(env, { time_entry: ["read", "write"], client: ["read"] });
      let now = myWeek("open");
      const sent = [];
      stub.route({ method: "GET", re: /timesheets\/mine(\?|$)/, reply: (_r, _b, url) => { const w = url.searchParams.get("week"); return ok(w && w !== "2026-12-21" ? myWeek("open", { week_start: w, minutes: 0, entries: 0 }) : now); } });
      stub.route({ method: "POST", re: /timesheets\/mine\/submit$/, reply: (_r, body) => { sent.push(["submit", JSON.parse(body)]); now = myWeek("submitted"); return ok(now); } });
      stub.route({ method: "POST", re: /timesheets\/mine\/take-back$/, reply: (_r, body) => { sent.push(["take back", JSON.parse(body)]); now = myWeek("open"); return ok(now); } });
      await page.goto(`${env.base}/time/`, { waitUntil: "networkidle" });
      assert.equal(await page.getByRole("tab", { name: "Approve weeks" }).count(), 0, "a member who may not approve is offered the approver's list");
      await page.getByRole("tab", { name: "My week" }).click();
      const mine = page.locator("[data-my-week]");
      await mine.getByText("21 Dec 2026 to 27 Dec 2026").waitFor();
      assert.equal(await mine.locator("[data-week-total]").innerText(), "2h 30m");
      await mine.getByRole("button", { name: "Send for approval" }).click();
      const ask = page.getByRole("alertdialog").or(page.getByRole("dialog"));
      await ask.getByText(/2h 30m in 2 entries\./).waitFor();
      await ask.getByRole("button", { name: "Send for approval" }).click();
      await until(async () => /Waiting for approval, sent 27 Dec 2026/.test(await mine.locator("[data-week-status]").innerText()), "the week to wait");
      assert.equal(await mine.getByRole("button", { name: "Send for approval" }).count(), 0);
      await mine.getByRole("button", { name: "Take it back" }).click();
      await until(async () => /Not sent yet/.test(await mine.locator("[data-week-status]").innerText()), "the week to be open again");
      assert.deepEqual(sent, [["submit", { week_start: "2026-12-21" }], ["take back", { week_start: "2026-12-21" }]]);
      await mine.getByRole("button", { name: "The week before" }).click();
      await mine.locator('[data-week="2026-12-14"]').waitFor();
    },
  },
  {
    id: "a-week-that-cannot-be-sent-says-why-and-one-sent-back-says-what",
    title: "Time, My week: the server's reason beside a button that is off, and the approver's words on a week sent back",
    async run(env) {
      const { page, stub } = env;
      asMember(env, { time_entry: ["read", "write"] });
      stub.route({ method: "GET", re: /timesheets\/mine(\?|$)/, reply: () => ok(myWeek("returned", { note: "Tuesday was leave", decided_by_name: "Meera Iyer", can_submit: false, why_not: "A timer is still running in this week. Stop it first." })) });
      await page.goto(`${env.base}/time/?tab=week&week=2026-12-21`, { waitUntil: "networkidle" });
      const mine = page.locator("[data-my-week]");
      await mine.getByText("Meera Iyer sent this week back: Tuesday was leave").waitFor();
      await mine.getByText("A timer is still running in this week. Stop it first.").waitFor();
      assert.equal(await mine.getByRole("button", { name: "Send for approval" }).isDisabled(), true);
    },
  },
  {
    id: "an-approver-decides-the-week-as-it-was-read",
    title: "Time, Approve weeks: opened from a notice; a member's entries of that week; approve and send back carry what was read; hidden hours are a dash; a week changed since is refused and read again",
    async run(env) {
      const { page, stub } = env;
      asMember(env, { time_entry: ["read", "write", "approve"], client: ["read"] });
      let members = [member("u-1", "Asha Rao", "submitted"), member("u-2", "Ravi Shah", "submitted"),
        member("u-3", "Dev Nair", "submitted", { minutes: null, billable_minutes: null, can_approve: false, can_send_back: false, why_not: "This week has time for a client you are not assigned to." })];
      const reads = [], decided = [], listed = [];
      stub.route({ method: "GET", re: /timesheets\/team(\?|$)/, reply: (_r, _b, url) => { reads.push(url.searchParams.get("week")); return ok({ week_start: "2026-12-21", week_end: "2026-12-27", members, waiting: [{ week_start: "2026-12-14", count: 2 }, { week_start: "2026-12-21", count: 3 }], waiting_more: false }); } });
      let stale = false;
      stub.route({ method: "POST", re: /timesheets\/team\/decide$/, status: () => (stale ? 409 : 200), reply: (_r, body) => {
        const b = JSON.parse(body); decided.push(b);
        if (stale) return { detail: "This week changed since you opened it. Look at it again." };
        members = members.map((m) => (m.user_id === b.user_id ? member(m.user_id, m.name, b.decision === "approve" ? "approved" : "returned", { decided_by_name: "Meera Iyer", note: b.note }) : m));
        return ok({ user_id: b.user_id });
      } });
      stub.route({ method: "GET", re: /\/api\/time-entries\?/, reply: (_r, _b, url) => {
        if (!url.searchParams.get("user_id")) return ok({ entries: [], total: 0, returned: 0, has_more: false });
        listed.push(Object.fromEntries(url.searchParams));
        return ok({ entries: [{ id: "t-1", client_id: null, description: "GST returns", started_at: "2026-12-22T04:30:00+00:00", ended_at: "2026-12-22T12:30:00+00:00", duration_minutes: 480, is_billable: true }], total: 1, returned: 1, has_more: false });
      } });
      await page.goto(`${env.base}/time/?tab=team&week=2026-12-21`, { waitUntil: "networkidle" });
      const team = page.locator("[data-team-weeks]");
      const row = (id) => team.locator(`[data-member="${id}"]`);
      await row("u-1").waitFor();
      assert.equal(reads[0], "2026-12-21");
      await team.getByRole("button", { name: "week of 14 Dec 2026 (2)" }).waitFor();
      assert.match(await row("u-3").innerText(), /—[\s\S]*—/);
      await row("u-3").getByText("This week has time for a client you are not assigned to.").waitFor();
      assert.equal(await row("u-3").getByRole("button", { name: "Approve" }).count(), 0);

      await row("u-1").getByRole("button", { name: "Entries" }).click();
      await team.locator('[data-member-entries="u-1"]').getByText("GST returns").waitFor();
      assert.deepEqual(listed, [{ user_id: "u-1", date_from: "2026-12-21", date_to: "2026-12-27", limit: "200" }]);
      await row("u-1").getByRole("button", { name: "Approve" }).click();
      await row("u-1").getByText("by Meera Iyer").waitFor();

      await row("u-2").getByRole("button", { name: "Send back" }).click();
      const ask = page.getByRole("alertdialog").or(page.getByRole("dialog"));
      assert.equal(await ask.getByRole("button", { name: "Send back" }).isDisabled(), true, "a week can be sent back with no words");
      await ask.getByLabel("What is to be corrected").fill("Tuesday was leave");
      await ask.getByRole("button", { name: "Send back" }).click();
      await row("u-2").getByText("Tuesday was leave").waitFor();
      assert.deepEqual(decided, [
        { user_id: "u-1", week_start: "2026-12-21", decision: "approve", note: null, submitted_at: "2026-12-27T10:00:00+00:00" },
        { user_id: "u-2", week_start: "2026-12-21", decision: "return", note: "Tuesday was leave", submitted_at: "2026-12-27T10:00:00+00:00" }]);

      stale = true;
      const before = reads.length;
      await row("u-1").getByRole("button", { name: "Send back" }).click();
      await ask.getByLabel("What is to be corrected").fill("Look again");
      await ask.getByRole("button", { name: "Send back" }).click();
      await team.getByRole("alert").filter({ hasText: "This week changed since you opened it." }).waitFor();
      await until(async () => reads.length > before, "the list to be read again");
    },
  },
  {
    id: "the-address-does-not-open-a-tab-a-member-is-not-offered",
    title: "Time: a member who may not approve time lands on their own entries whatever the address asks for",
    async run(env) {
      const { page } = env;
      asMember(env, { time_entry: ["read", "write"] });
      await page.goto(`${env.base}/time/?tab=team`, { waitUntil: "networkidle" });
      await page.getByRole("tab", { name: "Time", exact: true }).waitFor();
      assert.equal(await page.getByRole("tab", { name: "Time", exact: true }).getAttribute("aria-selected"), "true");
      assert.equal(await page.locator("[data-team-weeks]").count(), 0);
    },
  },
];
