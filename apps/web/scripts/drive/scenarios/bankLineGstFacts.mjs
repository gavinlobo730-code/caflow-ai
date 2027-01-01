/**
 * Group: the bank entry dialog asks the two GST facts a rate alone does not say (POST-A-615), driven in a browser.
 *
 *   1. a payment with a GST rate is offered "Credit blocked under section 17(5)" with each clause in the Act's words (served by the
 *      server); choosing one says what it does, and Pass sends the clause with the rate;
 *   2. an inter-State receipt with a rate is offered the place of supply and whom it was made to, and Pass sends both; an intra-State
 *      receipt is offered neither;
 *   3. with no rate chosen nothing is offered, and Pass sends no fact.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { until } from "../kit.mjs";

export const group = "bank-line-gst-facts";

const BASE = {
  id: "e-1", transaction_date: "2026-05-04", description: "LINE", reference_no: null, match_status: "matched", category: "Expense",
  account_id: "acc-1", matched_entity_type: null, matched_entity_id: null, matched_document_no: null, posted_journal_id: null,
  transfer_pair_id: null, transfer_is_primary: null, payee_name: null, payee_type: null, payee_id: null, has_splits: false,
  entry_state: "needs_you", draft_source: null, draft_grade: null, draft_label: null, draft_reason: null, draft_account_id: null,
  draft_category: null, draft_entity_type: null, draft_entity_id: null, draft_rule_id: null, draft_gst_rate_bps: null,
  draft_is_interstate: false, draft_error: null, drafted_at: null, posted_by_rule_id: null, gst_allowed: true, attachments: [],
  splits: [], parsed: null,
};
const FACTS = {
  blocked_clauses: [
    { key: "b_i", label: "s.17(5)(b)(i): food and beverages, outdoor catering, beauty treatment, health services" },
    { key: "b_ii", label: "s.17(5)(b)(ii): membership of a club, health and fitness centre" },
  ],
  recipient_classes: [{ key: "unregistered", label: "Unregistered person" }, { key: "composition", label: "Composition taxable person" },
                      { key: "uin", label: "UIN holder" }],
};
const COUNTS = { needs_you: 1, proposed: 0, ready: 0, covered: 0, passed: 0, set_aside: 0, to_do: 1, undrafted: 0, trusted_pending: 0, tds_decision_pending: 0 };
const PASS = /api\/banking\/transactions\/e-1\/pass$/;

async function atTheEntry(env, entry) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/banking\/entries\/counts/, reply: () => ok(COUNTS) });
  stub.route({ method: "GET", re: /api\/banking\/entries\/e-1/, reply: () => ok({ ...entry, suggestions: [], history: null, suggested_payee: null, transfer_candidate: null }) });
  stub.route({ method: "GET", re: /api\/banking\/entries\?/, reply: () => ok({ rows: [entry], total: 1, ledger_order: [] }) });
  stub.route({ method: "GET", re: /api\/banking\/transactions\/e-1\/splits/, reply: () => ok([]) });
  stub.route({ method: "GET", re: /api\/banking\/gst-facts$/, reply: () => ok(FACTS) });
  stub.route({ method: "POST", re: PASS, reply: () => ok({ transaction_id: "e-1", status: "passed" }) });
  await page.goto(env.at("/bank/"), { waitUntil: "networkidle" });
  const row = page.locator("tr[data-row-clickable]").first();
  await row.waitFor();
  await row.click();
  const dialog = page.getByRole("dialog").first();
  await dialog.waitFor();
  return dialog;
}

async function passed(env, dialog) {
  await dialog.getByRole("button", { name: "Pass", exact: true }).click();
  await until(async () => env.stub.writesTo(PASS, "POST").length === 1, "the pass");
  return JSON.parse(env.stub.writesTo(PASS, "POST")[0].body || "{}");
}

export const scenarios = [
  {
    id: "a-payment-with-a-rate-is-offered-the-17-5-clauses-and-passes-the-one-chosen",
    title: "a payment with a rate is offered section 17(5) in the Act's words; choosing a clause says what it does and Pass sends it",
    async run(env) {
      const dialog = await atTheEntry(env, { ...BASE, debit_paise: 118000, credit_paise: 0, kind: "payment" });
      await dialog.getByLabel("Input GST on this payment").selectOption("1800");
      const blocked = dialog.getByLabel("Credit blocked under section 17(5)");
      await blocked.waitFor();
      const options = (await blocked.locator("option").allInnerTexts()).map((t) => t.trim());
      assert.equal(options[0], "Not blocked: the credit is claimed");
      assert.ok(options.some((t) => t.startsWith("s.17(5)(b)(i): food and beverages")), options.join(" | "));
      await blocked.selectOption("b_i");
      await dialog.getByText(/takes it out in 4\(B\)\(1\)/).waitFor();
      // Which GST it is starts on no answer: who the money went to is on no record (POST-A-998).
      assert.equal(await dialog.getByLabel("Which GST").inputValue(), "", "which GST it is was picked for the person");
      await dialog.getByLabel("Which GST").selectOption("no");
      const body = await passed(env, dialog);
      assert.deepEqual(body, { gst_rate_bps: 1800, is_interstate: false, gst_credit_blocked_clause: "b_i" });
    },
  },
  {
    id: "an-interstate-receipt-is-offered-the-place-and-the-recipient-and-passes-both",
    title: "an inter-State receipt with a rate is offered the place of supply and whom it was made to, and Pass sends both",
    async run(env) {
      const dialog = await atTheEntry(env, { ...BASE, debit_paise: 0, credit_paise: 11800000, kind: "receipt", category: "Other" });
      await dialog.getByLabel("Output GST on this receipt").selectOption("1800");
      assert.equal(await dialog.getByLabel("Place of supply (for Table 3.2)").count(), 0, "an intra-State receipt was offered Table 3.2");
      await dialog.getByLabel("Which GST").selectOption("yes");
      await dialog.getByLabel("Place of supply (for Table 3.2)").selectOption("29");
      await dialog.getByLabel("Supplied to (for Table 3.2)").selectOption("unregistered");
      assert.equal(await dialog.getByLabel("Credit blocked under section 17(5)").count(), 0, "a receipt was offered blocked credit");
      const body = await passed(env, dialog);
      assert.deepEqual(body, { gst_rate_bps: 1800, is_interstate: true, gst_place_of_supply: "29", gst_recipient_class: "unregistered" });
    },
  },
  {
    id: "with-no-rate-nothing-is-offered-and-no-fact-is-sent",
    title: "with no rate chosen neither fact is offered and Pass sends none",
    async run(env) {
      const dialog = await atTheEntry(env, { ...BASE, debit_paise: 118000, credit_paise: 0, kind: "payment" });
      assert.equal(await dialog.getByLabel("Credit blocked under section 17(5)").count(), 0);
      const body = await passed(env, dialog);
      assert.equal(body.gst_credit_blocked_clause, undefined);
    },
  },
];
