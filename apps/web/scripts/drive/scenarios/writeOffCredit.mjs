/**
 * WHOSE CREDIT GOES BACK WHEN STOCK IS LOST (POST-B-223), driven against a stand-in server: the bills the server proposes, a person's own answer sent with the adjustment, and a box
 * that cannot be read stopping the save.
 */
import assert from "node:assert/strict";
import { expectWrites, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "write-off-credit";

const ITEM = "77777777-7777-4777-8777-777777777777";
const ASK = /api\/inventory\/items\/[^/]+\/write-off-credit/;
const ADJUST = /api\/inventory\/items\/[^/]+\/adjust/;

const answer = (first, second) => ({
  bills: [{ bill_id: "A", bill_no: "A-17", bill_date: "2025-08-01", on_hand: "10", quantity: first, credit_paise: first ? 28000 : 0 },
    { bill_id: "B", bill_no: "B-22", bill_date: "2026-05-01", on_hand: "10", quantity: second, credit_paise: second ? 3600 : 0 }],
  at_a_rate: null, cgst_paise: second ? 1800 : 0, sgst_paise: second ? 1800 : 0, igst_paise: first ? 28000 : 0, cess_paise: 0, total_paise: (first ? 28000 : 0) + (second ? 3600 : 0),
  said: ["The credit taken on the bills, as those bills charged it."],
});

async function atTheAdjustment(env, reply) {
  const { page, stub } = env;
  const row = { id: ITEM, name: "Widget", kind: "good", unit: "NOS", gst_rate_bps: 1800, stock_qty_units: "20", avg_cost_paise: 10000, stock_value_paise: 200000, hsn_sac: null, is_active: true };
  stub.route({ method: "GET", re: /api\/inventory\/items\?/, reply: () => ok([row]) });
  stub.route({ method: "GET", re: /api\/inventory\/items\/[^/]+\/ledger/, reply: () => ok({ rows: [], opening: null, closing: null }) });
  stub.route({ method: "POST", re: ASK, reply });
  await page.goto(env.at("/inventory/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Adjust", exact: true }).first().click();
  const box = page.getByRole("dialog", { name: /Adjust Stock/ });
  // A write-off and a surplus are opposite entries: which one is asked before its reason can be (POST-A-998).
  assert.equal(await box.getByLabel("Direction").inputValue(), "", "the form picked a write-off for the person");
  await box.getByLabel("Quantity").fill("12");
  await box.getByRole("button", { name: "Save Adjustment" }).click();
  await box.getByText("Say whether the stock went down or up.").waitFor();
  await box.getByLabel("Direction").selectOption("decrease");
  await box.getByLabel("Reason").selectOption("damage");
  await box.getByLabel("Quantity").fill("12");
  return box;
}
const asked = (stub) => stub.writesTo(ASK, "POST").map((w) => JSON.parse(w.body));

export const scenarios = [
  {
    id: "the-oldest-bills-are-proposed-and-a-changed-answer-is-what-is-sent",
    title: "The bills proposed are shown with their credit; units changed on one bill are asked about and are what the adjustment sends",
    async run(env) {
      const { stub } = env;
      const box = await atTheAdjustment(env, (req, body) => ok(JSON.parse(body).bills === null ? answer("10", "2") : answer(null, "4")));
      stub.route({ method: "POST", re: ADJUST, reply: () => ok({ id: "m1" }) });
      const panel = box.getByRole("region", { name: "Credit to give back" });
      await panel.getByText("₹316.00 goes back").waitFor();
      await panel.getByLabel("Units lost from bill A-17").fill("0");
      await panel.getByLabel("Units lost from bill B-22").fill("4");
      await panel.getByText("₹36.00 goes back").waitFor();
      assert.deepEqual(asked(stub).at(-1).bills, [{ bill_id: "B", quantity: 4 }]);
      await box.getByRole("button", { name: "Save Adjustment" }).click();
      await expectWrites(stub, ADJUST, 1, "one adjustment", "POST");
      const sent = JSON.parse(stub.writesTo(ADJUST, "POST")[0].body);
      assert.deepEqual([sent.reverse_itc, sent.bills, sent.itc_reversal_is_interstate], [true, [{ bill_id: "B", quantity: 4 }], undefined]);
    },
  },
  {
    id: "units-on-no-bill-ask-where-they-were-bought-and-nothing-is-picked",
    title: "Units on no bill: what goes back waits for where they were bought, nothing is picked, and the answer is what the adjustment sends",
    async run(env) {
      const { stub } = env;
      const at = (said) => ({ bills: [], at_a_rate: { quantity: "12", credit_paise: said === undefined ? 0 : 21600, unsaid_paise: said === undefined ? 21600 : 0 }, cgst_paise: said === false ? 10800 : 0,
        sgst_paise: said === false ? 10800 : 0, igst_paise: said ? 21600 : 0, cess_paise: 0, total_paise: said === undefined ? 0 : 21600, said: ["12 units came on no bill recorded here."] });
      const box = await atTheAdjustment(env, (req, body) => ok(at(JSON.parse(body).itc_reversal_is_interstate)));
      stub.route({ method: "POST", re: ADJUST, reply: () => ok({ id: "m1" }) });
      const panel = box.getByRole("region", { name: "Credit to give back" });
      await panel.getByText("₹216.00 more goes back once you say where the units on no bill were bought").waitFor();
      const where = panel.getByLabel("Where the units on no bill were bought");
      assert.equal(await where.inputValue(), "", "where the goods were bought was picked for the person");
      await where.selectOption("yes");
      await panel.getByText("integrated tax ₹216.00").waitFor();
      await box.getByRole("button", { name: "Save Adjustment" }).click();
      await expectWrites(stub, ADJUST, 1, "one adjustment", "POST");
      assert.equal(JSON.parse(stub.writesTo(ADJUST, "POST")[0].body).itc_reversal_is_interstate, true);
    },
  },
  {
    id: "a-box-that-cannot-be-read-stops-the-save-and-a-refusal-is-shown",
    title: "Units that cannot be read are named and nothing is saved; what the server refuses is shown in its words",
    async run(env) {
      const { stub } = env;
      const box = await atTheAdjustment(env, () => ok(answer("10", "2")));
      const panel = box.getByRole("region", { name: "Credit to give back" });
      await panel.getByText("₹316.00 goes back").waitFor();
      await panel.getByLabel("Units lost from bill A-17").fill("ten");
      await box.getByRole("button", { name: "Save Adjustment" }).click();
      await until(async () => (await box.getByText("The units of bill A-17 are not readable").count()) >= 2, "the box to be named beside it and at the save");
      await expectWrites(stub, ADJUST, 0, "no adjustment", "POST");
      stub.route({ method: "POST", re: ASK, ...refuse("Bill A-17 brought 10 units. 11 cannot have come on it.", 422) });
      await panel.getByLabel("Units lost from bill A-17").fill("11");
      await panel.getByText("11 cannot have come on it").waitFor();
    },
  },
];
