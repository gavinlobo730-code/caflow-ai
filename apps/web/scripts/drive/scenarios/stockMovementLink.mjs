/**
 * A JOURNAL ROW OF A STOCK ADJUSTMENT OPENS ITS ITEM'S LEDGER ON THE MOVEMENT (POST-A-981).
 *
 *   1. the address a ledger row carries (`?tab=register&doc=<movement id>`) opens the item's ledger, on the movement's own year, with the movement ringed;
 *   2. closing the ledger closes it: the address changes under the page, and the ledger is not opened a second time;
 *   3. a movement that could not be read is said, and no ledger opens.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "stock-movement-link";

const ITEM = { id: "it-1", name: "Steel rod", description: null, hsn_sac: "7214", unit: "KGS", is_active: true, stock_qty_units: 8, avg_cost_paise: 10000, stock_value_paise: 80000 };
const LINE = (id, movement_date, movement_type, quantity_delta) => ({
  id, movement_date, movement_type, quantity_delta, unit_cost_paise: 10000, value_delta_paise: 0, running_qty_units: "8", running_avg_cost_paise: 10000,
  running_value_paise: 80000, balance_qty_units: "8", balance_value_paise: 80000, reference_no: id, source_type: "adjustment", source_id: null, notes: null,
});
const EDGE = { qty_units: "8", value_paise: 80000, as_at: null };

async function arrive(env, movement) {
  const { page, stub } = env;
  const asked = [];
  stub.route({ method: "GET", re: /api\/inventory\/items\?/, reply: () => ok([ITEM]) });
  stub.route({ method: "GET", re: /api\/inventory\/movements\/mv-2/, reply: movement });
  stub.route({ method: "GET", re: /api\/inventory\/items\/it-1\/ledger/, reply: (req) => {
    asked.push(String(req.url ?? req));
    return ok({ item: ITEM, opening: EDGE, closing: EDGE, lines: [LINE("mv-1", "2024-05-01", "purchase", "10"), LINE("mv-2", "2024-05-10", "adjustment", "-2")] });
  } });
  await page.goto(env.at("/inventory/?tab=register&doc=mv-2"), { waitUntil: "networkidle" });
  return asked;
}

const found = () => ok({ id: "mv-2", service_catalogue_id: "it-1", movement_date: "2024-05-10" });
const ledger = (page) => page.getByRole("dialog", { name: /Steel rod/ });

export const scenarios = [
  {
    id: "the-link-opens-the-ledger-on-the-movement-and-closing-it-closes-it",
    title: "a ledger row's link opens the item's ledger on the movement's year with the movement ringed, and closing it does not open it again",
    async run(env) {
      const { page } = env;
      await arrive(env, found);
      await ledger(page).waitFor();
      const ringed = ledger(page).locator("tr.ring-2");
      await ringed.first().waitFor();
      assert.equal(await ringed.count(), 1);
      assert.match(await ringed.innerText(), /mv-2/);
      await ledger(page).getByText("Reset to FY 2024-25").waitFor();
      await page.keyboard.press("Escape");
      await until(async () => (await ledger(page).count()) === 0, "the ledger did not close");
      await page.waitForTimeout(600);
      assert.equal(await ledger(page).count(), 0, "the ledger opened again by itself");
    },
  },
  {
    id: "a-movement-that-could-not-be-read-is-said",
    title: "a movement the server does not find opens nothing and says so",
    async run(env) {
      const { page } = env;
      await arrive(env, () => refuse(404, "Stock movement not found."));
      await page.getByText(/could not be read, so its item's ledger is not open/).waitFor();
      assert.equal(await ledger(page).count(), 0);
    },
  },
];
