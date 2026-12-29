/**
 * EXPENSE CLAIMS AND FLEXIBLE BENEFITS (POST-B-149):
 *
 *   1. SETUP: choosing what a kind of claim is fills in what the law makes of it, and offers no answer that taxes it less;
 *   2. THE CLIENT'S CLAIMS TAB: part of a claim is approved into a month with why, an approved claim a payslip left out is said and moved on, and what is left of a flexible benefit
 *      is set to be paid;
 *   3. THE EMPLOYEE PORTAL: a claim goes with its bill and names nobody, a kind that needs a bill is not sent without one, and the flexible benefit is divided.
 */
import assert from "node:assert/strict";
import { CLIENT_ID } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "expense-claims";

const bodies = (stub, re) => stub.writesTo(re).map((w) => JSON.parse(w.body));
const WORDS = { both: "Not taxed under either regime", old: "Not taxed under the old regime, taxed under the new", none: "Taxed" };
const nature = (key, label, tax_free, wages) => ({ key, label, tax_free, tax_words: WORDS[tax_free], pf_wages: wages, esi_wages: wages, rule: `The rule for ${label}.`, wages_rule: "Section 2(88)." });
const KINDS = [
  { id: "k-visit", name: "Client visits", nature: "work", pf_wages: false, esi_wages: false, tax_free: "both", is_flexible: false, needs_bill: true, month_limit_paise: null, year_limit_paise: null, is_active: true },
  { id: "k-phone", name: "Phone", nature: "telephone", pf_wages: false, esi_wages: false, tax_free: "both", is_flexible: true, needs_bill: false, month_limit_paise: 200000, year_limit_paise: null, is_active: true },
];
export const claimsSetup = (kinds = KINDS) => ({
  kinds, natures: [nature("work", "Money spent on the employer's work", "both", false), nature("uniform", "A uniform", "old", false), nature("other", "Anything else", "none", true)], tax_words: WORDS,
  certificate: "Approving it certifies that it was spent wholly for official duties.", unclaimed: "What is not claimed is paid as pay.",
});
const claim = (more) => ({ id: "c-1", employee_id: "emp-1", name: "Asha Rao", kind_id: "k-visit", kind: "Client visits", is_work: true, spent_on: "2026-10-02", what: "Taxi", amount_paise: 200000,
  has_bill: true, bill_name: "taxi.pdf", status: "asked", approved_paise: null, pay_month: null, pay_month_words: null, payment: null, decision_note: null, decided_by_name: null, asked_by_employee: true, ...more });
const plan = (more) => ({ id: "p-1", employee_id: "emp-1", name: "Asha Rao", financial_year: "2026-27", total_paise: 1000000, choose_by: "2026-12-31", chosen: true,
  parts: [{ kind_id: "k-phone", kind: "Phone", chosen_paise: 300000, claimed_paise: 250000 }], waiting: 0, approved_paise: 250000, left_paise: 750000, payout_month: null, payout_paise: null, payout_words: null,
  payment: null, ...more });

/** The client's Claims tab. */
export async function openClaimsTab(env, { claims = [claim()], plans = [] } = {}) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /payroll\/claims\/setup/, reply: () => ok(claimsSetup()) });
  stub.route({ method: "GET", re: /payroll\/claims\?/, reply: () => ok({ financial_year: "2026-27", claims, plans }) });
  stub.route({ method: "GET", re: /payroll\/employees\?/, reply: () => ok([{ id: "emp-1", name: "Asha Rao" }, { id: "emp-2", name: "Ravi Kumar" }]) });
  await page.goto(env.at("/payroll/?tab=claims"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Record a claim", exact: true }).waitFor();
}

export async function openMyClaims(env, more = {}) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/portal\/employee\/access$/, reply: () => ok({ enabled: true }) });
  stub.route({ method: "GET", re: /api\/portal\/employee\/me$/, reply: () => ok({ employee: { id: "e-1", name: "Ravi Kumar", designation: null, department: null, pan: null, bank_account_no: null,
    bank_name: null, bank_ifsc: null }, payslip_email: { enabled: true, chosen: false, address: null, mail_on: false } }) });
  stub.route({ method: "GET", re: /api\/portal\/employee\/payslips$/, reply: () => ok({ payslips: [], runs: [] }) });
  stub.route({ method: "GET", re: /api\/portal\/employee\/claims\?/, reply: () => ok({ financial_year: "2026-27", kinds: KINDS.map(({ tax_free, ...k }) => ({ ...k, tax_words: WORDS[tax_free] })), claims: [],
    plan: null, unclaimed: "What is not claimed is paid as pay.", decides_for: 0, waiting: [], ...more }) });
  await page.goto(`${env.base}/portal/employee/`, { waitUntil: "networkidle" });
  const drawer = page.locator("[data-portal-menu-button]");
  if (await drawer.isVisible()) await drawer.click();
  await page.locator("#portal-menu, nav").getByRole("button", { name: "Claims", exact: true }).first().click();
  await page.getByRole("region", { name: "Your claims" }).waitFor();
}

export const scenarios = [
  {
    id: "what-a-kind-is-fills-in-its-tax",
    title: "Payroll > Setup > Expense claims: choosing what a kind is fills in its tax and wages, and offers no answer that taxes it less",
    async run(env) {
      const { page, stub } = env;
      const SAVE = /payroll\/claims\/kinds$/;
      stub.route({ method: "GET", re: /payroll\/claims\/setup/, reply: () => ok(claimsSetup([])) });
      stub.route({ method: "POST", re: SAVE, reply: () => ok({ id: "k-1" }) });
      await page.goto(env.at("/payroll/?tab=setup"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Add a kind of claim" }).click();
      const form = page.getByRole("group", { name: "Add a kind of claim" });
      await form.getByLabel("Name on the payslip").fill("Uniform");
      await form.getByLabel("What it is").selectOption("uniform");
      assert.deepEqual(await form.getByLabel("Income tax").locator("option").allTextContents(), [WORDS.old, WORDS.none]);
      await form.getByLabel("Most for a year (₹, empty for no limit)").fill("6,000");
      await form.getByRole("button", { name: "Save", exact: true }).click();
      await until(async () => bodies(stub, SAVE).length === 1, "the save");
      assert.deepEqual(bodies(stub, SAVE)[0], { client_id: CLIENT_ID, name: "Uniform", nature: "uniform", pf_wages: false, esi_wages: false, tax_free: "old", is_flexible: false, needs_bill: true,
        month_limit_paise: null, year_limit_paise: 600000, is_active: true });
    },
  },
  {
    id: "part-of-a-claim-is-approved-into-a-month",
    title: "Payroll > Claims: part of a claim is approved into the month chosen with why, beside the certificate it gives and its bill",
    async run(env) {
      const { page, stub } = env;
      const DECIDE = /payroll\/claims\/c-1\/decide$/;
      stub.route({ method: "POST", re: DECIDE, reply: () => ok({ id: "c-1", status: "approved", pay_month: "2026-11" }) });
      await openClaimsTab(env);
      const waiting = page.getByRole("region", { name: "Waiting to be decided" });
      await waiting.getByText("certifies that it was spent wholly for official duties").waitFor();
      await waiting.getByRole("button", { name: "Open the bill: taxi.pdf" }).waitFor();
      await waiting.getByLabel("Amount approved (leave empty for all of it)").fill("1,500");
      await waiting.getByLabel("Salary month that pays it (empty: the next one)").fill("2026-11");
      await waiting.getByLabel("Note (needed to refuse it, or to approve part)").fill("No bill for the rest");
      await waiting.getByRole("button", { name: "Approve", exact: true }).click();
      await until(async () => bodies(stub, DECIDE).length === 1, "the decision");
      assert.deepEqual(bodies(stub, DECIDE)[0], { client_id: CLIENT_ID, approve: true, approved_paise: 150000, note: "No bill for the rest", pay_month: "2026-11" });
    },
  },
  {
    id: "a-claim-a-payslip-left-out-is-moved-on",
    title: "Payroll > Claims: a claim the released payslip left out says so and is moved to the next month; a paid one offers no change",
    async run(env) {
      const { page, stub } = env;
      const MONTH = /payroll\/claims\/c-1\/month$/;
      stub.route({ method: "POST", re: MONTH, reply: () => ok({ id: "c-1", pay_month: "2026-11" }) });
      const done = { status: "approved", approved_paise: 200000, pay_month: "2026-09", pay_month_words: "September 2026" };
      await openClaimsTab(env, { claims: [claim({ ...done, payment: "left_out" }), claim({ ...done, id: "c-2", what: "Bus", payment: "paid" })] });
      const decided = page.getByRole("region", { name: "Decided" });
      await decided.getByText("left out of the salary of September 2026").waitFor();
      assert.equal(await decided.getByRole("button", { name: "Pay it in another month…" }).count(), 1);
      await decided.getByRole("button", { name: "Pay it in another month…" }).click();
      await decided.getByRole("button", { name: "Move it", exact: true }).click();
      await until(async () => bodies(stub, MONTH).length === 1, "the move");
      assert.deepEqual(bodies(stub, MONTH)[0], { client_id: CLIENT_ID, pay_month: null });
    },
  },
  {
    id: "what-is-left-of-a-flexible-benefit-is-paid",
    title: "Payroll > Claims > Flexible benefits: what is left is shown and set to be paid in the month named",
    async run(env) {
      const { page, stub } = env;
      const PAY = /payroll\/claims\/flexible\/p-1\/pay-what-is-left$/;
      stub.route({ method: "POST", re: PAY, reply: () => ok({ payout_month: "2027-03", payout_paise: 750000 }) });
      await openClaimsTab(env, { claims: [], plans: [plan()] });
      const asha = page.getByRole("region", { name: "Asha Rao" });
      await asha.getByText("₹2,500.00 claimed of ₹3,000.00").waitFor();
      await asha.getByText("₹7,500.00", { exact: true }).waitFor();
      await asha.getByRole("button", { name: "Change…" }).click();
      await asha.getByLabel("Salary month that pays what is left").fill("2027-03");
      await asha.getByRole("button", { name: "Pay what is left", exact: true }).click();
      await until(async () => bodies(stub, PAY).length === 1, "the payment");
      assert.deepEqual(bodies(stub, PAY)[0], { client_id: CLIENT_ID, pay_month: "2027-03" });
    },
  },
  {
    id: "an-employee-claims-with-the-bill",
    title: "Employee portal > Claims: a kind that needs a bill is not sent without one, then goes with it and names nobody; the flexible benefit is divided",
    async run(env) {
      const { page, stub } = env;
      const CLAIM = /portal\/employee\/claims$/, CHOOSE = /portal\/employee\/claims\/flexible/;
      stub.route({ method: "POST", re: CLAIM, reply: () => ok({ id: "c-9", status: "asked" }) });
      stub.route({ method: "PUT", re: CHOOSE, reply: () => ok({ id: "p-1" }) });
      await openMyClaims(env, { plan: plan({ parts: [], approved_paise: 0, left_paise: 1000000, chosen: false }) });
      await page.getByRole("button", { name: "Claim an expense", exact: true }).click();
      const form = page.getByRole("group", { name: "Send the claim" });
      await form.getByLabel("Kind of claim").selectOption("k-visit");
      await form.getByText("Not taxed under either regime. A bill is needed.").waitFor();
      await typeAndLeave(page.locator("#claim-spent-on"), "02/10/2026");
      await form.getByLabel("Amount (₹)").fill("1,250.50");
      await form.getByLabel("What it was for").fill("Taxi to a client");
      await form.getByRole("button", { name: "Send the claim", exact: true }).click();
      await form.getByText("Attach the bill: a photo or a PDF.").waitFor();
      assert.equal(stub.writesTo(CLAIM).length, 0);
      await form.getByLabel("The bill, as a photo or a PDF").setInputFiles({ name: "taxi.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n") });
      await form.getByRole("button", { name: "Send the claim", exact: true }).click();
      await until(async () => stub.writesTo(CLAIM).length === 1, "the claim");
      const sent = String(stub.writesTo(CLAIM)[0].body);
      const field = (name) => new RegExp(`name="${name}"\\r?\\n\\r?\\n([^\\r\\n]*)`).exec(sent)?.[1];
      assert.deepEqual(["kind_id", "spent_on", "amount_paise", "what"].map(field), ["k-visit", "2026-10-02", "125050", "Taxi to a client"]);
      assert.match(sent, /filename="taxi\.pdf"/);
      assert.doesNotMatch(sent, /employee_id|client_id/);
      const mine = page.getByRole("region", { name: "Your flexible benefit" });
      await mine.getByLabel("Phone, for the year (₹)").fill("3,000");
      await mine.getByRole("button", { name: "Save how it is divided" }).click();
      await until(async () => bodies(stub, CHOOSE).length === 1, "the choice");
      assert.deepEqual(bodies(stub, CHOOSE)[0], { choices: { "k-phone": 300000 } });
    },
  },
];
