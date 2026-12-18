/**
 * The Receipts tab says a foreign-currency receipt's exchange difference (POST-A-752), driven in a browser against a stubbed server.
 *
 * A foreign-currency receipt relieves each invoice at the invoice's own booked rate, and the gap from the rate the money came in at is
 * booked to the foreign exchange account (the receipt's single translation, migration 781). So on such a receipt Allocated plus
 * Unallocated is not the Amount, and the tab used to leave the CA to work out why. It now shows the server's own record of the
 * difference beside the two columns, only when a foreign-currency receipt is in view:
 *
 *   1. a list of rupee receipts shows no such column and no note;
 *   2. with foreign-currency receipts in view, a recorded gain and a recorded loss are shown as the server wrote them, a foreign
 *      receipt with no record shows nil (the server writes none where there was no difference), a rupee receipt shows a dash, and
 *      the note says the three columns add up to the Amount. On a phone the figure is in the card's details, one tap away, as
 *      Allocated and Unallocated are;
 *   3. when the server cannot read them, a foreign receipt says "not read" and the note says so, never a nil.
 *
 * The figures are the receipts API's (`GET /api/receipts/exchange-differences`): the browser reads no FX record table (POST-A-299).
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { CUSTOMER } from "../fixtures.mjs";

export const group = "receipt-exchange-difference";

const base = {
  customer_id: CUSTOMER.id, tds_paise: 0, payment_mode: "bank", bank_account_id: null, reference_no: null, is_reversed: false,
  customers: { name: CUSTOMER.name },
};

/** A rupee receipt: no currency recorded, as the server writes one. */
const RUPEE = { ...base, id: "r1", receipt_no: "RCT-0001", receipt_date: "2026-10-02", amount_paise: 5_000_000, allocated_paise: 5_000_000,
  unallocated_paise: 0, txn_currency: null };
/** $100 billed at ₹80 and received at ₹82: ₹8,200 in, ₹8,000 relieved, ₹200 gain. */
const GAIN = { ...base, id: "r2", receipt_no: "RCT-0002", receipt_date: "2026-10-05", amount_paise: 820_000, allocated_paise: 800_000,
  unallocated_paise: 0, txn_currency: "USD" };
/** $100 billed at ₹80 and received at ₹78.50: ₹7,850 in, ₹8,000 relieved, ₹150 loss. */
const LOSS = { ...base, id: "r3", receipt_no: "RCT-0003", receipt_date: "2026-10-09", amount_paise: 785_000, allocated_paise: 800_000,
  unallocated_paise: 0, txn_currency: "USD" };
/** Received at the invoice's own rate: no difference, so the server wrote no record. */
const NIL = { ...base, id: "r4", receipt_no: "RCT-0004", receipt_date: "2026-10-12", amount_paise: 800_000, allocated_paise: 800_000,
  unallocated_paise: 0, txn_currency: "USD" };

/** What the receipts API serves (`GET /api/receipts/exchange-differences`): the server's record of each realised difference, a gain positive. */
const FX = [
  { receipt_id: "r2", base_delta_paise: 20_000 },
  { receipt_id: "r3", base_delta_paise: -15_000 },
];
const FX_ROUTE = /api\/receipts\/exchange-differences\?/;

async function atReceipts(env, receipts, fx) {
  const { page, stub } = env;
  stub.setTable("receipts", receipts);
  stub.setTable("customers", [CUSTOMER]);
  // `fx` is the list the server serves, or a refusal (`refuse(...)`) where the read is to fail.
  stub.route({ method: "GET", re: FX_ROUTE, ...(Array.isArray(fx) ? { reply: () => ok({ differences: fx }) } : fx) });
  await page.goto(env.at("/sales/?tab=receipts"), { waitUntil: "networkidle" });
  await page.getByRole("row", { name: /RCT-0001/ }).first().waitFor();
}

/** A row's text. On a phone a row is a card showing its title, main figure and three details, the rest one tap away under
 *  "Show details" (the shared table's own rule), so the card is opened first where that button is shown. */
async function rowText(page, no) {
  const row = page.getByRole("row", { name: new RegExp(no) }).first();
  const more = row.getByRole("button", { name: "Show details" });
  if (await more.isVisible().catch(() => false)) await more.click();
  return (await row.innerText()).replace(/\s+/g, " ");
}

export const scenarios = [
  {
    id: "a-list-of-rupee-receipts-shows-no-exchange-difference",
    title: "A list of rupee receipts shows no Exchange difference column and no note about one",
    async run(env) {
      const { page } = env;
      await atReceipts(env, [RUPEE], []);
      assert.strictEqual(await page.getByRole("columnheader", { name: "Exchange difference", includeHidden: true }).count(), 0,
        "a list with no foreign-currency receipt showed an Exchange difference column");
      assert.strictEqual(await page.getByText("On a foreign-currency receipt, Allocated").count(), 0,
        "a list with no foreign-currency receipt showed the note about exchange differences");
    },
  },
  {
    id: "a-foreign-receipts-exchange-difference-is-shown-beside-allocated-and-unallocated",
    title: "A recorded gain and loss are shown as the server wrote them, an unrecorded one as nil, a rupee receipt as a dash, with the note",
    async run(env) {
      const { page } = env;
      await atReceipts(env, [RUPEE, GAIN, LOSS, NIL], FX);
      // On a phone the table's heading row is hidden (each row is a card), so the heading is asked to exist, not to be seen.
      await page.getByRole("columnheader", { name: "Exchange difference", includeHidden: true }).waitFor({ state: "attached" });
      await until(async () => (await rowText(page, "RCT-0002")).includes("₹200.00 gain"), "the ₹200 gain on RCT-0002")
        .catch(async (e) => { throw new Error(`${e.message}; the row read: ${await rowText(page, "RCT-0002")}`); });
      assert.ok((await rowText(page, "RCT-0003")).includes("₹150.00 loss"), `RCT-0003 read: ${await rowText(page, "RCT-0003")}`);
      assert.ok(/\bnil\b/.test(await rowText(page, "RCT-0004")), `RCT-0004 read: ${await rowText(page, "RCT-0004")}`);
      const rupee = await rowText(page, "RCT-0001");
      assert.ok(!/gain|loss|\bnil\b/.test(rupee), `the rupee receipt showed an exchange difference: ${rupee}`);
      await page.getByText("so Allocated + Unallocated + Exchange difference is the Amount").waitFor();
    },
  },
  {
    id: "an-exchange-difference-the-server-could-not-read-is-said-and-is-never-a-nil",
    title: "When the server cannot read the exchange differences, a foreign receipt says \"not read\" and the note says so, never a nil",
    async run(env) {
      const { page } = env;
      await atReceipts(env, [RUPEE, GAIN, NIL], refuse("The receipts' exchange differences could not be read just now.", 503));
      await page.getByText("The exchange differences could not be read just now").waitFor();
      for (const no of ["RCT-0002", "RCT-0004"]) {
        const text = await rowText(page, no);
        assert.ok(/not read/.test(text) && !/\bnil\b|gain|loss/.test(text), `${no} read: ${text}`);
      }
    },
  },
];
