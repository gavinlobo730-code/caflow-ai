/**
 * THE STATE SOMEBODY WORKS IN (POST-A-996), on the one employee form, driven against a stand-in server: every State can be chosen, what payroll does not work
 * out there is said before the save, and the State goes to the server whether or not its tax is theirs. An employee whose State the form used not to offer opens
 * on that State and is saved with it, and a list that could not be read takes nothing away.
 */
import assert from "node:assert/strict";
import { expectWrites, sameTickDouble } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { openEmployeeForm } from "./dates.mjs";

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
