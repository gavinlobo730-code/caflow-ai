/**
 * Group: the payroll screens name the year's own salary forms, in the server's words (POST-A-629), driven in a browser.
 *
 *   1. valuing perquisites shows the server's sentence for the year under the valued lines, in place of a fixed "Form 16" sentence;
 *   2. recording shows what the record means and the same sentence, both the server's;
 *   2b. a loan with no SBI rate is not valued and the server's list of SBI's published rates is shown; the electric-car and the
 *       gifts boxes are sent as ticked (POST-A-761);
 *   3. the Outputs tab's annual salary detail is headed and described by the server for the year, not "Form 24Q Annexure II"
 *      and "Form 16 Part B" for every year.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { until } from "../kit.mjs";
import { openEmployeeDrawer } from "./dates.mjs";

export const group = "salary-forms-by-year";

const NOTE = "These reach the employee's Form 130 through the year's salary statement, Form 138. Rule 204(2) of the Income-tax Rules 2026 "
  + "has the employer give the employee the particulars of perquisites in the columns of Form 130 where the year's salary (as rule 15 "
  + "defines it) is not more than ₹1,50,000, and in Form No. 123 where it is more.";
const RECORD = /employees\/emp-1\/perquisites$/;

async function valued(env) {
  const { page, stub } = env;
  stub.route({ method: "POST", re: /employees\/emp-1\/perquisites\/value$/, reply: () => ok({
    employee_id: "emp-1", fy: "2026-27", total_paise: 500000, gaps: [], statement_note: NOTE,
    items: [{ label: "Gifts", value_paise: 500000, rule: "Rule 15(5) Table IV Sl. No. 4", note: "Nil below ₹15,000." }] }) });
  stub.route({ method: "PUT", re: RECORD, reply: () => ok({ employee_id: "emp-1", fy: "2026-27", recorded: 1, total_value_paise: 500000,
    what_it_means: "₹5,000 of §17(2) perquisites is now part of this employee's §192 estimate for 2026-27.", statement_note: NOTE }) });
  await openEmployeeDrawer("Perquisites")(env);
  await page.getByLabel("Gifts and vouchers for the year").fill("10000");
  await page.getByRole("button", { name: "Value these benefits" }).click();
  await page.getByText("Record for", { exact: false }).first().waitFor();
}

export const scenarios = [
  {
    id: "valuing-shows-the-servers-sentence-for-the-year",
    title: "valuing shows the server's sentence for the year, naming Form 130, Form 138 and Form No. 123, and no fixed Form 16 sentence",
    async run(env) {
      const { page } = env;
      await valued(env);
      await page.getByText(/Form No\. 123 where it is more/).first().waitFor();
      assert.equal(await page.getByText("Form 16 through 24Q Annexure II").count(), 0, "the fixed 1961 sentence is still drawn");
    },
  },
  {
    id: "a-wholly-private-car-sends-what-it-cost-and-a-blank-is-not-nil",
    title: "a wholly private car asks for its running and its cost, sends a blank one as not given, and its boxes go with the use",
    async run(env) {
      const { page, stub } = env;
      const VALUE = /perquisites\/value$/;
      stub.route({ method: "POST", re: VALUE, reply: () => ok({ employee_id: "emp-1", fy: "2026-27", total_paise: 0, items: [],
        gaps: ["Enter the car's actual cost."], statement_note: NOTE }) });
      await openEmployeeDrawer("Perquisites")(env);
      await page.getByText("Motor car", { exact: true }).first().click();
      await page.getByLabel("Car provided").check();
      await page.getByLabel("How the car is used").selectOption("partly");
      await page.getByLabel("Engine capacity (litres)").waitFor();
      await page.getByLabel("How the car is used").selectOption("private");
      assert.equal(await page.getByLabel("Engine capacity (litres)").count(), 0, "the engine size decides nothing for a private car");
      await page.getByLabel("Months provided in the year").selectOption("9");
      await page.getByLabel("Running and maintenance for the year").fill("96,000");
      await page.getByLabel("Charged to the employee").fill("24000");
      const press = () => page.getByRole("button", { name: "Value these benefits" }).click();
      await press();
      await page.getByText("Enter the car's actual cost.").waitFor();
      const first = JSON.parse(stub.writesTo(VALUE, "POST").at(-1).body);
      assert.deepEqual([first.car_wholly_personal, first.car_wholly_official, first.car_months, first.car_running_expenditure_paise,
        first.car_actual_cost_paise, first.car_amount_recovered_paise], [true, false, 9, 9600000, null, 2400000]);
      await page.getByLabel("How the car is used").selectOption("partly");
      await press();
      await until(async () => stub.writesTo(VALUE, "POST").length === 2, "the second valuation");
      const second = JSON.parse(stub.writesTo(VALUE, "POST").at(-1).body);
      assert.deepEqual([second.car_wholly_personal, second.car_amount_recovered_paise], [false, 0], "a hidden box was sent");
    },
  },
  {
    id: "recording-shows-what-it-means-and-the-same-sentence",
    title: "recording shows what the record means and the year's sentence, both the server's",
    async run(env) {
      const { page, stub } = env;
      await valued(env);
      await page.getByRole("button", { name: "Record for the year" }).click();
      await until(async () => stub.writesTo(RECORD, "PUT").length === 1, "the record");
      await page.getByText(/is now part of this employee's §192 estimate for 2026-27\. These reach the employee's Form 130/).first().waitFor();
    },
  },
  {
    id: "a-loan-with-no-rate-lists-sbis-and-the-new-boxes-are-sent",
    title: "a loan with no SBI rate shows SBI's published rates for the year, and Electric car and the gifts choice reach the server",
    async run(env) {
      const { page, stub } = env;
      const VALUE = /employees\/emp-1\/perquisites\/value$/;
      const RATES = "The loan is not valued yet: Rule 15(5) Table IV Sl. No. 1 values it at the rate the STATE BANK OF INDIA charged on the first day of the year "
        + "for a loan for the same purpose. SBI's own published figures for 1 April 2026 are: Home loan 7.25%; Personal loan 10.00% to 15.00%.";
      stub.route({ method: "POST", re: VALUE, reply: () => ok({ employee_id: "emp-1", fy: "2026-27", total_paise: 0, gaps: [RATES], statement_note: NOTE, items: [] }) });
      await openEmployeeDrawer("Perquisites")(env);
      await page.getByText("Motor car", { exact: true }).click();
      await page.getByLabel("Car provided").check();
      await page.getByLabel("How the car is used").selectOption("partly");
      await page.getByLabel("Electric car").selectOption("yes");
      await page.getByText("Interest-free or low-interest loan", { exact: true }).click();
      await page.getByLabel("Loan provided").check();
      await page.getByLabel("Maximum monthly outstanding").fill("500000");
      await page.getByLabel("Gifts and vouchers for the year").fill("20000");
      await page.getByLabel(/Charge only the amount over the yearly limit/).check();
      await page.getByRole("button", { name: "Value these benefits" }).click();
      await page.getByText(/Home loan 7\.25%; Personal loan 10\.00% to 15\.00%/).first().waitFor();
      const sent = JSON.parse(stub.writesTo(VALUE, "POST")[0].body);
      assert.equal(sent.car_is_electric, true);
      assert.equal(sent.gifts_only_the_excess, true);
      assert.equal(sent.sbi_rate_bps, null, "an empty rate was sent as a figure");
      assert.equal(await page.getByText("Rule 3(", { exact: false }).count(), 0, "a 1962 rule number is still fixed on the screen");
    },
  },
  {
    id: "the-outputs-tab-names-the-years-salary-detail",
    title: "the Outputs tab heads and describes the year's salary detail in the server's words, naming Form 138 and Form 130 and no part of it",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve", "finalize"] } }) });
      stub.route({ method: "GET", re: /api\/payroll\/runs\?/, reply: () => ok([{ id: "run-1", status: "finalized", month: "2026-08", headcount: 1,
        total_gross_paise: 4000000 }]) });
      stub.route({ method: "GET", re: /api\/payroll\/24q-annexure-ii\?/, reply: () => ok({
        client_id: "c", financial_year: "2026-27", rows: [], problems: [], gaps: [], totals: {}, ready: false,
        heading: "Form 138 — annual salary detail",
        note: "The detail Form 138 carries for each employee for the year. TRACES generates Form 130, and nothing here issues a certificate." }) });
      await page.goto(env.at("/payroll/?tab=outputs"), { waitUntil: "networkidle" });
      // Before it is asked for, the panel names the detail without a form; the year's form comes with the server's answer.
      await page.getByText("Annual salary detail", { exact: true }).first().waitFor();
      await page.getByRole("button", { name: "Show", exact: true }).click();
      await page.getByText("Form 138 — annual salary detail").first().waitFor();
      await page.getByText(/TRACES generates Form 130/).first().waitFor();
      assert.equal(await page.getByText("Form 24Q Annexure II — annual salary detail").count(), 0, "the fixed 1961 heading is still drawn");
    },
  },
];
