/**
 * THE CAPITAL GAINS REGISTER KEEPS WHETHER A BOND IS A NOTIFIED ZERO COUPON BOND (POST-A-741, migration 851). Income Tax > Capital
 * Gains > Register > Add Transaction: for a bond the form asks the question, with "Not recorded" as its own answer; the preview
 * and the saved entry both carry what was chosen, and a blank goes as nothing (never "no"). For equity shares it is not asked.
 * What the answer does to the tax is the server's; this drive checks only that the screen asks it and sends what was chosen.
 */
import assert from "node:assert/strict";
import { openCapitalGainsRegister, typeAndLeave } from "./dates.mjs";
import { until } from "../kit.mjs";

export const group = "zero-coupon-register";

const SAVE = /api\/income-tax\/capital-gains$/;
const COMPUTE = /api\/income-tax\/capital-gains\/compute$/;

async function asBond(env, answer) {
  const { page, stub } = env;
  await openCapitalGainsRegister(env);
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Asset Type").selectOption("bonds");
  const question = dialog.getByLabel("Register notified zero coupon bond");
  await question.waitFor();
  assert.equal(await question.inputValue(), "", "the question starts as Not recorded");
  if (answer !== null) await question.selectOption(answer);
  await typeAndLeave(page.locator("#cg-reg-purchase-date"), "10/01/2023");
  await typeAndLeave(page.locator("#cg-reg-sale-date"), "10/03/2024");
  await until(async () => stub.writesTo(COMPUTE, "POST").length > 0, "the preview request");
  const preview = JSON.parse(stub.writesTo(COMPUTE, "POST").at(-1).body);
  assert.equal(preview.is_zero_coupon_bond, answer === null ? null : answer === "yes", "the preview is computed on what will be saved");
  await page.getByRole("button", { name: "Save Transaction" }).click();
  await until(async () => stub.writesTo(SAVE, "POST").length === 1, "the save request");
  return JSON.parse(stub.writesTo(SAVE, "POST")[0].body);
}

export const scenarios = [
  {
    id: "a-bond-is-asked-and-yes-is-saved-on-the-entry",
    title: "a bond's register entry asks whether it is a notified zero coupon bond, and Yes is saved on the entry",
    async run(env) {
      const body = await asBond(env, "yes");
      assert.equal(body.is_zero_coupon_bond, true);
      assert.equal(body.asset_type, "bonds");
    },
  },
  {
    id: "not-recorded-goes-as-nothing",
    title: "a bond left Not recorded is saved as nothing, never as no",
    async run(env) {
      const body = await asBond(env, null);
      assert.equal(body.is_zero_coupon_bond, null);
    },
  },
  {
    id: "equity-shares-are-not-asked",
    title: "equity shares are not asked the zero coupon question",
    async run(env) {
      const { page } = env;
      await openCapitalGainsRegister(env);
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("Asset Type").selectOption("equity_shares");
      assert.equal(await dialog.getByLabel("Register notified zero coupon bond").count(), 0);
    },
  },
];
