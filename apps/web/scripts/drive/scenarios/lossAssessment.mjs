/**
 * Group: the assessment of a brought-forward loss, recorded on the Tax Computation screen (POST-A-367; Form 3CD clause 32(a) column 7),
 * driven in a browser.
 *
 *   1. a loss with no assessment says so in words; the dialog keeps Record disabled until the amount, the order and the reason are typed,
 *      a same-tick double click sends ONE request carrying the paise converted from the rupees typed, the order and the reason, the dialog
 *      closes and the losses are read again (the screen does not work out what the record holds);
 *   2. the server's refusal is shown in the dialog in its own words and the dialog stays open;
 *   3. a loss with an assessment states it with its order, the dialog opens filled, and "Clear the assessment" sends nulls with the reason;
 *   4. a person without the compute tier sees the line and no control.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { sameTickDouble, expectWrites, until } from "../kit.mjs";
import { CLIENT_ROW } from "../fixtures.mjs";

export const group = "loss-assessment";

const LOSS = {
  id: "loss-1", client_id: CLIENT_ROW.id, assessment_year: "2023-24", loss_type: "business", original_amount_paise: 1_000_000_00,
  remaining_amount_paise: 1_000_000_00, utilized_amount_paise: 0, expiry_assessment_year: "2031-32", utilisations: {},
  assessed_amount_paise: null, assessment_order_reference: null,
};
const ORDER = "s.143(3) order dated 12-03-2025";
const ASSESS_ROUTE = /itr\/bf-losses\/loss-1\/assessment$/;

async function atTheLosses(env, actions, loss) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: actions } }) });
  stub.route({ method: "GET", re: /income-tax\/financial-years$/,
               reply: () => ok({ financial_years: [{ fy: "2026-27", verified: true }, { fy: "2025-26", verified: true }], current_fy: "2026-27" }) });
  stub.route({ method: "GET", re: /itr\/bf-losses\?client_id=/, reply: () => ok([{ ...loss(), uses: [], hand_recorded_paise: 0 }]) });
  stub.setTable("brought_forward_losses", [loss()]);
  await page.goto(`${env.base}/clients/${CLIENT_ROW.id}/tax/computation/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Brought Forward Losses/ }).click();
  await page.getByText(/business Loss/i).first().waitFor();
}

export const scenarios = [
  {
    id: "an-assessment-is-recorded-with-its-order-in-one-request",
    title: "no assessment is said in words; Record waits for the amount, the order and the reason; a double click sends one request in paise",
    async run(env) {
      const { page, stub } = env;
      let current = LOSS;
      await atTheLosses(env, ["read", "compute"], () => current);
      await page.getByText("Assessment: not recorded").waitFor();
      stub.route({ method: "POST", re: ASSESS_ROUTE, reply: () => {
        current = { ...LOSS, assessed_amount_paise: 800_000_00, assessment_order_reference: ORDER };
        stub.setTable("brought_forward_losses", [current]);
        return ok({ state: "written", loss_id: "loss-1", message: `The loss is recorded as assessed at ₹8,00,000.00 by ${ORDER}.` });
      } });
      await page.getByRole("button", { name: "Record the assessment" }).click();
      const dialog = page.getByRole("dialog");
      const record = dialog.getByRole("button", { name: "Record", exact: true });
      assert.equal(await record.isDisabled(), true, "Record was live with nothing typed");
      await dialog.getByLabel("Amount of the loss as assessed (₹)").fill("8,00,000");
      await dialog.getByLabel("Order that assessed it").fill(ORDER);
      assert.equal(await record.isDisabled(), true, "Record was live with no reason typed");
      await dialog.getByLabel("Why is this being recorded?").fill("Assessment order received");
      await sameTickDouble(record);
      await expectWrites(stub, ASSESS_ROUTE, 1, "two same-tick clicks on Record");
      const body = JSON.parse(stub.writesTo(ASSESS_ROUTE)[0].body);
      assert.deepEqual(body, { assessed_amount_paise: 800_000_00, assessment_order_reference: ORDER, reason: "Assessment order received" });
      await dialog.waitFor({ state: "detached" });
      await page.getByText(`Assessed at ₹8,00,000 by ${ORDER}`).waitFor();
    },
  },
  {
    id: "a-refused-assessment-is-said-in-the-dialog",
    title: "the server's refusal is shown in the dialog in its own words and the dialog stays open",
    async run(env) {
      const { page, stub } = env;
      await atTheLosses(env, ["read", "compute"], () => LOSS);
      const sentence = "This loss record could not be written with your access, so it was left as it was.";
      stub.route({ method: "POST", re: ASSESS_ROUTE, ...refuse(sentence, 403) });
      await page.getByRole("button", { name: "Record the assessment" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("Amount of the loss as assessed (₹)").fill("800000");
      await dialog.getByLabel("Order that assessed it").fill(ORDER);
      await dialog.getByLabel("Why is this being recorded?").fill("Assessment order received");
      await dialog.getByRole("button", { name: "Record", exact: true }).click();
      await dialog.getByText(sentence).waitFor();
      assert.equal(await dialog.count(), 1, "the dialog closed over a refusal");
    },
  },
  {
    id: "a-held-assessment-is-stated-and-can-be-cleared",
    title: "a loss with an assessment states it with its order; the dialog opens filled and Clear sends nulls with the reason",
    async run(env) {
      const { page, stub } = env;
      const held = { ...LOSS, assessed_amount_paise: 800_000_00, assessment_order_reference: ORDER };
      await atTheLosses(env, ["read", "compute"], () => held);
      await page.getByText(`Assessed at ₹8,00,000 by ${ORDER}`).waitFor();
      stub.route({ method: "POST", re: ASSESS_ROUTE, reply: () => ok({ state: "written", loss_id: "loss-1", message: "The assessment was taken off this loss." }) });
      await page.getByRole("button", { name: "Change the assessment" }).click();
      const dialog = page.getByRole("dialog");
      assert.equal(await dialog.getByLabel("Order that assessed it").inputValue(), ORDER);
      assert.equal(await dialog.getByLabel("Amount of the loss as assessed (₹)").inputValue(), "800000.00");
      const clear = dialog.getByRole("button", { name: "Clear the assessment" });
      assert.equal(await clear.isDisabled(), true, "Clear was live with no reason typed");
      await dialog.getByLabel("Why is this being recorded?").fill("Recorded against the wrong loss");
      await clear.click();
      await until(async () => stub.writesTo(ASSESS_ROUTE).length === 1, "the clear to be sent");
      assert.deepEqual(JSON.parse(stub.writesTo(ASSESS_ROUTE)[0].body),
        { assessed_amount_paise: null, assessment_order_reference: null, reason: "Recorded against the wrong loss" });
    },
  },
  {
    id: "a-person-without-compute-sees-the-line-and-no-control",
    title: "a person who may read but not compute income tax sees the assessment line and is offered no control",
    async run(env) {
      const { page } = env;
      await atTheLosses(env, ["read"], () => LOSS);
      await page.getByText("Assessment: not recorded").waitFor();
      assert.equal(await page.getByRole("button", { name: /Record the assessment|Change the assessment/ }).count(), 0);
    },
  },
];
