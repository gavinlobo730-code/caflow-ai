/**
 * RECURRING TASKS, AND THE SIGNED LETTER BEHIND A FEE (POST-B-334, POST-B-332, POST-B-330), driven in a browser against a stand-in server.
 *
 *   1. a recurring task is set up from a template, for a client and a person, and the server is sent what the form shows;
 *   2. an emptied description and a person taken off are sent as null, and the date on file is sent as it is;
 *   3. a person who will not be given the work is named with the server's sentence, and a refused save leaves the form open with its reason;
 *   4. somebody who may not write tasks sees the list and no button that writes;
 *   5. a billing schedule made from a converted lead names the signed letter, and one whose fee is not the signed one says so;
 *   6. the compliance total says what it counts from.
 */
import assert from "node:assert/strict";
import { CLIENT_ID, CLIENT_ROW, FAKE_USERS_ROW } from "../fixtures.mjs";
import { expectWrites, pick, until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "practice-records";

const ASHA = { id: "u-asha", auth_user_id: "a-asha", firm_id: "f1", full_name: "Asha Rao", email: "asha@f.test", role: "Executive", is_active: true };
const RAVI = { ...ASHA, id: "u-ravi", auth_user_id: "a-ravi", full_name: "Ravi Shah", email: "ravi@f.test", is_active: false };
const TEMPLATE = { id: "t-1", firm_id: "f1", name: "Monthly GST papers", description: "Sales and purchase registers", default_priority: "high", tags: [] };
const SERIES = { id: "r-1", client_id: CLIENT_ID, client_name: CLIENT_ROW.client_name, template_id: null, template_name: null, title: "Collect the bank statements",
  description: "All accounts", priority: "medium", frequency: "monthly", next_due_date: "2026-10-31", is_active: true, assignee_id: "u-asha", assignee_name: "Asha Rao",
  assignee_problem: null };
const SUSPENDED = "Ravi Shah's access is suspended, so these tasks will be made with nobody on them. Choose somebody else.";
const lastBody = (stub, re, method) => JSON.parse(stub.writesTo(re, method).at(-1).body);

async function recurringPage(env, rows) {
  const { page, stub } = env;
  stub.setTable("clients", [CLIENT_ROW]);
  stub.setTable("users", [FAKE_USERS_ROW, ASHA, RAVI]);
  stub.route({ method: "GET", re: /\/api\/task-recurring$/, reply: () => ok({ configs: rows, total: rows.length }) });
  stub.route({ method: "GET", re: /\/api\/task-templates/, reply: () => ok({ templates: [TEMPLATE], total: 1 }) });
  await page.goto(`${env.base}/tasks/recurring/`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "Recurring Tasks" }).waitFor();
}

export const scenarios = [
  {
    id: "a-recurring-task-is-set-up-from-a-template-for-a-client-and-a-person",
    title: "Recurring tasks: the empty list offers the first one; the template fills the words; the server is sent the client, the person and the day",
    async run(env) {
      const { page, stub } = env;
      const rows = [];
      stub.route({ method: "POST", re: /\/api\/task-recurring$/, reply: (_req, body) => { rows.push({ ...SERIES, ...JSON.parse(body) }); return ok({ config: rows[0] }); } });
      await recurringPage(env, rows);
      await page.getByText("No recurring tasks yet").waitFor();
      await page.getByRole("button", { name: "New recurring task" }).last().click();
      const form = page.getByRole("dialog", { name: "New recurring task" });
      await form.getByLabel("Start from a template").selectOption("t-1");
      assert.equal(await form.getByLabel("Task", { exact: true }).inputValue(), "Monthly GST papers");
      const people = await form.getByLabel("Give it to").locator("option").allTextContents();
      assert.deepEqual(people, ["Nobody yet", FAKE_USERS_ROW.full_name, "Asha Rao"], "a suspended member is offered");
      await form.getByRole("button", { name: "Set it up" }).click();
      await form.getByText("Give the first due date.").waitFor();
      await pick(page, form.getByRole("button", { name: "Client", exact: true }), CLIENT_ROW.client_name);
      await form.getByLabel("Give it to").selectOption("u-asha");
      await form.getByLabel("First due date").fill("31/10/2026");
      await form.getByRole("button", { name: "Set it up" }).click();
      await expectWrites(stub, /\/api\/task-recurring$/, 1, "the new recurring task", "POST");
      assert.deepEqual(lastBody(stub, /\/api\/task-recurring$/, "POST"), { title: "Monthly GST papers", priority: "high", frequency: "monthly",
        next_due_date: "2026-10-31", client_id: CLIENT_ID, template_id: "t-1", description: "Sales and purchase registers", assignee_id: "u-asha" });
      await page.getByText('"Monthly GST papers" is set up. The first task will be made on 31 Oct 2026.').waitFor();
    },
  },
  {
    id: "an-emptied-box-is-taken-away-and-a-refusal-keeps-the-form-open",
    title: "Recurring tasks: the description and the person are taken off as null; a refused save says why in the form and closes nothing",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "PUT", re: /\/api\/task-recurring\/r-1$/, reply: (_req, body) => ok({ config: { ...SERIES, ...JSON.parse(body) } }) });
      await recurringPage(env, [SERIES]);
      await page.getByRole("button", { name: "Edit Collect the bank statements" }).first().click();
      const form = page.getByRole("dialog", { name: "Edit recurring task" });
      await form.getByLabel("Description").fill("");
      await form.getByLabel("Give it to").selectOption("");
      stub.refuseNextWrite(/\/api\/task-recurring\/r-1$/, "The first due date has already passed. Choose today or a later day.");
      await form.getByRole("button", { name: "Save changes" }).click();
      await form.getByText("The first due date has already passed. Choose today or a later day.").waitFor();
      await form.getByRole("button", { name: "Save changes" }).click();
      await until(async () => (await page.getByRole("dialog").count()) === 0, "the form to close");
      const sent = lastBody(stub, /\/api\/task-recurring\/r-1$/, "PUT");
      assert.deepEqual([sent.description, sent.assignee_id, sent.next_due_date, "client_id" in sent], [null, null, "2026-10-31", false]);
    },
  },
  {
    id: "a-person-who-will-not-be-given-the-work-is-named-and-a-series-is-paused",
    title: "Recurring tasks: the server's sentence sits under the name; Pause sends one word and the list says what it did",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "PUT", re: /\/api\/task-recurring\/r-1$/, reply: () => ok({ config: { ...SERIES, is_active: false } }) });
      stub.route({ method: "POST", re: /\/api\/task-recurring\/generate$/, reply: () => ok({ generated: 0, tasks: [] }) });
      await recurringPage(env, [{ ...SERIES, assignee_id: "u-ravi", assignee_name: "Ravi Shah", assignee_problem: SUSPENDED }]);
      await page.getByText(SUSPENDED).filter({ visible: true }).first().waitFor();
      await page.getByRole("button", { name: "Pause Collect the bank statements" }).first().click();
      await page.getByText('"Collect the bank statements" is paused. No task is made until it is resumed.').waitFor();
      assert.deepEqual(lastBody(stub, /\/api\/task-recurring\/r-1$/, "PUT"), { is_active: false });
      await page.getByRole("button", { name: "Make due tasks now" }).click();
      await page.getByText("Nothing had fallen due, so no task was made.").waitFor();
    },
  },
  {
    id: "somebody-who-may-not-write-tasks-is-offered-no-button-that-does",
    title: "Recurring tasks: a Reviewer reads the list and is offered nothing that writes",
    async run(env) {
      const { page, stub } = env;
      stub.signInAs("Reviewer", { grant: ["task:read"], block: ["task:write"] });
      await recurringPage(env, [SERIES]);
      await page.getByText("Collect the bank statements").first().waitFor();
      for (const name of ["New recurring task", "Make due tasks now", /^Edit /, /^Pause /, /^Delete /]) {
        assert.equal(await page.getByRole("button", { name }).count(), 0, `${name} is offered to somebody the server would refuse`);
      }
    },
  },
  {
    id: "a-schedule-names-its-signed-letter-and-says-when-the-fee-is-not-the-signed-one",
    title: "My practice, Billing: a converted lead's letter is already chosen and is sent; a schedule whose fee differs shows the server's sentence",
    async run(env) {
      const { page, stub } = env;
      const said = "EL-2026-0004, as signed, says ₹25,000.00. This charges ₹30,000.00 every month. Nothing is changed for you: correct whichever one is wrong.";
      const letter = { id: "l-1", client_id: CLIENT_ID, engagement_number: "EL-2026-0004", title: "Audit and GST", fee_amount_paise: 2500000 };
      const schedule = { id: "s-1", client_id: CLIENT_ID, arrangement: "retainer", cadence: "monthly", amount_paise: 3000000, gst_rate: 18, next_run_date: "2026-11-01",
        is_active: true, sac_code: "998231", letter: { id: "l-1", number: "EL-2026-0004", title: "Audit and GST", fee_paise: 2500000, difference: said } };
      stub.setTable("clients", [CLIENT_ROW]);
      stub.route({ method: "GET", re: /\/api\/billing\/schedules/, reply: () => ok([schedule]) });
      stub.route({ method: "GET", re: /\/api\/engagement-letters\?status=Signed/, reply: () => ok({ engagements: [letter], total: 1 }) });
      stub.route({ method: "PATCH", re: /\/api\/billing\/schedules\/s-1$/, reply: () => ok({ ...schedule, letter: null }) });
      await page.goto(`${env.base}/practice/billing/?client=${CLIENT_ID}&fee_paise=2500000&letter=l-1`, { waitUntil: "networkidle" });
      await page.getByText(said).waitFor();
      const picker = page.getByLabel("Signed engagement letter", { exact: true });
      await until(async () => (await picker.inputValue()) === "l-1", "the converted lead's letter to be the one chosen");
      await page.getByLabel(`Signed letter for ${CLIENT_ROW.client_name}`).selectOption("");
      await expectWrites(stub, /\/api\/billing\/schedules\/s-1$/, 1, "the letter taken off", "PATCH");
      assert.deepEqual(lastBody(stub, /\/api\/billing\/schedules\/s-1$/, "PATCH"), { engagement_letter_id: null });
      await page.getByText("The schedule names no letter now. No fee was changed.").waitFor();
    },
  },
  {
    id: "the-compliance-total-says-what-it-counts-from",
    title: "My practice, Compliance: under the figures, the day the year starts on and what is left out",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /\/api\/compliance\/dashboard/, reply: () => ok({ since: "2026-04-01",
        summary: { total_obligations: 4, open_obligations: 3, due_this_week: 0, due_this_month: 1, overdue: 2 }, by_staff: [], by_client: [], queue: [] }) });
      await page.goto(`${env.base}/practice/compliance/`, { waitUntil: "networkidle" });
      await page.getByText("Counts everything due since 01 Apr 2026, and everything still open from before it. Work settled in an earlier year is not counted.").waitFor();
    },
  },
];
