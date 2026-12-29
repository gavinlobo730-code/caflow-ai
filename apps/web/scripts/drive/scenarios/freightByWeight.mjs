/**
 * FREIGHT SHARED BY WEIGHT (POST-B-224), driven against a stand-in server: an item with no weight is named, its weight is typed on the bill, what was typed is what is sent, and a
 * refusal leaves it in the box.
 */
import assert from "node:assert/strict";
import { billRow } from "../fixtures.mjs";
import { ok, refuse } from "../stub.mjs";
import { expectWrites, sameTickDouble } from "../kit.mjs";

export const group = "freight-by-weight";

const BILL = "b9";
const AT = new RegExp(`purchase-bills/${BILL}/landed-costs`);
const KEEP = new RegExp(`purchase-bills/${BILL}/item-measures`);

const line = (n, name, measure, landed) => ({ line_id: `l${n}`, item_id: `i${n}`, item_name: name, measure, quantity: "10", own_cost_paise: 100000, landed_cost_paise: landed, total_cost_paise: 100000 + landed });
const answer = (foam) => ({
  found: true, bill_no: "GS/114", bill_status: "draft", basis: "weight", basis_label: "By weight", client_basis: "weight", bill_basis: null, basis_is_recorded: true,
  bases: [{ value: "value", label: "By value" }, { value: "weight", label: "By weight" }],
  charges: [{ id: "c1", description: "Freight", amount_paise: 6000, source: "manual", notes: null, is_applied: false, why_not_in_cost: null }],
  lines: [line(1, "Steel rod", "50", foam ? 5000 : 0), line(2, "Foam cushion", foam, foam ? 1000 : 0)],
  total_paise: foam ? 6000 : 0, unapportioned_paise: foam ? 0 : 6000, gaps: foam ? [] : ["No weight is recorded for Foam cushion, so the charges cannot be split by weight."], notes: [],
  measure: { name: "weight_kg", label: "Weight of one unit, in kilograms", why: "It is kept on the item, so it is typed once." },
  freight_outward_is_not_cost: "Freight outward is a selling cost and is not recorded here.",
});

async function atThePanel(env, reply) {
  const { page, stub } = env;
  stub.setTable("purchase_bills", [billRow("draft", BILL)]);
  stub.route({ method: "GET", re: AT, reply });
  await page.goto(env.at("/purchases/?tab=bills"), { waitUntil: "networkidle" });
  await page.getByLabel(/Actions for bill/).first().click();
  await page.getByRole("button", { name: "Landed costs", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "Landed costs", exact: true });
  await panel.getByText("No weight is recorded for Foam cushion").waitFor();
  return panel;
}

export const scenarios = [
  {
    id: "a-missing-weight-is-typed-on-the-bill-and-sent-once-as-typed",
    title: "The item with no weight is named, only the changed box is sent, twice in one tick sends once, and the split follows",
    async run(env) {
      const { stub } = env;
      let kept = null;
      const panel = await atThePanel(env, () => ok(answer(kept)));
      stub.route({ method: "PUT", re: KEEP, reply: () => { kept = "10"; return ok({ ok: true, kept: 1 }); } });
      const box = panel.getByLabel("Weight of one unit, in kilograms: Foam cushion");
      assert.equal(await panel.getByLabel("Weight of one unit, in kilograms: Steel rod").inputValue(), "50");
      assert.equal(await panel.getByRole("button", { name: "Save these" }).isDisabled(), true);
      await box.fill("10.5");
      await sameTickDouble(panel.getByRole("button", { name: "Save these" }));
      await panel.getByText("₹10.00").waitFor();
      await expectWrites(stub, KEEP, 1, "one save of the weights", "PUT");
      assert.deepEqual(JSON.parse(stub.writesTo(KEEP, "PUT")[0].body), { client_id: env.clientId, name: "weight_kg", figures: { i2: "10.5" } });
      assert.equal(await panel.getByText("No weight is recorded").count(), 0);
      assert.equal(await box.inputValue(), "10");
    },
  },
  {
    id: "a-refused-weight-stays-in-its-box",
    title: "A refusal is shown in its own words and the figure stays where it was typed",
    async run(env) {
      const { stub } = env;
      const panel = await atThePanel(env, () => ok(answer(null)));
      stub.route({ method: "PUT", re: KEEP, ...refuse("Foam cushion: Weight of one unit, in kilograms is a number.", 422) });
      const box = panel.getByLabel("Weight of one unit, in kilograms: Foam cushion");
      await box.fill("heavy");
      await panel.getByRole("button", { name: "Save these" }).click();
      await panel.getByText("in kilograms is a number").waitFor();
      assert.equal(await box.inputValue(), "heavy");
    },
  },
];
