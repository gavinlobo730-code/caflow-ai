/**
 * THE AGEING OF A COMPANY ON IND AS (POST-B-185): the note has six rows of receivables, the doubtful money nobody has placed is said beside it, and naming its kind
 * on the invoice is one request that carries the kind and nothing else.
 */
import assert from "node:assert/strict";
import { CLIENT_ID } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "credit-risk";

const BUCKETS = [{ key: "not_due", label: "Not due", prescribed: false }, { key: "lt_6m", label: "Less than 6 months", prescribed: true }];
const row = (key, label, paise) => ({ key, label, amounts: { not_due: 0, lt_6m: paise }, total_paise: paise });
const table = (title, rows, more) => ({ title, buckets: BUCKETS, rows, column_totals: { not_due: 0, lt_6m: 11100 }, total_paise: 11100, unbilled_dues_paise: 0, unbilled_accounts: [], ...more });
const NOTE = {
  as_of: "2026-10-08", division: "II", statute: "Schedule III to the Companies Act 2013, Division II (for a company that follows Ind AS)", ageing_from: "due date of payment",
  unbilled_reviewed_on: "2026-10-01", credit_risks: [{ key: "increased", label: "Significant increase in credit risk" }, { key: "impaired", label: "Credit impaired" }],
  receivables: table("Trade Receivables ageing schedule", [row("undisputed_good", "(i) Undisputed Trade Receivables – considered good", 11100),
    row("undisputed_impaired", "(iii) Undisputed Trade Receivables – credit impaired", 0)], { unsaid_paise: 700 }),
  payables: table("Trade Payables ageing schedule", [row("msme", "(i) MSME", 11100)], { unclassified_paise: 0, unclassified_vendors: [] }),
  gaps: [{ code: "credit_risk_not_said", message: "Nobody has said which kind." }],
};

export const scenarios = [
  {
    id: "a-doubtful-invoice-is-given-its-kind",
    title: "Reports > Ageing, a company on Ind AS: the unplaced doubtful money is said, and its invoice is given its kind",
    async run(env) {
      const { page, stub } = env;
      const CLASSIFY = /schedule-iii\/ageing\/classify$/;
      stub.route({ method: "GET", re: /accounting\/schedule-iii\/ageing\?/, reply: () => ok(NOTE) });
      stub.route({ method: "GET", re: /customers\/ar-aging/, reply: () => ok({ as_of: "2026-10-08", invoices: [{ invoice_id: "i-1", invoice_no: "S/1", invoice_date: "2026-06-01",
        customer_id: "c-1", customer_name: "Asha Traders", outstanding_paise: 700, days_overdue: 40, aging_bucket: "31-60", is_disputed: false, considered_doubtful: true, credit_risk: null }],
      total_outstanding_paise: 700, advances: [], total_advances_paise: 0, net_paise: 700 }) });
      stub.route({ method: "POST", re: CLASSIFY, reply: () => ok({}) });
      await page.goto(env.at("/reports/ageing/"), { waitUntil: "networkidle" });
      await page.getByText("of doubtful receivables is in none of these rows", { exact: false }).waitFor();
      await page.getByRole("button", { name: "Say it on the invoices" }).click();
      const pick = page.getByLabel("Credit risk of invoice S/1");
      await pick.waitFor();
      assert.equal(await pick.inputValue(), "unsaid");
      await pick.selectOption({ label: "Credit impaired" });
      const sent = () => stub.writesTo(CLASSIFY).map((w) => (typeof w.body === "string" ? JSON.parse(w.body) : w.body));
      await until(async () => sent().length === 1, "the mark");
      assert.deepEqual(sent()[0], { client_id: CLIENT_ID, target: "invoice", target_id: "i-1", credit_risk: "impaired" });
    },
  },
];
