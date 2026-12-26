/**
 * THE INCOME-TAX NOTICES ARE THE ONE REGISTER'S (POST-B-123), pressed: a notice typed here goes to the server with an amount nobody stated left out, one the
 * AI read is listed beside it and cannot be moved on until somebody checks it, and answering one says its task is still open.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { CLIENT_ID } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { openAddIncomeTaxNotice } from "./dates.mjs";

export const group = "income-tax-notices";

const TYPED = { id: "typed", client_id: CLIENT_ID, label: "Income tax notice under s.143(2)", section: "143(2)", assessment_year: "2025-26", received_on: "2026-09-20", issue_date: null,
  response_due_date: "2099-10-20", amount_demanded_paise: null, status: "open", reference_no: "ITBA/AST/S/1", description: "", ca_approved: true, has_notice_document: true, has_response_document: false };
const READ = { ...TYPED, id: "read", label: "Income tax demand", section: null, assessment_year: null, received_on: null, issue_date: "2026-08-01", amount_demanded_paise: 12_34_567_00,
  reference_no: null, ca_approved: false, has_notice_document: false };

async function openList(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
  let rows = [TYPED, READ];
  stub.route({ method: "GET", re: /api\/income-tax\/notices$/, reply: () => ok({ notices: rows }) });
  const moved = [];
  stub.route({ method: "PATCH", re: /api\/income-tax\/notices\/typed$/, reply: (_req, body) => {
    const sent = typeof body === "string" ? JSON.parse(body) : body;
    moved.push(sent.status);
    rows = [{ ...TYPED, status: sent.status }, READ];
    return ok({ notice: { ...TYPED, status: sent.status, response_task_open: true } });
  } });
  await page.goto(`${env.base}/income-tax/notices/`, { waitUntil: "networkidle" });
  await page.getByText("Income tax notice under s.143(2)").first().waitFor();
  return { moved };
}

export const scenarios = [
  {
    id: "a-reading-nobody-checked-is-listed-and-not-moved-on",
    title: "a notice the AI read is listed with a link to check it and has no button to move it on; one a CA typed has them, and no amount is a dash",
    async run(env) {
      const { page } = env;
      await openList(env);
      const typed = page.getByRole("row").filter({ hasText: "s.143(2)" });
      const read = page.getByRole("row").filter({ hasText: "Income tax demand" });
      assert.equal(await typed.getByRole("button", { name: "Responded", exact: true }).count(), 1);
      assert.equal(await read.getByRole("button", { name: /^(Responded|Close|Appeal)$/ }).count(), 0);
      assert.equal(await read.getByRole("link", { name: "Read by the AI, not checked yet" }).getAttribute("href"), `/clients/${CLIENT_ID}/compliance`);
      assert.ok((await read.innerText()).includes("12,34,567") && !(await typed.innerText()).includes("₹"), "an amount nobody stated is shown as a figure");
      assert.ok((await page.locator("main").innerText()).includes("1 with no amount recorded"));
    },
  },
  {
    id: "answering-a-notice-says-its-task-is-still-open",
    title: "marking a notice responded sends the register's word and says the response task is still open in Tasks",
    async run(env) {
      const { page } = env;
      const { moved } = await openList(env);
      await page.getByRole("button", { name: "Responded", exact: true }).click();
      await page.getByText(/Its response task is still open in Tasks/).first().waitFor();
      assert.deepEqual(moved, ["responded"]);
      await page.getByRole("button", { name: "Close", exact: true }).waitFor();
    },
  },
  {
    id: "a-notice-that-states-no-amount-is-sent-with-none",
    title: "a notice typed with the amount left empty is sent with no amount, never nil, under its section and today's assessment year",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      await openAddIncomeTaxNotice(env);
      stub.route({ method: "POST", re: /api\/income-tax\/notices$/, reply: (_req, body) => {
        sent.push(typeof body === "string" ? JSON.parse(body) : body);
        return ok({ notice: { ...TYPED, task_wanted: true, task_created: true } });
      } });
      await page.getByRole("button", { name: "Add Notice", exact: true }).last().click();
      await until(async () => sent.length === 1, "the save");
      assert.equal(sent[0].amount_demanded_paise, null);
      assert.equal(sent[0].section, "143(1)");
      assert.equal(sent[0].status, "open");
      assert.match(sent[0].assessment_year, /^20\d\d-\d\d$/);
      assert.ok(!("firm_id" in sent[0]), "the browser says whose firm it is");
      await page.getByText(/A task to respond is in Tasks/).first().waitFor();
    },
  },
];
