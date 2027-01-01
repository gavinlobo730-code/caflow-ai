/**
 * THE SCREENS OF POST-A-162, driven in a browser: things the server could do and no screen could ask for.
 *
 *   1. somebody is put against a deadline, and a role nobody touched is not sent;
 *   2. a company's owner is recorded with the share held, is read back in words, and one recorded by mistake is taken off after a question;
 *   3. a draft sales order is confirmed with the move the server offers, and the list is read again;
 *   4. a client's answer given by phone is recorded against the option they chose, once;
 *   5. a workflow run shows what failed, one failure is said to be dealt with, and the run is stopped;
 *   6. every fee schedule that is due is prepared in one press, and the ones left waiting are named.
 */
import assert from "node:assert/strict";
import { CLIENT_ID, CLIENT_ROW, FAKE_USERS_ROW } from "../fixtures.mjs";
import { expectWrites, pick, sameTickDouble, until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "given-a-screen";

const ASHA = { id: "u-asha", auth_user_id: "a-asha", firm_id: "f1", full_name: "Asha Rao", email: "asha@f.test", role: "Executive", is_active: true };
const OBLIGATION = {
  id: "ob-1", client_id: CLIENT_ROW.id, compliance_type: "GST", obligation_type: "GSTR3B", status: "Not Started", period_start: "2026-11-01",
  period_end: "2026-11-30", due_date: "2026-12-20", filed_date: null, acknowledgement_no: null, notes: null, period_label: "GSTR-3B November 2026",
  preparer_id: null, reviewer_id: "u-other", approver_id: null,
};
const body = (stub, re, method) => JSON.parse(stub.writesTo(re, method).at(-1).body);

export const scenarios = [
  {
    id: "somebody-is-put-against-a-deadline-and-an-untouched-role-is-not-sent",
    title: "Deadlines: Who does this names a preparer; only that role is sent, two clicks save once and the rows are read again",
    async run({ page, stub, base }) {
      const ASSIGN = /\/api\/compliance\/obligations\/ob-1\/assign$/;
      let reads = 0;
      stub.setTable("users", [FAKE_USERS_ROW, ASHA]);
      stub.route({ method: "GET", re: /compliance\/obligations(\?|$)/, reply: () => { reads += 1; return ok({ obligations: [OBLIGATION], total: 1 }); } });
      stub.route({ re: ASSIGN, reply: () => ok({ ...OBLIGATION, preparer_id: "u-asha" }) });
      await page.goto(`${base}/deadlines/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Who does this" }).first().click();
      const dialog = page.getByRole("dialog", { name: "Who does this" });
      await dialog.getByRole("button", { name: "Save" }).click();
      await dialog.getByText("Choose who does it first.").waitFor();
      await pick(page, dialog.getByRole("button", { name: "Preparer", exact: true }), "Asha Rao");
      const before = reads;
      await sameTickDouble(dialog.getByRole("button", { name: "Save" }));
      await until(async () => (await page.getByRole("dialog").count()) === 0, "the dialog to close");
      await expectWrites(stub, ASSIGN, 1, "two clicks on Save");
      assert.deepEqual(body(stub, ASSIGN), { preparer_id: "u-asha" });
      await until(() => reads > before, "the obligations to be read again");
    },
  },
  {
    id: "an-owner-is-recorded-with-the-share-held-and-one-recorded-by-mistake-is-taken-off",
    title: "Relationships: the connection is sent with its share, is read back in words, and Remove asks before it takes it off",
    async run({ page, stub, base }) {
      const ALPHA = { id: "e-a", full_name: "Alpha Holdings", entity_type: "Private Limited", pan: null, gstin: null, email: null, phone: null, is_active: true, created_at: "2026-07-01T00:00:00Z", updated_at: "2026-07-01T00:00:00Z" };
      const BETA = { ...ALPHA, id: "e-b", full_name: "Beta Traders" };
      const links = [];
      const ADD = /\/api\/relationships\/entity-to-entity$/, TAKE = /\/api\/relationships\/entity-to-entity\/l-1$/;
      stub.route({ method: "GET", re: /\/api\/relationships\/entities\/e-a$/, reply: () => ok({ ...ALPHA, roles: [], relationships: [], ownership: links }) });
      stub.route({ method: "GET", re: /\/api\/relationships\/entities(\?|$)/, reply: () => ok({ entities: [ALPHA, BETA], has_more: false, limit: 500, max_limit: 1000 }) });
      stub.route({ method: "POST", re: ADD, reply: (_req, sent) => {
        links.push({ id: "l-1", ...JSON.parse(sent), related_entity_id: "e-b", related_entity_name: "Beta Traders" });
        return ok(links[0]);
      } });
      stub.route({ method: "DELETE", re: TAKE, reply: () => { links.length = 0; return ok({ id: "l-1" }); } });
      await page.goto(`${base}/relationships/e-a/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /^Connections/ }).click();
      await page.getByText("No connections recorded").waitFor();
      await page.getByRole("button", { name: "Add a connection" }).click();
      await page.getByLabel("How they are connected").selectOption("holding");
      await pick(page, page.getByRole("button", { name: "Who", exact: true }), "Beta Traders");
      const share = page.getByLabel("Share held, % (optional)");
      await share.fill("160");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await page.getByText("Share held: enter a percentage from 0 to 100, for example 51.").waitFor();
      await share.fill("60");
      await page.getByLabel("Connected since", { exact: true }).fill("15/07/2026");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await page.getByText("60% held").waitFor();
      await expectWrites(stub, ADD, 1, "one saved connection", "POST");
      const sent = body(stub, ADD, "POST");
      assert.deepEqual([sent.from_entity_id, sent.to_entity_id, sent.relationship_type, sent.ownership_percent, sent.effective_from], ["e-a", "e-b", "holding", 60, "2026-07-15"]);
      await page.getByRole("button", { name: "Remove", exact: true }).click();
      const question = page.getByRole("alertdialog", { name: "Remove this connection?" });
      await expectWrites(stub, TAKE, 0, "before the question is answered", "DELETE");
      await question.getByRole("button").last().click();
      await page.getByText("No connections recorded").waitFor();
      await expectWrites(stub, TAKE, 1, "the connection taken off", "DELETE");
    },
  },
  {
    id: "a-draft-sales-order-is-confirmed-with-the-move-the-server-offers",
    title: "Sales orders: Confirm is the server's own offer, sends the status once, and the position is read again without it",
    async run(env) {
      const { page, stub } = env;
      const order = { id: "so-1", document_no: "SO/26-27/0001", document_date: "2026-07-01", customer_po_no: null, expected_delivery_date: null, status: "draft", total_paise: 7_080_000, customer_id: "cu1" };
      const UPDATE = /sales-cycle\/orders\/so-1(\?|$)/;
      stub.route({ method: "GET", re: /sales-cycle\/vocabulary/, reply: () => ok({ challan_reasons: [], goods_kinds: [], quote_kinds: [] }) });
      for (const kind of ["quotations", "challans"]) stub.route({ method: "GET", re: new RegExp(`sales-cycle/${kind}\\?`), reply: () => ok([]) });
      stub.route({ method: "GET", re: /sales-cycle\/orders\?/, reply: () => ok([order]) });
      stub.route({ method: "GET", re: /sales-cycle\/orders\/so-1\/position\?/, reply: () => ok({ order, lines: [], status_would_be: order.status, gaps: [],
        moves: order.status === "draft" ? [{ status: "confirmed", label: "Confirm", says: "A delivery challan can then be made against it." }] : [] }) });
      stub.route({ method: "PATCH", re: UPDATE, reply: (_req, sent) => { Object.assign(order, JSON.parse(sent)); return ok(order); } });
      await page.goto(env.at("/sales/?tab=sales-cycle"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Sales Orders" }).click();
      await page.getByText(order.document_no).first().click();
      await page.getByRole("button", { name: "Confirm", exact: true }).dblclick();
      await until(async () => (await page.getByRole("button", { name: "Confirm", exact: true }).count()) === 0, "the offer to go once the order is confirmed");
      await expectWrites(stub, UPDATE, 1, "two clicks on Confirm", "PATCH");
      assert.equal(body(stub, UPDATE, "PATCH").status, "confirmed");
    },
  },
  {
    id: "an-answer-given-by-phone-is-recorded-against-the-option-they-chose",
    title: "Pipeline: They accepted waits for the option, and one answer is sent with it",
    async run({ page, stub, base }) {
      const ANSWER = /\/api\/lifecycle\/proposals\/p-1\/status$/;
      const proposal = { id: "p-1", title: "Audit and GST", status: "Sent", client_id: CLIENT_ID, client_name: CLIENT_ROW.client_name, fee_paise: 0, created_at: "2026-12-01T00:00:00Z",
        options: [{ id: "o-1", name: "GST only", fee_paise: 500000, how_often: "monthly" }, { id: "o-2", name: "GST and audit", fee_paise: 900000, how_often: "monthly" }] };
      stub.setTable("clients", [CLIENT_ROW]);
      stub.route({ method: "GET", re: /\/api\/lifecycle\/proposals(\?|$)/, reply: () => ok([proposal]) });
      stub.route({ re: ANSWER, reply: () => ok({ ...proposal, status: "Accepted" }) });
      await page.goto(`${base}/pipeline/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Record their answer" }).click();
      const dialog = page.getByRole("dialog", { name: "Record the client's answer" });
      const yes = dialog.getByRole("button", { name: "They accepted" });
      assert.equal(await yes.isDisabled(), true, "an acceptance could be recorded with no option named");
      await dialog.getByLabel("What they accepted").selectOption("o-2");
      await yes.dblclick();
      await until(async () => (await page.getByRole("dialog").count()) === 0, "the dialog to close");
      await expectWrites(stub, ANSWER, 1, "two clicks on They accepted");
      const sent = body(stub, ANSWER);
      assert.deepEqual([sent.status, sent.option_id], ["Accepted", "o-2"]);
    },
  },
  {
    id: "a-workflow-run-says-what-failed-and-can-be-dealt-with-and-stopped",
    title: "Workflows: a run opens on what failed and why; the failure is said to be dealt with and the run is stopped",
    async run({ page, stub, base }) {
      const run = { id: "i-1", template_id: "w-1", trigger_event: "manual", status: "running", started_at: "2026-12-01T04:30:00Z", completed_at: null,
        action_logs: [{ id: "a-1", step_name: "Make the task", action_type: "create_task", status: "completed", error_message: null }], audit_trail: [],
        failures: [{ id: "f-1", step_name: "Send the letter", error_message: "The client has no email address.", resolved: false, created_at: "2026-12-01T04:31:00Z" }] };
      const RESOLVE = /\/api\/workflows\/failures\/f-1\/resolve$/, STOP = /\/api\/workflows\/instances\/i-1\/cancel$/;
      stub.route({ method: "GET", re: /\/api\/workflows\/templates(\?|$)/, reply: () => ok({ templates: [], total: 0 }) });
      stub.route({ method: "GET", re: /\/api\/workflows\/instances(\?|$)/, reply: () => ok({ instances: [run], total: 1 }) });
      stub.route({ method: "GET", re: /\/api\/workflows\/instances\/i-1$/, reply: () => ok(run) });
      stub.route({ method: "POST", re: RESOLVE, reply: () => { run.failures[0].resolved = true; return ok(run.failures[0]); } });
      stub.route({ method: "POST", re: STOP, reply: () => { run.status = "cancelled"; return ok(run); } });
      await page.goto(`${base}/workflows/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /runs|instances/i }).first().click();
      await page.getByRole("button", { name: "Open", exact: true }).click();
      const dialog = page.getByRole("dialog", { name: "Workflow run" });
      await dialog.getByText(/The client has no email address\./).waitFor();
      await dialog.locator("section").first().getByRole("button").first().click();
      await dialog.getByText("Dealt with").waitFor();
      await expectWrites(stub, RESOLVE, 1, "the failure dealt with", "POST");
      await dialog.getByRole("button", { name: "Stop this run" }).click();
      await until(async () => (await dialog.getByRole("button", { name: "Stop this run" }).count()) === 0, "the run to be stopped");
      await expectWrites(stub, STOP, 1, "the run stopped", "POST");
    },
  },
  {
    id: "every-fee-that-is-due-is-prepared-in-one-press-and-the-ones-left-are-named",
    title: "My practice, Billing: the button counts what is due, asks first, sends one request, and says what is still waiting and why",
    async run({ page, stub, base }) {
      const RUN = /\/api\/billing\/run$/;
      const schedule = { id: "s-1", client_id: CLIENT_ID, arrangement: "retainer", cadence: "monthly", amount_paise: 3000000, gst_rate: 18, next_run_date: "2026-04-01", is_active: true, sac_code: "998231", letter: null };
      stub.setTable("clients", [CLIENT_ROW]);
      stub.route({ method: "GET", re: /\/api\/billing\/schedules/, reply: () => ok([schedule, { ...schedule, id: "s-2", sac_code: null }, { ...schedule, id: "s-3", next_run_date: "2099-04-01" }]) });
      stub.route({ method: "GET", re: /\/api\/engagement-letters\?status=Signed/, reply: () => ok({ engagements: [], total: 0 }) });
      stub.route({ method: "POST", re: RUN, reply: () => ok({ generated_count: 1, skipped_count: 0, needs_code_count: 1, generated: [], skipped: [],
        needs_code: [{ schedule_id: "s-2", client_id: CLIENT_ID, period: "2026-04", reason: "No service code is chosen." }],
        refused: [{ schedule_id: "s-3", client_id: CLIENT_ID, period: "2026-04", reason: "No State is recorded for the customer." }] }) });
      await page.goto(`${base}/practice/billing/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Prepare the 2 due" }).click();
      const question = page.getByRole("alertdialog", { name: "Prepare every fee that is due?" });
      await expectWrites(stub, RUN, 0, "before the question is answered", "POST");
      await question.getByRole("button", { name: "Prepare drafts" }).click();
      await page.getByText(`Still due, because no service code is chosen: ${CLIENT_ROW.client_name}.`).waitFor();
      await page.getByText(`Still due, ${CLIENT_ROW.client_name}: No State is recorded for the customer.`).waitFor();
      await expectWrites(stub, RUN, 1, "the due schedules prepared", "POST");
    },
  },
];
