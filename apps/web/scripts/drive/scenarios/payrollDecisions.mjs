/**
 * Group: what the employer or the CA decides in payroll, recorded on the screen and sent as chosen (POST-A-666, POST-A-768, POST-B-165).
 *
 *   1. Bonus: both laws' figures are drawn for 2025-26, the chosen law is sent, and a recorded dismissal can be removed;
 *   2. Set-up: the wage question's two answers are drawn with the text each rests on, and the choice is sent;
 *   3. Outputs: a wage month with no employees is declared, no Return File ID is asked for it, and only a DECLARED month can be withdrawn.
 *
 * The date boxes are driven in dates.mjs.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { until } from "../kit.mjs";
import { BONUS_REGISTER, EPFO_ORDER, openBonusDismissal, openDeclaredMonth } from "./dates.mjs";

export const group = "payroll-decisions";

const partner = (stub) => stub.route({ method: "GET", re: /identity\/permissions$/,
  reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve", "finalize"] } }) });

export const scenarios = [
  {
    id: "the-bonus-of-the-year-with-two-laws",
    title: "Bonus: both laws' figures are shown, the law chosen is sent, and a recorded dismissal is removed after a confirmation",
    async run(env) {
      const { page, stub } = env;
      partner(stub);
      stub.route({ method: "GET", re: /payroll\/bonus-register\?/, reply: () => ok({ ...BONUS_REGISTER, disqualified: [{ employee_id: "emp-1", ground: "fraud" }] }) });
      stub.route({ method: "PUT", re: /payroll\/bonus-declaration$/, reply: () => ok({}) });
      stub.route({ method: "DELETE", re: /payroll\/bonus-disqualification\?/, reply: () => ok({ removed: true }) });
      await page.goto(env.at("/payroll/?tab=bonus"), { waitUntil: "networkidle" });
      await page.getByText("₹4,998.00 under Payment of Bonus Act 1965").waitFor();
      await page.getByText("Law followed: not recorded").waitFor();
      await page.getByRole("button", { name: "Record", exact: true }).click();
      await page.getByText("Which law does the employer follow for the bonus of 2025-26?").waitFor();
      await page.getByLabel("Law followed for this year").selectOption("payment_of_bonus_act_1965");
      const [sent] = await Promise.all([page.waitForRequest((r) => r.method() === "PUT" && /bonus-declaration$/.test(r.url())),
        page.getByRole("button", { name: "Record", exact: true }).click()]);
      assert.equal(sent.postDataJSON().governing_law, "payment_of_bonus_act_1965");
      await page.getByText("Asha Rao: Fraud").waitFor();
      await page.getByRole("button", { name: "Remove", exact: true }).click();
      const [gone] = await Promise.all([page.waitForRequest((r) => r.method() === "DELETE" && /bonus-disqualification\?/.test(r.url())),
        page.getByRole("alertdialog").getByRole("button").last().click()]);
      assert.match(gone.url(), /employee_id=emp-1/);
    },
  },
  {
    id: "a-dismissal-needs-its-date",
    title: "Bonus: a dismissal with no date is not sent and says what is missing",
    async run(env) {
      const { page } = env;
      let sent = 0;
      page.on("request", (r) => { if (r.method() === "PUT" && /bonus-disqualification/.test(r.url())) sent++; });
      await openBonusDismissal(env);
      await page.getByRole("button", { name: "Record dismissal", exact: true }).click();
      await page.getByText(/enter the date of dismissal/).waitFor();
      assert.equal(sent, 0);
    },
  },
  {
    id: "the-wage-question-is-the-employers",
    title: "Set-up: neither answer is chosen until one is recorded, and the choice is sent",
    async run(env) {
      const { page, stub } = env;
      partner(stub);
      stub.route({ method: "GET", re: /payroll\/wage-definition\?/, reply: () => ok({ employer_pf_in_half_test: null,
        question: "Does the employer's own PF contribution count toward the one-half?", note: "It changes the wage only where the excluded pay is more than half.",
        readings: [{ value: false, label: "Leave it out", source: "Code on Social Security, s.2(88)." }, { value: true, label: "Count it", source: "Ministry's FAQ of 16-03-2026." }] }) });
      stub.route({ method: "PUT", re: /attendance\/settings$/, reply: () => ok({ employer_pf_in_half_test: true }) });
      await page.goto(env.at("/payroll/?tab=setup"), { waitUntil: "networkidle" });
      const count = page.getByRole("radio", { name: /Count it/ });
      await count.waitFor();
      assert.equal(await page.getByRole("radio", { name: /Leave it out/ }).isChecked(), false);
      await page.getByText(/^Not recorded\. Until it is/).waitFor();
      const [sent] = await Promise.all([page.waitForRequest((r) => r.method() === "PUT" && /attendance\/settings$/.test(r.url())), count.click()]);
      assert.equal(sent.postDataJSON().employer_pf_in_half_test, true);
      await until(async () => count.isChecked(), "the recorded answer");
    },
  },
  {
    id: "a-month-with-no-employees-is-declared",
    title: "Outputs: the unrecorded month is offered, no Return File ID is asked for a month with no employees, and only a declared month can be withdrawn",
    async run(env) {
      const { page, stub } = env;
      await openDeclaredMonth(env);
      assert.equal(await page.getByLabel("Wage month", { exact: true }).inputValue(), EPFO_ORDER.unknown_between[0]);
      await page.getByLabel("Return File ID (optional)").waitFor();
      await page.getByLabel("What happened", { exact: true }).selectOption("no_employees");
      await page.getByLabel("Is it done?", { exact: true }).selectOption("done");
      assert.equal(await page.getByLabel("Return File ID (optional)").count(), 0);
      await page.getByLabel("Is it done?", { exact: true }).selectOption("pending");
      const [sent] = await Promise.all([page.waitForRequest((r) => r.method() === "POST" && /ecr-months$/.test(r.url())),
        page.getByRole("button", { name: "Declare", exact: true }).click()]);
      assert.deepEqual(sent.postDataJSON(), { wage_month: "2026-08", kind: "no_employees", done: false, done_on: null, return_file_id: null, trrn: null });
      stub.route({ method: "POST", re: /ecr-filings\/f-1\/retract$/, reply: () => ok({}) });
      const withdraw = page.getByRole("button", { name: /^Withdraw the declaration for/ });
      assert.equal(await withdraw.count(), 1, "a return filed from here offers a withdrawal, or the declared month does not");
      await withdraw.click();
      await Promise.all([page.waitForRequest((r) => /ecr-filings\/f-1\/retract$/.test(r.url())),
        page.getByRole("alertdialog").getByRole("button").last().click()]);
    },
  },
];
