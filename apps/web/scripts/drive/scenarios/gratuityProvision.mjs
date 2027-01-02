/**
 * YEAR END > GRATUITY OWED TO THE STAFF (POST-B-163).
 *
 *   1. an actuary's figure goes as typed, grouped the Indian way, with who made it, and no entry of the browser's own;
 *   2. payroll's figure is shown person by person before it can be recorded, and only the choice is sent;
 *   3. a year with none needs its reason, which is all that is sent;
 *   4. the server's refusal is said in its words and keeps what was typed;
 *   5. two clicks in one tick record it once.
 */
import assert from "node:assert/strict";
import { sameTickDouble } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { openGratuityProvision } from "./dates.mjs";

export const group = "year-end-gratuity";

const PUT = /api\/year-end\/eng-1\/gratuity-provision$/;
const sentTo = (stub) => stub.writesTo(PUT).map((w) => (typeof w.body === "string" ? JSON.parse(w.body) : w.body));

export const scenarios = [
  {
    id: "an-actuarys-figure-goes-as-typed",
    title: "Year-end > Gratuity: an actuary's figure is sent as typed with who made it and when, and no figure of the browser's",
    async run(env) {
      const panel = await openGratuityProvision(env);
      await panel.locator("#gratuity-valued-on").fill("31/03/2026");
      await panel.getByLabel(/^Held by a gratuity fund/).fill("1,20,000");
      await panel.getByRole("button", { name: "Record it and prepare the entry", exact: true }).click();
      await panel.getByRole("button", { name: "Answer it", exact: true }).waitFor();
      assert.deepEqual(sentTo(env.stub), [{ basis: "actuary", obligation_paise: 50000000, fund_paise: 12000000, valued_by: "A Rao, FIAI", valued_on: "2026-03-31", reason: null }]);
    },
  },
  {
    id: "payrolls-figure-is-seen-before-it-is-recorded",
    title: "Year-end > Gratuity: payroll's figure is shown person by person before it can be recorded, and only the choice is sent",
    async run(env) {
      env.stub.route({ method: "GET", re: /gratuity-provision\/working$/, reply: () => ok({
        rows: [{ employee_id: "e1", name: "Asha Rao", years: 7, wages_paise: 5200000, earned_paise: 21000000, payable_now_paise: 21000000 },
          { employee_id: "e2", name: "Ravi Kumar", years: 2, wages_paise: 2600000, earned_paise: 3000000, payable_now_paise: 0 }],
        earned_paise: 24000000, payable_now_paise: 21000000, gaps: ["Meera: no joining date is recorded."], changed: null }) });
      const panel = await openGratuityProvision(env);
      await panel.getByLabel("What this year's accounts carry", { exact: true }).selectOption("formula");
      const save = panel.getByRole("button", { name: "Record it and prepare the entry", exact: true });
      assert.equal(await save.isDisabled(), true, "a figure nobody has seen could be recorded");
      await panel.getByRole("button", { name: "Work it out", exact: true }).click();
      await panel.getByText("₹2,40,000", { exact: false }).first().waitFor();
      await panel.getByText("Meera: no joining date is recorded.").waitFor();
      await save.click();
      await panel.getByRole("button", { name: "Answer it", exact: true }).waitFor();
      assert.deepEqual(sentTo(env.stub), [{ basis: "formula", obligation_paise: null, fund_paise: 0, valued_by: null, valued_on: null, reason: null }]);
    },
  },
  {
    id: "none-needs-its-reason-and-a-refusal-keeps-it",
    title: "Year-end > Gratuity: none is recorded with why, and a refusal is shown in the server's words with the reason still in its box",
    async run(env) {
      const panel = await openGratuityProvision(env, { said: false, put: refuse("Say why no gratuity is provided for this year.", 422) });
      // The three answers are opposite statements about the accounts, so the form starts on none of them (POST-A-998).
      assert.equal(await panel.getByLabel("What this year's accounts carry", { exact: true }).inputValue(), "", "an answer was picked for the person");
      assert.equal(await panel.getByRole("button", { name: "Record it and prepare the entry", exact: true }).isDisabled(), true, "nothing chosen could be recorded");
      await panel.getByLabel("What this year's accounts carry", { exact: true }).selectOption("not_provided");
      await panel.getByLabel("Why none is provided", { exact: true }).fill("Everybody is covered by an insurer");
      await panel.getByRole("button", { name: "Record that none is provided", exact: true }).click();
      await panel.getByText("Say why no gratuity is provided for this year.").waitFor();
      assert.equal(await panel.getByLabel("Why none is provided", { exact: true }).inputValue(), "Everybody is covered by an insurer");
      assert.deepEqual(sentTo(env.stub), [{ basis: "not_provided", obligation_paise: null, fund_paise: 0, valued_by: null, valued_on: null, reason: "Everybody is covered by an insurer" }]);
    },
  },
  {
    id: "two-clicks-record-once",
    title: "Year-end > Gratuity: two clicks in one tick record it once",
    async run(env) {
      const panel = await openGratuityProvision(env);
      await panel.locator("#gratuity-valued-on").fill("31/03/2026");
      await sameTickDouble(panel.getByRole("button", { name: "Record it and prepare the entry", exact: true }));
      await panel.getByRole("button", { name: "Answer it", exact: true }).waitFor();
      assert.equal(env.stub.writesTo(PUT).length, 1);
    },
  },
];
