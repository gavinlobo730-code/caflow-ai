/**
 * THE STATE SOMEBODY WORKS IN (POST-A-996), on the one employee form, driven against a stand-in server: every State can be chosen, what payroll does not work
 * out there is said before the save, and the State goes to the server whether or not its tax is theirs. An employee whose State the form used not to offer opens
 * on that State and is saved with it, and a list that could not be read takes nothing away.
 */
import assert from "node:assert/strict";
import { expectWrites, sameTickDouble } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { openEmployeeDrawer, openEmployeeForm } from "./dates.mjs";

export const group = "work-state";

const LIST = /api\/payroll\/work-states$/;
const ADD = /api\/payroll\/employees$/;
const EDIT = /api\/payroll\/employees\/emp-1$/;
const levy = (status, note, leaves_out) => ({ status, note, ...(leaves_out ? { leaves_out } : {}) });
const STATES = [
  { code: "DL", name: "Delhi", professional_tax: levy("none", "Delhi is on our list as charging none."), labour_welfare_fund: levy("not_built", "Its amounts are not built in.", []) },
  { code: "GJ", name: "Gujarat", professional_tax: levy("not_built", "Gujarat is on our list as charging one, and its rates are not built in."), labour_welfare_fund: levy("not_built", "Its amounts are not built in.", []) },
  { code: "MH", name: "Maharashtra", professional_tax: levy("worked_out", "Nil up to Rs 7,500."), labour_welfare_fund: levy("worked_out", "Rs 25 from each employee.", [{ value: "manager", label: "Employed mainly in a managerial capacity" }]) },
];
const read = (stub) => stub.route({ method: "GET", re: LIST, reply: () => ok({ states: STATES }) });
const dialog = (page) => page.getByRole("dialog");
/** The client's own payroll screen with one employee on it, on the tab that lists them. */
const openTheList = (more) => async ({ page, stub, at }) => {
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/payroll\/employees\?/, reply: () => ok([{
    id: "emp-1", client_id: CLIENT_ID, name: "Asha Rao", designation: "Accountant", basic_paise: 40_000_00, hra_percent: 40, da_percent: 0, other_allowances_paise: 0,
    pf_applicable: true, esi_applicable: false, pt_applicable: false, status: "active", ...more }]) });
  stub.route({ method: "PATCH", re: EDIT, reply: () => ok({ id: "emp-1" }) });
  await page.goto(at("/payroll/?tab=inputs"), { waitUntil: "networkidle" });
};
const sentTo = (stub, re, method) => JSON.parse(stub.writesTo(re, method)[0].body);

export const scenarios = [
  {
    id: "a-new-employee-starts-on-no-answer-and-each-is-asked",
    title: "Nothing about a new employee is answered for them: the save names what is missing, one at a time, and sends what was said",
    async run(env) {
      const { page, stub } = env;
      read(stub);
      await openEmployeeForm(env);
      const save = dialog(page).getByRole("button", { name: "Add Employee", exact: true });
      const pf = page.getByLabel(/^Provident fund \(PF\)/), esi = page.getByLabel(/^ESI \*/), pension = page.getByLabel(/^Member of the Employees' Pension Scheme/);
      for (const box of [pf, esi]) await box.selectOption("");
      await page.getByLabel("HRA %").fill("");
      assert.equal(await pension.count(), 0, "somebody nobody said is in the fund is asked about its pension scheme");
      await save.click();
      await dialog(page).getByText("Give HRA and dearness allowance as a percentage of basic pay, 0 where there is none.").waitFor();
      await page.getByLabel("HRA %").fill("35");
      await save.click();
      await dialog(page).getByText("Say whether provident fund is deducted for this employee.").waitFor();
      await pf.selectOption("yes");
      await save.click();
      await dialog(page).getByText("Say whether this employee is a member of the Employees' Pension Scheme.").waitFor();
      await pension.selectOption("no");
      await save.click();
      await dialog(page).getByText("Say whether ESI is deducted for this employee.").waitFor();
      await esi.selectOption("yes");
      assert.equal(stub.writesTo(ADD, "POST").length, 0, "an employee was saved with something nobody said");
      await save.click();
      await expectWrites(stub, ADD, 1, "one employee", "POST");
      const sent = sentTo(stub, ADD, "POST");
      assert.deepEqual([sent.hra_percent, sent.da_percent, sent.pf_applicable, sent.esi_applicable, sent.eps_eligible], [35, 0, true, true, false]);
      assert.deepEqual([sent.gratuity_act_covered, sent.person_with_disability], [null, null], "what a month does not turn on is sent as not recorded");
    },
  },
  {
    id: "a-revision-starts-from-the-pay-on-file-and-keeps-what-nobody-touched",
    title: "Salary revisions: the boxes start at the newest revision, a new basic alone keeps HRA and the allowances, and an unread list starts nothing",
    async run(env) {
      const { page, stub } = env;
      const POST = /employees\/emp-1\/salary-revisions$/;
      const newest = { id: "r2", effective_from: "2026-04-01", basic_paise: 42_000_00, hra_percent: 50, da_percent: 5, lta_paise: 0, medical_paise: 0, special_allowance_paise: 7_500_00, other_allowances_paise: 1_000_00, reason: "" };
      let unread = true;
      await openEmployeeDrawer("")(env);
      stub.route({ method: "GET", re: /employees\/emp-1\/salary-revisions\?/, reply: () => (unread ? { status: 500, body: { detail: "down" } } : ok({ revisions: [newest] })) });
      await page.getByRole("button", { name: "Salary revisions", exact: true }).click();
      await page.getByText(/The salary revisions could not be read, so whether there are any is not known/).waitFor();
      assert.equal(await page.getByLabel("HRA %", { exact: true }).inputValue(), "", "a figure is shown that was not read");
      unread = false;
      await page.getByRole("button", { name: "Profile", exact: true }).click();
      await page.getByRole("button", { name: "Salary revisions", exact: true }).click();
      const basic = page.getByLabel("Basic", { exact: true });
      await page.waitForFunction(() => [...document.querySelectorAll("input")].some((i) => i.value === "42000.00"));
      await basic.fill("45000");
      await page.locator("#drawer-revision-effective-from").fill("01/10/2026");
      await page.locator("#drawer-revision-effective-from").blur();
      await page.getByRole("button", { name: "Record revision", exact: true }).click();
      await expectWrites(stub, POST, 1, "one revision", "POST");
      const sent = sentTo(stub, POST, "POST");
      assert.deepEqual([sent.basic_paise, sent.hra_percent, sent.da_percent, sent.special_allowance_paise, sent.other_allowances_paise], [45_000_00, 50, 5, 7_500_00, 1_000_00]);
    },
  },
  {
    id: "the-relief-on-arrears-sends-a-blank-as-not-said",
    title: "s.89 relief: a blank total income and an unstated regime go as not said, and a year half filled in is not dropped",
    async run(env) {
      const { page, stub } = env;
      const POST = /employees\/emp-1\/arrears-relief$/;
      stub.route({ method: "POST", re: POST, reply: () => ok({ available: false, blocked_reason: "Enter the total income of 2026-27, the year of receipt, with the arrears in it.", gaps: [], notes: [], per_year: [] }) });
      await openEmployeeDrawer("§89 relief")(env);
      const compute = page.getByRole("button", { name: "Compute §89 relief" });
      await page.getByLabel("Total income that year").fill("800000");
      await compute.click();
      await page.getByText("Year 1: give the financial year and the arrears that belong to it, or clear its boxes.").waitFor();
      assert.equal(stub.writesTo(POST, "POST").length, 0, "a half-filled year was dropped and the rest worked out");
      await page.getByLabel("Total income that year").fill("");
      await page.getByPlaceholder("2023-24").fill("2025-26");
      await page.getByLabel("Arrears for that year").fill("50000");
      await compute.click();
      await page.getByText(/^Enter the total income of 2026-27/).waitFor();
      const sent = sentTo(stub, POST, "POST");
      assert.deepEqual([sent.total_income_receipt_year_paise, sent.use_new_regime, sent.arrears], [null, null, [{ fy: "2025-26", amount_paise: 50_000_00, total_income_that_year_paise: null, use_new_regime: null }]]);
    },
  },
  {
    id: "a-state-that-is-not-built-is-chosen-said-and-sent",
    title: "Gujarat can be chosen, the form says its rates are not built in, and the State is sent with its tax",
    async run(env) {
      const { page, stub } = env;
      read(stub);
      await openEmployeeForm(env);
      const box = page.getByLabel("State they work in");
      await dialog(page).getByText("every payroll run says so").waitFor();
      await box.selectOption({ label: "Gujarat" });
      await dialog(page).getByText("its rates are not built in").waitFor();
      await sameTickDouble(dialog(page).getByRole("button", { name: "Add Employee", exact: true }));
      await expectWrites(stub, ADD, 1, "one employee", "POST");
      const sent = sentTo(stub, ADD, "POST");
      assert.deepEqual([sent.pt_state, sent.pt_applicable], ["GJ", true]);
      assert.ok(!("lwf_left_out_as" in sent));
    },
  },
  {
    id: "somebody-the-act-leaves-out-keeps-their-state",
    title: "With the tax unticked the State is still sent, so the Labour Welfare Fund is not lost with it",
    async run(env) {
      const { page, stub } = env;
      read(stub);
      await openEmployeeForm(env);
      await page.getByLabel("State they work in").selectOption({ label: "Maharashtra" });
      await page.getByLabel("The State's professional tax applies to them").uncheck();
      await page.getByLabel("Labour Welfare Fund", { exact: true }).selectOption({ label: "Left out: employed mainly in a managerial capacity" });
      await dialog(page).getByRole("button", { name: "Add Employee", exact: true }).click();
      await expectWrites(stub, ADD, 1, "one employee", "POST");
      const sent = sentTo(stub, ADD, "POST");
      assert.deepEqual([sent.pt_state, sent.pt_applicable, sent.lwf_left_out_as], ["MH", false, "manager"]);
    },
  },
  {
    id: "an-imported-employees-state-opens-and-is-kept",
    title: "An employee brought in with Delhi opens on Delhi, cannot be set back to nothing, and is saved with it",
    async run(env) {
      const { page, stub } = env;
      read(stub);
      await openTheList({ pt_state: "DL" })(env);
      await page.getByRole("button", { name: "Edit Asha Rao" }).click();
      const box = page.getByLabel("State they work in");
      await page.waitForFunction(() => document.querySelector("#work-state")?.disabled === false);
      assert.equal(await box.inputValue(), "DL");
      assert.deepEqual(await box.locator("option").allTextContents(), ["Delhi", "Gujarat", "Maharashtra"]);
      await page.getByRole("button", { name: "Update Employee", exact: true }).click();
      await expectWrites(stub, EDIT, 1, "one edit", "PATCH");
      assert.equal(sentTo(stub, EDIT, "PATCH").pt_state, "DL");
    },
  },
  {
    id: "a-list-that-could-not-be-read-takes-nothing-away",
    title: "With the States unread the form says so, and a save keeps the State and the reason on file",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: LIST, reply: () => ok({}) });
      await openTheList({ pt_state: "MH", lwf_left_out_as: "manager" })(env);
      await page.getByRole("button", { name: "Edit Asha Rao" }).click();
      await page.getByText("The list of States could not be read.").waitFor();
      assert.equal(await page.getByLabel("State they work in").inputValue(), "MH");
      await page.getByRole("button", { name: "Update Employee", exact: true }).click();
      await expectWrites(stub, EDIT, 1, "one edit", "PATCH");
      const sent = sentTo(stub, EDIT, "PATCH");
      assert.equal(sent.pt_state, "MH");
      assert.ok(!("lwf_left_out_as" in sent));
    },
  },
];
