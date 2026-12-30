/**
 * PREPARE RETURNS (POST-B-328): one return for every client on one page, in a real browser. Several are prepared one client after another and a refusal stays on its own row; each
 * return is approved and recorded as filed by a press of its own; a pasted list is read and every line recorded by its own press; a reader is offered no step.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { expectWrites, sameTickDouble, until } from "../kit.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "returns-desk";

const STATES = { not_prepared: "Not prepared", draft: "To look at", ready: "Ready to approve", approved: "Approved, not filed", filed: "Filed", not_owed: "Not required" };
const STEPS = { not_prepared: ["prepare"], draft: ["prepare"], ready: ["prepare", "approve"], approved: ["record"], filed: [], not_owed: [] };
const GSTINS = ["27AAACA1001K1Z5", "27AAACB1002K1Z3", "27AAACC1003K1Z1", "27AAACD1004K1ZX", "27AAACE1005K1ZV"];

export const deskRow = (n, name, state, over = {}) => ({
  key: `c${n}:${GSTINS[n - 1]}`, client_id: `client-${n}`, client_name: name, known_as: [name], identifiers: [GSTINS[n - 1]], form: "gstr1", form_label: "GSTR-1", forms: ["gstr1"],
  return_id: state === "not_prepared" ? null : `r${n}`, state, state_label: STATES[state], only_on_the_calendar: false, steps: STEPS[state], figures: state === "not_prepared" ? [null, null] : [10000000 * n, 1800000 * n],
  notes: [], left_out: null, due_date: "2026-10-11", overdue: false, on_the_calendar: true, reference: null, filed_on: null, period_label: "September 2026", gstin: GSTINS[n - 1], period: "092026", ...over,
});
export const deskPage = (rows, over = {}) => ({
  period_label: "September 2026", figure_labels: ["Taxable value", "Tax"], beside: ["1 registration files every quarter: the return is listed under the quarter's last month, September 2026."],
  counts: Object.fromEntries(Object.keys(STATES).map((s) => [s, rows.filter((r) => r.state === s).length])), state_labels: STATES, total: rows.length, matching: rows.length, limit: 200, offset: 0, rows, ...over,
});
export const PARTNERS_PAIRS = { gst: ["read", "compute", "approve"], tds: ["read", "write", "compute", "approve"], mca: ["read", "write", "approve"], compliance: ["read", "write"] };

/** Prepare returns, with `rows()` read again each time the page asks. Answers how often it asked. */
export async function atTheDesk(env, rows, { path = "/deadlines/returns/", permissions = PARTNERS_PAIRS, page: over = {} } = {}) {
  const { page, stub } = env;
  const asked = [];
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions }) });
  stub.route({ method: "GET", re: /api\/returns-desk\/(gst|tds|mca)\?/, reply: (req) => { asked.push(req.url); return ok(deskPage(rows(), over)); } });
  await page.goto(`${env.base}${path}`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "Prepare returns" }).waitFor();
  return asked;
}

const lineOf = (page, name) => page.locator("tbody tr").filter({ has: page.getByRole("link", { name, exact: true }) });

export const scenarios = [
  {
    id: "several-are-prepared-one-client-after-another-and-a-refusal-stays-on-its-row",
    title: "Prepare returns > GSTR-1: the ones not prepared are chosen together and built one client at a time, a refusal is said on its own row, and the list is read again",
    async run(env) {
      const { page, stub } = env;
      const BUILD = /api\/gst-workspace\/gstr1\/build$/;
      const now = [deskRow(1, "Asha Traders", "not_prepared"), deskRow(2, "Bina Stores", "not_prepared"), deskRow(3, "Chetan Foods", "not_prepared"), deskRow(4, "Divya Mills", "approved")];
      stub.route({ method: "POST", re: BUILD, delay: 200, reply: (_req, raw) => {
        const i = now.findIndex((r) => r.gstin === JSON.parse(raw).gstin);
        now[i] = i === 2 ? deskRow(3, "Chetan Foods", "draft", { left_out: "The last build left something out of the file. Prepare it again, or open the return, to see what." }) : deskRow(i + 1, now[i].client_name, "ready");
        return ok({ saved: { id: `r${i + 1}` }, payload_gaps: i === 2 ? [{ kind: "x", reference_no: "INV-7", reason: "The unit is not recorded." }] : [] });
      } });
      const asked = await atTheDesk(env, () => now);
      assert.match(asked[0], /form=gstr1&period=092026/, "the page did not start at the last month that has ended");
      assert.equal(await lineOf(page, "Divya Mills").getByRole("checkbox").count(), 0, "a return that is approved was offered to be prepared with the others");
      await page.getByRole("button", { name: "Choose all not prepared (3)" }).click();
      await page.getByRole("button", { name: "Prepare chosen (3)" }).click();
      await page.getByRole("status").filter({ hasText: /^Preparing \d of 3: / }).waitFor();
      assert.equal(await page.getByLabel("Month", { exact: true }).isDisabled(), true, "the month could be changed while returns were being prepared for it");
      await page.getByText("3 returns were prepared as drafts from the books.").waitFor();
      const builds = stub.writesTo(BUILD, "POST");
      assert.ok(builds.every((w, i) => i === 0 || w.t - builds[i - 1].t >= 190), "a return was built before the one before it had answered");
      assert.deepEqual(builds.map((w) => JSON.parse(w.body).client_id), ["client-1", "client-2", "client-3"]);
      await lineOf(page, "Chetan Foods").getByRole("button", { name: "1 point" }).click();
      await page.getByText("INV-7: The unit is not recorded.").waitFor();
      assert.equal(asked.length, 2, "the list was not read again once, after the last of them");
    },
  },
  {
    id: "a-refusal-and-a-stop-are-each-said",
    title: "Prepare returns: a build the server refuses is said in its own words on that client's row, the next client is still built, and Stop leaves the rest alone",
    async run(env) {
      const { page, stub } = env;
      const BUILD = /api\/gst-workspace\/gstr1\/build$/;
      const SAID = "This client has no GST registration recorded, so a GST return cannot be prepared for it. Record the GSTIN on the client first.";
      const now = [1, 2, 3, 4].map((n) => deskRow(n, `Client ${n}`, "not_prepared"));
      // Long enough that Stop is pressed while the second is still being prepared, on a slow machine too.
      stub.route({ method: "POST", re: BUILD, delay: 2500, reply: () => ok({ saved: { id: "x" }, payload_gaps: [] }) });
      await atTheDesk(env, () => now);
      stub.refuseNextWrite(BUILD, SAID);
      await page.getByLabel("Choose every return shown that can be prepared").check();
      await page.getByRole("button", { name: "Prepare chosen (4)" }).click();
      await page.getByRole("status").filter({ hasText: "Preparing 2 of 4: Client 2" }).waitFor();
      await page.getByRole("button", { name: "Stop after this one" }).click();
      await page.getByText("1 return was prepared as drafts from the books. 1 could not be prepared: the reason is on each row. 2 were not reached.").waitFor();
      await page.getByRole("alert").filter({ hasText: SAID }).waitFor();
      await expectWrites(stub, BUILD, 2, "the two reached before the stop", "POST");
    },
  },
  {
    id: "each-return-is-approved-by-its-own-press",
    title: "Prepare returns > Approve: the figures are on the screen, one press approves one return and shows the next, a double press is one, and one with something to look at is not in the walk",
    async run(env) {
      const { page, stub } = env;
      const STATUS = /api\/gst-workspace\/gstr1\/[\w-]+\/status$/;
      const now = [deskRow(1, "Asha Traders", "ready"), deskRow(2, "Bina Stores", "draft", { notes: ["Invoice 7 has no HSN code."] }), deskRow(3, "Chetan Foods", "ready"), deskRow(4, "Divya Mills", "ready")];
      stub.route({ method: "PATCH", re: STATUS, delay: 200, reply: () => ok({ id: "r" }) });
      await atTheDesk(env, () => now);
      assert.equal(await lineOf(page, "Bina Stores").getByRole("button", { name: /approve/i }).count(), 0, "a return with something to look at could be approved from the list");
      await page.getByRole("button", { name: "Look at and approve the return of Chetan Foods" }).click();
      const dialog = page.getByRole("dialog", { name: "Approve GSTR-1" });
      await dialog.getByText("Chetan Foods").waitFor();
      await dialog.getByText("Return 1 of 3").waitFor();
      await dialog.getByText("₹3,00,000.00").waitFor();
      await sameTickDouble(dialog.getByRole("button", { name: "Approve this return" }));
      await dialog.getByText("Return 2 of 3, 1 approved").waitFor();
      await dialog.getByText("Asha Traders").waitFor();
      await expectWrites(stub, STATUS, 1, "an approval pressed twice", "PATCH");
      assert.match(stub.writesTo(STATUS, "PATCH")[0].path, /gstr1\/r3\/status$/);
      assert.deepEqual(JSON.parse(stub.writesTo(STATUS, "PATCH")[0].body), { status: "ca_approved", ca_approved: true });
      await dialog.getByRole("button", { name: "Skip this one" }).click();
      await dialog.getByText("Divya Mills").waitFor();
      await dialog.getByRole("button", { name: "Close", exact: true }).last().click();
      await until(async () => (await dialog.count()) === 0, "the dialog to close");
      await expectWrites(stub, STATUS, 1, "nothing was approved by skipping or closing", "PATCH");
    },
  },
  {
    id: "a-pasted-list-is-read-and-each-line-recorded-by-its-own-press",
    title: "Prepare returns > Paste reference numbers: reading records nothing, a line not used says why, and each line is recorded by its own press",
    async run(env) {
      const { page, stub } = env;
      const READ = /api\/returns-desk\/gst\/references$/;
      const STATUS = /api\/gst-workspace\/gstr1\/[\w-]+\/status$/;
      const rows = [deskRow(1, "Asha Traders", "approved"), deskRow(2, "Bina Stores", "approved"), deskRow(3, "Chetan Foods", "ready")];
      stub.route({ method: "POST", re: READ, reply: () => ok({
        found: [{ row: rows[0], reference: "AA270926000001A", filed_on: "2026-10-07", form: "gstr1" }, { row: rows[1], reference: "AA270926000002B", filed_on: "2026-10-08", form: "gstr1" }],
        not_used: [{ line: "27AAACC1003K1Z1 AA270926000003C 07-10-2026", said: "Chetan Foods: the return is not approved yet (ready to approve), so it is not recorded as filed from a list." }] }) });
      stub.route({ method: "PATCH", re: STATUS, reply: () => ok({ id: "r1", compliance_obligation: { closed: false, state: "not_on_the_calendar", message: "No GSTR-1 for September 2026 is on the calendar, so none was closed." } }) });
      await atTheDesk(env, () => rows);
      await page.getByRole("button", { name: "Paste reference numbers" }).click();
      const dialog = page.getByRole("dialog", { name: "Paste a list of reference numbers" });
      await dialog.getByLabel("One return on each line").fill("27AAACA1001K1Z5\tAA270926000001A\t07-10-2026");
      await dialog.getByRole("button", { name: "Read the list" }).click();
      await dialog.getByText("2 lines are understood. Record each one:").waitFor();
      await dialog.getByText("the return is not approved yet").waitFor();
      await expectWrites(stub, STATUS, 0, "reading the list", "PATCH");
      stub.refuseNextWrite(STATUS, "This return's books have changed since it was approved.");
      await dialog.getByRole("button", { name: "Record the return of Bina Stores as filed" }).click();
      await dialog.getByRole("alert").filter({ hasText: "This return's books have changed since it was approved." }).waitFor();
      await dialog.getByRole("button", { name: "Record the return of Asha Traders as filed" }).click();
      await dialog.getByRole("status").filter({ hasText: "Recorded" }).waitFor();
      const sent = stub.writesTo(STATUS, "PATCH").at(-1);
      assert.match(sent.path, /gstr1\/r1\/status$/);
      assert.deepEqual(JSON.parse(sent.body), { status: "submitted", ca_approved: true, arn: "AA270926000001A", filed_date: "2026-10-07" });
      await dialog.getByRole("button", { name: "Close", exact: true }).last().click();
      await page.getByText("No GSTR-1 for September 2026 is on the calendar, so none was closed.").waitFor();
    },
  },
  {
    id: "a-company-form-gets-its-line-once-and-says-which-form",
    title: "Prepare returns > Company forms > Record as filed: the form is chosen, and trying again after a refusal does not make a second line",
    async run(env) {
      const { page, stub } = env;
      const MAKE = /api\/mca-workspace\/filings$/;
      const STATUS = /api\/mca-workspace\/filings\/[\w-]+\/status$/;
      const row = { ...deskRow(1, "Asha Traders", "not_prepared"), form: "MGT-7", form_label: "MGT-7 or MGT-7A", forms: ["MGT-7", "MGT-7A"], form_choices: ["MGT-7", "MGT-7A"], steps: ["record"], figures: [],
        gstin: undefined, period: undefined, period_label: "FY 2025-26", financial_year: "2025-26", company_id: "co-1", company_name: "Asha Traders Pvt Ltd", due_date: "2026-11-29" };
      stub.route({ method: "POST", re: MAKE, reply: () => ok({ id: "f-1" }) });
      stub.route({ method: "PATCH", re: STATUS, reply: () => ok({ id: "f-1" }) });
      const asked = await atTheDesk(env, () => [row], { path: "/deadlines/returns/?return=mca", page: { figure_labels: [], period_label: "FY 2025-26" } });
      assert.match(asked[0], /returns-desk\/mca\?financial_year=2025-26/, "the page did not start at the last financial year that has ended");
      await page.getByRole("button", { name: "Record the return of Asha Traders as filed" }).click();
      const dialog = page.getByRole("dialog", { name: "MGT-7 or MGT-7A filed" });
      const record = dialog.getByRole("button", { name: "Record as filed", exact: true });
      await dialog.getByLabel("Service request number (SRN)").fill("AB1234567");
      await typeAndLeave(dialog.locator("#desk-filed-on"), "07/10/2026");
      assert.equal(await record.isDisabled(), true, "it could be recorded without saying which form");
      await dialog.getByLabel("Filed on form").selectOption("MGT-7A");
      stub.refuseNextWrite(STATUS, "Enter a filing date after the year it is for ended.");
      await record.click();
      await dialog.getByText("Enter a filing date after the year it is for ended.").waitFor();
      await record.click();
      await until(async () => (await dialog.count()) === 0, "the dialog to close once it was recorded");
      await expectWrites(stub, MAKE, 1, "a line for the form", "POST");
      assert.equal(JSON.parse(stub.writesTo(MAKE, "POST")[0].body).form_type, "MGT-7A");
      assert.deepEqual(JSON.parse(stub.writesTo(STATUS, "PATCH").at(-1).body), { status: "filed", ca_approved: true, srn: "AB1234567", filing_date: "2026-10-07" });
    },
  },
  {
    id: "a-reader-is-shown-the-list-and-offered-no-step",
    title: "Prepare returns: somebody who may only read GST sees where each return stands, no box to tick and no button, and the other returns are not offered to them",
    async run(env) {
      const { page } = env;
      const rows = [deskRow(1, "Asha Traders", "not_prepared"), deskRow(2, "Bina Stores", "ready"), deskRow(3, "Chetan Foods", "approved"),
        deskRow(4, "Divya Mills", "filed", { filed_on: "2026-10-07", reference: "AA270926000004D" }), deskRow(5, "Esha Exports", "filed", { only_on_the_calendar: true, filed_on: "2026-10-06" })];
      await atTheDesk(env, () => rows, { permissions: { gst: ["read"], tds: [], mca: [], compliance: ["read"] } });
      await page.getByText("AA270926000004D").waitFor();
      await page.getByText("Recorded on the calendar only").waitFor();
      assert.equal(await page.locator("table input[type=checkbox]").count(), 0);
      assert.equal(await page.locator("tbody button").count(), 0);
      assert.equal(await page.getByRole("button", { name: /Prepare chosen|Paste reference/ }).count(), 0);
      assert.deepEqual(await page.getByRole("group", { name: "Which return" }).getByRole("button").allInnerTexts(), ["GSTR-1", "GSTR-3B"]);
    },
  },
];
