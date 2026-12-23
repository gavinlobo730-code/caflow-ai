/**
 * A PICKER OVER FIVE THOUSAND NAMES OPENS AT ONCE AND SEARCHES ALL OF THEM (POST-B-291), driven in a browser against a stand-in server.
 *
 * The client's customers are read whole and searched in the browser, so nothing is missing from a search. What was slow was DRAWING every one
 * of them each time the list opened. It draws the first hundred and says how many more there are; the name typed is looked for in all of them.
 */
import assert from "node:assert/strict";
import { CUSTOMER } from "../fixtures.mjs";

export const group = "long-picker";

const MANY = Array.from({ length: 5000 }, (_, i) => ({ ...CUSTOMER, id: `c-${i}`, name: `Trader ${String(i).padStart(4, "0")}` }));

/** The rows of the list itself: a plain `option` role also names the choices of every ordinary select on the form. */
const drawnRows = (page) => page.locator("[role=listbox] [role=option]");

export const scenarios = [
  {
    id: "five-thousand-customers-open-at-once-and-the-last-is-found",
    title: "New invoice: the customer list of 5,000 draws a hundred, says how many more, and finds the last by its name",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("customers", MANY);
      await page.goto(env.at("/sales/invoices/new/edit/"), { waitUntil: "networkidle" });
      const box = page.locator('button[aria-label="Customer"]');
      const before = Date.now();
      await box.click();
      await drawnRows(page).first().waitFor();
      const took = Date.now() - before;
      const rows = await drawnRows(page).count();
      if (process.env.DRIVE_SAYS) console.log(`      opened in ${took} ms with ${rows} rows drawn`);
      assert.ok(rows <= 101, `${rows} rows were drawn`);
      await page.getByText(/4,900 more\. Type part of the name to find one\./).waitFor();
      await page.keyboard.type("Trader 4999");
      await page.getByRole("option", { name: /Trader 4999/ }).waitFor();
    },
  },
];
