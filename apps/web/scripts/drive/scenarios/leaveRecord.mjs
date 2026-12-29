/**
 * LEAVE (POST-B-154), three pages of it:
 *
 *   1. the CLIENT'S LEAVE TAB: approving a request the balance does not cover shows the server's sentence, and goes once a part without pay is typed; what somebody
 *      brought in reads "Not recorded" until it is typed;
 *   2. SETUP: earned leave as the Code has it is one click and goes as the server gave it;
 *   3. THE ATTENDANCE SHEET: "Fill from leave" fills whoever nobody has entered, leaves the rest alone, and says who has to be typed by hand;
 *   4. THE EMPLOYEE PORTAL: half a day is asked for and names nobody, and a colleague's request is decided.
 */
import assert from "node:assert/strict";
import { CLIENT_ID } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "leave-record";

const bodies = (stub, re) => stub.writesTo(re).map((w) => (typeof w.body === "string" ? JSON.parse(w.body) : w.body));
const KIND = { id: "k-el", name: "Earned leave", counts_as: "earned", gives: "year", days: 12, work_days: null, needs_days: null, carries: true, carry_most: 30, half_days: true, holidays_inside_count: false,
  counts_as_worked: false, paid_on_leaving: true, from_year: 2026, is_active: true, short_of_the_code: [] };
const CODE = { name: "Earned leave", counts_as: "earned", gives: "work", days: null, work_days: 20, needs_days: 180, carries: true, carry_most: 30, half_days: true, holidays_inside_count: false,
  counts_as_worked: true, paid_on_leaving: true };
export const leaveSetup = (kinds = [KIND]) => ({
  settings: { weekly_off: [6], month_days: null }, kinds, holidays: [], the_code: CODE, the_codes_words: "Section 32 of the Code gives a worker one day for every 20 worked.",
  counts_as: [{ key: "casual", label: "Casual leave" }, { key: "earned", label: "Earned leave" }, { key: "unpaid", label: "Leave without pay" }],
  gives: [{ key: "year", label: "So many days on 1 January" }, { key: "work", label: "One day for so many days worked" }, { key: "none", label: "No balance is kept" }],
  how: { year: "Pro rata.", month: "Monthly.", work: "By the sheets.", none: "Each by itself." },
  weekdays: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
});
const line = (more) => ({ kind_id: "k-el", name: "Earned leave", is_counted: true, opening: null, opening_recorded: false, given: 12, usable: 12, taken: 0, left: null, asked: 0, why: null, ...more });
const asked = (more) => ({ id: "r-1", employee_id: "emp-1", employee: "Asha Rao", kind_id: "k-el", kind: "Earned leave", first_day: "2026-10-12", last_day: "2026-10-14", from_midday: false,
  until_midday: false, days: 3, unpaid_days: 0, reason: "A wedding", status: "asked", asked_by_employee: true, decided_at: null, decision_note: null, decided_by_colleague: null, ...more });

/** The client's Leave tab with two people, one request waiting. */
export async function openLeaveTab(env, { requests = [asked()] } = {}) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /payroll\/leave\/setup/, reply: () => ok(leaveSetup()) });
  stub.route({ method: "GET", re: /payroll\/leave\?/, reply: () => ok({ year: 2026, as_on: "2026-10-08", requests, people: [
    { employee_id: "emp-1", name: "Asha Rao", reports_to_employee_id: null, balances: [line({ left: 2, opening: 0 })] },
    { employee_id: "emp-2", name: "Ravi Kumar", reports_to_employee_id: null, balances: [line({})] }] }) });
  await page.goto(env.at("/payroll/?tab=leave"), { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "What each person has left" }).waitFor();
}

export const scenarios = [
  {
    id: "a-leave-the-balance-does-not-cover-says-so",
    title: "Payroll > Leave: approving more than is left shows the server's sentence, and goes with the part without pay that was typed",
    async run(env) {
      const { page, stub } = env;
      const DECIDE = /leave\/requests\/r-1\/decide$/;
      stub.route({ method: "POST", re: DECIDE, ...refuse("Asha Rao has 2 days of Earned leave left and this takes 3 days. Approve it with 1 day without pay, or refuse it.", 409) });
      await openLeaveTab(env);
      const waiting = page.getByRole("region", { name: "Waiting to be decided" });
      await waiting.getByRole("button", { name: "Approve", exact: true }).click();
      await page.getByText("Approve it with 1 day without pay, or refuse it.").waitFor();
      stub.route({ method: "POST", re: DECIDE, reply: () => ok({ status: "approved" }) });
      await waiting.getByLabel("Days of it without pay (leave empty if the balance covers it)").fill("1");
      await waiting.getByRole("button", { name: "Approve", exact: true }).click();
      await until(async () => bodies(stub, DECIDE).length === 2, "the second decision");
      assert.deepEqual(bodies(stub, DECIDE)[1], { client_id: CLIENT_ID, approve: true, unpaid_days: 1, note: null });
    },
  },
  {
    id: "what-somebody-brought-in-is-not-recorded-until-it-is-typed",
    title: "Payroll > Leave: a balance nobody recorded reads Not recorded, and half days brought in are saved as typed",
    async run(env) {
      const { page, stub } = env;
      const OPENING = /leave\/employee\/emp-2\/opening$/;
      stub.route({ method: "PUT", re: OPENING, reply: () => ok({ days: 4.5 }) });
      await openLeaveTab(env, { requests: [] });
      const ravi = page.getByRole("region", { name: "Ravi Kumar" });
      await ravi.getByText("Not recorded", { exact: true }).waitFor();
      await ravi.getByRole("button", { name: "How it is worked out…" }).click();
      await ravi.getByLabel("Brought into 2026, in days").fill("4.5");
      await ravi.getByRole("button", { name: "Save", exact: true }).click();
      await until(async () => bodies(stub, OPENING).length === 1, "the save");
      assert.deepEqual(bodies(stub, OPENING)[0], { client_id: CLIENT_ID, kind_id: "k-el", year: 2026, days: 4.5 });
    },
  },
  {
    id: "earned-leave-as-the-code-has-it",
    title: "Payroll > Setup > Leave rules: earned leave as the Code has it goes as the server gave it, kept from this year",
    async run(env) {
      const { page, stub } = env;
      const KINDS = /payroll\/leave\/kinds$/;
      stub.route({ method: "GET", re: /payroll\/leave\/setup/, reply: () => ok(leaveSetup([])) });
      stub.route({ method: "POST", re: KINDS, reply: () => ok({ id: "k-1" }) });
      await page.goto(env.at("/payroll/?tab=setup"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Add earned leave as the Code has it" }).click();
      const form = page.getByRole("group", { name: "Add a kind of leave" });
      await form.getByRole("button", { name: "Save", exact: true }).click();
      await until(async () => bodies(stub, KINDS).length === 1, "the save");
      assert.deepEqual(bodies(stub, KINDS)[0], { client_id: CLIENT_ID, ...CODE, from_year: 2026 });
    },
  },
  {
    id: "the-sheet-is-filled-from-leave",
    title: "Payroll > Attendance: Fill from leave fills whoever nobody entered, leaves the rest alone and says who is typed by hand",
    async run(env) {
      const { page, stub } = env;
      const PUT = /payroll\/attendance$/;
      const people = [["emp-1", "Asha Rao"], ["emp-2", "Ravi Kumar"], ["emp-3", "Meena Nair"]].map(([id, name]) => ({ id, name, designation: null, client_id: CLIENT_ID }));
      stub.route({ method: "GET", re: /payroll\/attendance-board/, reply: (_q, _b, url) => ok({ month: url.searchParams.get("month"), practice_client_id: null, employees: people, attendance: [
        { id: "a-2", employee_id: "emp-2", working_days: 26, days_present: 26, casual_leaves: 0, sick_leaves: 0, earned_leaves: 0, other_leaves: 0 }] }) });
      const days = { working_days: 26, days_present: 23.5, casual_leaves: 0, sick_leaves: 0, earned_leaves: 1.5, other_leaves: 0, lop_days: 1 };
      stub.route({ method: "GET", re: /payroll\/leave\/attendance/, reply: () => ok({ month: "2026-10", working_days: 26, holidays: [], waiting: 1, differences: ["Ravi Kumar: Earned leave: 2 days approved, 0 days on the sheet."],
        lines: [{ employee_id: "emp-1", name: "Asha Rao", entered: false, days, why: null }, { employee_id: "emp-2", name: "Ravi Kumar", entered: true, days, why: null },
          { employee_id: "emp-3", name: "Meena Nair", entered: false, days: null, why: "joined on 12 Oct 2026: type this month by hand" }] }) });
      stub.route({ method: "PUT", re: PUT, reply: () => ok({ saved: 1 }) });
      await page.goto(`${env.base}/payroll/attendance/`, { waitUntil: "networkidle" });
      await page.getByLabel("Client", { exact: true }).first().selectOption(CLIENT_ID);
      await page.getByRole("button", { name: "Fill from leave" }).click();
      for (const said of ["Filled 1 employee on 26 working days.", "Meena Nair: joined on 12 Oct 2026: type this month by hand.", "Ravi Kumar: Earned leave: 2 days approved, 0 days on the sheet.", "1 leave in this month is still waiting"]) {
        await page.getByText(said).waitFor();
      }
      await page.getByRole("button", { name: "Save 1 employee" }).click();
      await until(async () => bodies(stub, PUT).length === 1, "the save");
      const { lop_days: _worked, ...sent } = days;
      assert.deepEqual(bodies(stub, PUT)[0].rows, [{ employee_id: "emp-1", ...sent }]);
    },
  },
  {
    id: "an-employee-asks-for-half-a-day",
    title: "Employee portal > Leave: half a day is asked for and names nobody, and a colleague's request is approved",
    async run(env) {
      const { page, stub } = env;
      const ASK = /portal\/employee\/leave\/requests$/, DECIDE = /portal\/employee\/leave\/requests\/r-1\/decide$/;
      stub.route({ method: "GET", re: /api\/portal\/employee\/access$/, reply: () => ok({ enabled: true }) });
      stub.route({ method: "GET", re: /api\/portal\/employee\/me$/, reply: () => ok({ employee: { id: "e-1", name: "Ravi Kumar", designation: null, department: null, pan: null, bank_account_no: null,
        bank_name: null, bank_ifsc: null }, payslip_email: { enabled: true, chosen: false, address: null, mail_on: false } }) });
      stub.route({ method: "GET", re: /api\/portal\/employee\/payslips$/, reply: () => ok({ payslips: [], runs: [] }) });
      stub.route({ method: "GET", re: /api\/portal\/employee\/leave-balances$/, reply: () => ok({ year: 2026, balances: [] }) });
      stub.route({ method: "GET", re: /api\/portal\/employee\/leave$/, reply: () => ok({ year: 2026, kinds: [{ id: "k-el", name: "Earned leave", half_days: true }], balances: [line({ left: 8 })], requests: [],
        holidays: [{ on_date: "2026-11-08", name: "Diwali" }], decides_for: 1, waiting: [asked()] }) });
      stub.route({ method: "POST", re: ASK, reply: () => ok({ id: "r-9", days: 0.5 }) });
      stub.route({ method: "POST", re: DECIDE, reply: () => ok({ status: "approved" }) });
      await page.goto(`${env.base}/portal/employee/`, { waitUntil: "networkidle" });
      const drawer = page.locator("[data-portal-menu-button]");
      if (await drawer.isVisible()) await drawer.click();
      await page.locator("#portal-menu, nav").getByRole("button", { name: "Leave", exact: true }).first().click();
      await page.getByRole("region", { name: "For you to decide" }).getByRole("button", { name: "Approve", exact: true }).click();
      await until(async () => bodies(stub, DECIDE).length === 1, "the decision");
      await page.getByRole("button", { name: "Ask for leave", exact: true }).click();
      await page.getByLabel("Kind of leave").selectOption("k-el");
      await typeAndLeave(page.locator("#leave-first-day"), "19/10/2026");
      await page.getByLabel("That day").selectOption("first");
      await page.getByRole("button", { name: "Ask for leave", exact: true }).click();
      await until(async () => bodies(stub, ASK).length === 1, "the request");
      assert.deepEqual(bodies(stub, ASK)[0], { kind_id: "k-el", first_day: "2026-10-19", last_day: "2026-10-19", from_midday: false, until_midday: true, reason: null });
    },
  },
];
