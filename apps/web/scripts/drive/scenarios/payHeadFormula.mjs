/**
 * A PAY HEAD'S FORMULA, AND INVITING SEVERAL EMPLOYEES (POST-B-153), driven against a stand-in server: a formula is tried on everybody before it can be saved, the pay head is then given
 * by its formula with no amount, and a list of employees is invited in one go with each person's outcome beside their name.
 */
import assert from "node:assert/strict";
import { expectWrites, sameTickDouble } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "pay-head-formula";

const HEADS = /api\/payroll\/pay-heads\?/;
const PREVIEW = /pay-heads\/h1\/formula-preview$/;
const FORMULA = /pay-heads\/h1\/formula$/;
const GIVE = /pay-heads\/h1\/give$/;
const INVITES = /api\/payroll\/portal-invites/;
const PEOPLE = [{ id: "emp-1", name: "Asha Rao", status: "active", basic_paise: 40_000_00 }, { id: "emp-2", name: "Bala K", status: "active", basic_paise: 30_000_00 }];
const head = (formulas) => ({ id: "h1", name: "Shift allowance", side: "earning", nature: "regular", pf_wages: true, esi_wages: true, taxable: true, follows_attendance: true,
  carries_forward: true, is_active: true, people: 0, ever_given: false, formulas });
const list = (formulas) => ({ heads: [head(formulas)], earning_natures: [], deduction_natures: [], deduction_note: "", carry_note: "", not_a_head: "",
  formula: { how: "Use + - * / and brackets.", examples: ["5% of basic"], names: [{ name: "basic", what: "Basic pay" }] } });

function standIn(stub) {
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve", "finalize"] } }) });
  stub.route({ method: "GET", re: /api\/payroll\/employees\?/, reply: () => ok(PEOPLE) });
}

export const scenarios = [
  {
    id: "a-formula-is-tried-on-everybody-before-it-is-saved-and-the-head-is-given-by-it",
    title: "Setup > Own pay heads: a refusal is shown, the outcome for each person is shown before Save, and giving it by its formula sends no amount",
    async run(env) {
      const { page, stub } = env;
      standIn(stub);
      let kept = [];
      stub.route({ method: "GET", re: HEADS, reply: () => ok(list(kept)) });
      stub.route({ method: "POST", re: PREVIEW, ...refuse("\"salary\" is not one of the names a formula can use.", 422) });
      stub.route({ method: "POST", re: FORMULA, reply: (req, body) => { const b = JSON.parse(body); kept = [{ id: "f1", head_id: "h1", from_month: b.from_month, formula: b.formula }]; return ok(kept[0]); } });
      stub.route({ method: "POST", re: GIVE, reply: () => ok({ given: 2 }) });
      await page.goto(env.at("/payroll/?tab=setup"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Write its formula…" }).click();
      const box = page.getByLabel("Formula", { exact: true });
      await box.fill("5% of salary");
      await page.getByLabel("First salary month").fill("2026-10");
      await page.getByRole("button", { name: "Try it on everybody" }).click();
      await page.getByText("is not one of the names a formula can use").waitFor();
      assert.equal(await page.getByRole("button", { name: "Save the formula" }).count(), 0, "a formula nobody has seen the outcome of could be saved");
      stub.route({ method: "POST", re: PREVIEW, reply: () => ok({ head: "Shift allowance", formula: "5% of basic", total_paise: 3_500_00, people: [
        { employee_id: "emp-1", name: "Asha Rao", amount_paise: 2_000_00, problem: null }, { employee_id: "emp-2", name: "Bala K", amount_paise: 1_500_00, problem: null }] }) });
      await box.fill("5% of basic");
      await page.getByRole("button", { name: "Try it on everybody" }).click();
      await page.getByLabel("What the formula gives each person").getByText("₹2,000.00").waitFor();
      await sameTickDouble(page.getByRole("button", { name: "Save the formula" }));
      await page.getByText("The formula of Shift allowance runs from Oct 2026").waitFor();
      await expectWrites(stub, FORMULA, 1, "one save of the formula", "POST");
      assert.deepEqual(JSON.parse(stub.writesTo(FORMULA, "POST")[0].body).formula, "5% of basic");

      await page.getByRole("button", { name: "Give it to people…" }).click();
      assert.equal(await page.getByLabel("Amount a month (₹)").count(), 0, "an amount was asked for beside a formula");
      await page.getByLabel("First salary month").fill("2026-10");
      await page.getByLabel(/Everybody \(/).check();
      await page.getByRole("button", { name: "Give it to 2 people" }).click();
      await expectWrites(stub, GIVE, 1, "the head given once", "POST");
      const sent = JSON.parse(stub.writesTo(GIVE, "POST")[0].body);
      assert.deepEqual([sent.amount_paise, sent.employee_ids.length], [null, 2]);
    },
  },
  {
    id: "several-employees-are-invited-and-each-has-an-outcome",
    title: "Inputs > Invite to portal: those who can be invited are ticked, twelve go in two requests, and one that did not go says why",
    async run(env) {
      const { page, stub } = env;
      standIn(stub);
      const person = (i, over = {}) => ({ employee_id: `p${i}`, name: `Person ${String(i).padStart(2, "0")}`, department: null, email: `p${i}@example.in`, state: "not_invited", invited_at: null, can_invite: true, why_not: null, ...over });
      const people = [...Array(12)].map((_, i) => person(i + 1));
      people.push(person(13, { email: null, can_invite: false, why_not: "There is no email address on the employee's record. Add it there first." }), person(14, { state: "has_access", can_invite: false }));
      stub.route({ method: "GET", re: INVITES, reply: () => ok({ people, most_at_once: 25 }) });
      stub.route({ method: "POST", re: INVITES, reply: (req, body) => ok({ people: JSON.parse(body).employee_ids.map((id) => ({ employee_id: id, name: id, sent: id !== "p3", problem: id === "p3" ? "The mail service did not accept it." : null })) }) });
      await page.goto(env.at("/payroll/?tab=inputs"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Invite to portal" }).click();
      await page.getByText("There is no email address on the employee's record").waitFor();
      await sameTickDouble(page.getByRole("button", { name: "Send 12 invitations" }));
      await page.getByText("11 of 12 sent. The rest say why below.").waitFor();
      await page.getByText("The mail service did not accept it.").waitFor();
      await expectWrites(stub, INVITES, 2, "twelve people in two requests", "POST");
      assert.deepEqual(stub.writesTo(INVITES, "POST").map((w) => JSON.parse(w.body).employee_ids.length), [10, 2]);
      assert.equal(await page.getByRole("button", { name: "Send 0 invitations" }).isDisabled(), true, "the ones already sent stayed ticked");
    },
  },
];
