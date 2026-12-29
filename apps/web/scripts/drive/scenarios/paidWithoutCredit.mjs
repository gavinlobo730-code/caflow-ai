/**
 * SUPPLIERS PAID WHOSE GST HAS NOT COME BACK AS CREDIT (POST-B-231), driven against a stand-in server: the list, the months nobody compared, and a list that could not be read.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";

export const group = "paid-without-credit";

const AT = /api\/gst-workspace\/itc\/paid-without-credit\?client_id=/;
const LIST = {
  financial_year: "2026-27", rule: "CGST Act section 16(2)(aa).", notes: ["2 more bills have no credit yet."], not_compared: ["June 2026"],
  suppliers: [{ supplier: "Acme Supplies", gstin: null, credit_missing_paise: 1800000, paid_paise: 11800000, last_paid_on: "2026-08-02",
    bills: [{ bill_id: "b1", bill_no: "A-17", bill_date: "2026-05-05", why: "Not in GSTR-2B. The supplier has not reported this bill.", detail: "", credit_missing_paise: 1800000, paid_paise: 11800000, last_paid_on: "2026-08-02" }] }],
  totals: { suppliers: 1, bills: 1, credit_missing_paise: 1800000, paid_paise: 11800000, unpaid_credit_paise: 0 },
};

export const scenarios = [
  {
    id: "the-list-names-the-supplier-the-bill-and-what-was-not-compared",
    title: "Each supplier with its bills, the credit missing, and the months nobody compared",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: AT, reply: () => ok(LIST) });
      await page.goto(env.at("/reports/?report=paid-without-credit"), { waitUntil: "networkidle" });
      await page.getByText("of credit is missing on 1 paid bill of 1 supplier.").waitFor();
      await page.getByRole("cell", { name: /A-17/ }).waitFor();
      await page.getByText("No GSTIN recorded").waitFor();
      await page.getByText("Not compared with GSTR-2B").waitFor();
      assert.ok((await page.getByText("₹18,000.00").count()) >= 2);
    },
  },
  {
    id: "a-list-that-could-not-be-read-is-not-an-empty-one",
    title: "A refusal is shown in its own words and never as a list with nobody on it",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: AT, ...refuse("Your access to the books (Accounting) is switched off.", 403) });
      await page.goto(env.at("/reports/?report=paid-without-credit"), { waitUntil: "networkidle" });
      await page.getByText("is switched off").waitFor();
      assert.equal(await page.getByText("is without its credit").count(), 0);
    },
  },
];
