/**
 * A DISPOSAL RECORDED BY MISTAKE IS TAKEN BACK (POST-A-773, migration 870). Fixed Assets > Disposal: the disposals on record are listed under the
 * assets that can be sold; taking one back is asked first, puts the asset back among them and says so; a refusal is said in the server's words and
 * the disposal stays on the list; a member who may only read has nothing to press.
 *
 * Its dates are the server's own days, so it has no zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";

export const group = "disposal-taken-back";

const REFUSED = "The bank line of 06 Oct 2026 is tied to this sale's entry. Untie it on the Bank tab first, so that the money is not left without an entry behind it.";
const asset = (id, asset_name, is_disposed) => ({ id, asset_code: id.toUpperCase(), asset_name, asset_category: "Plant & Machinery", purchase_date: "2024-04-01",
  purchase_cost_paise: 12_00_000_00, salvage_value_paise: 0, depreciation_method: "SL", useful_life_years: 15, wdv_rate_percent: null,
  accumulated_depreciation_paise: 1_83_666_66, is_disposed, disposal_date: is_disposed ? "2026-10-05" : null });

async function open(env, state) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { fixed_asset: ["read", "write"], accounting: state.may ?? ["read", "write"] } }) });
  stub.route({ method: "GET", re: /api\/fixed-assets\?client_id=/, reply: () => ok([asset("fa-1", "Press", false), asset("fa-7", "Lathe", state.sold)]) });
  await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Disposal", exact: true }).click();
  await recorded(page).waitFor();
}
const recorded = (page) => page.getByRole("region", { name: "Disposals recorded" });
const takeBack = (page) => recorded(page).getByRole("button", { name: "Take back the disposal of Lathe" });

export const scenarios = [
  {
    id: "a-disposal-is-taken-back-after-it-is-asked",
    title: "taking a disposal back is asked first, puts the asset back among those that can be sold, and says so",
    async run(env) {
      const { page, stub } = env;
      const state = { sold: true };
      let asked = 0;
      stub.route({ method: "POST", re: /fixed-assets\/fa-7\/dispose\/take-back$/, reply: () => { asked += 1; state.sold = false; return ok({ asset_id: "fa-7", disposed: false }); } });
      await open(env, state);
      assert.equal(await page.getByRole("button", { name: "Dispose", exact: true }).count(), 1, "a sold asset is offered for sale");
      await takeBack(page).click();
      await page.getByText("Take this disposal back?").waitFor();
      await page.getByRole("button", { name: "Cancel" }).click();
      assert.equal(asked, 0, "it was taken back without an answer");
      await takeBack(page).click();
      await page.getByRole("button", { name: "Take back", exact: true }).click();
      await page.getByText(/Lathe is on the register again as it stood before the sale/).waitFor();
      await page.getByRole("button", { name: "Dispose", exact: true }).nth(1).waitFor();
      assert.equal(asked, 1);
      assert.equal(await takeBack(page).count(), 0, "a disposal taken back is still listed");
    },
  },
  {
    id: "a-refusal-is-said-and-a-reader-has-no-button",
    title: "a disposal that cannot be taken back says why and stays listed; a member who may only read has nothing to press",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: /fixed-assets\/fa-7\/dispose\/take-back$/, status: 409, reply: () => ({ detail: REFUSED }) });
      await open(env, { sold: true });
      await takeBack(page).click();
      await page.getByRole("button", { name: "Take back", exact: true }).click();
      await page.getByText(REFUSED, { exact: true }).waitFor();
      assert.equal(await takeBack(page).count(), 1);
      await open(env, { sold: true, may: ["read"] });
      assert.match(await recorded(page).innerText(), /Lathe/);
      assert.equal(await recorded(page).getByRole("button").count(), 0);
    },
  },
];
