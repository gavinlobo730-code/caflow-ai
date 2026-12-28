/**
 * GST > GSTR-2B: THE DIFFERENCES OF A MONTH ALREADY RECONCILED, AND WHAT WAS DECIDED ABOUT EACH (POST-B-096).
 *
 *   1. the list opens on the latest month with no file chosen, says what the server says a decision is, and shows an earlier decision whose figures have moved as such;
 *   2. a decision needs its rows, its kind and (where the server asks) its reason; two clicks in one tick send it once, with the server's own addresses and no figure;
 *   3. somebody who may not approve GST returns is not offered the sign-off and is told why; somebody who may only read is offered no form at all;
 *   4. a refusal is said in the server's words and keeps what was typed.
 */
import assert from "node:assert/strict";
import { sameTickDouble, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "gst-differences";

const GSTIN = "27AAACA1234A1ZK";
const SUPPLIER = "27AAACB1234B1ZM";
const WHAT = "A decision is a record of what was looked at, by whom and why. It does not change the credit held back or claimed, the bills or any return.";
const DECISIONS = [
  { key: "accepted", label: "Accepted as it stands", needs_note: true, signs_off: true },
  { key: "with_supplier", label: "With the supplier, to file or amend", needs_note: false, signs_off: false },
  { key: "note", label: "Note only", needs_note: true, signs_off: false },
];
const OLD = { id: "r1", decision: "accepted", label: "Accepted as it stands", note: "Rounding", decided_at: "2026-09-01T05:00:00+00:00", decided_by_name: "Meera Rao", match_status: "amount_mismatch",
  supplier_gstin: SUPPLIER, supplier_name: "Beta Traders", document_number: "B-7", book_tax_paise: 1800000, portal_tax_paise: 1600000, figures_unchanged: false };

const row = (key, number, over = {}) => ({ key, status: "missing_in_2b", reason: "The supplier has not filed this invoice.", difference_paise: 1800000, supplier_gstin: SUPPLIER,
  supplier_name: "Beta Traders", document_number: number, document_date: "2026-08-10", book_taxable_paise: 10000000, book_tax_paise: 1800000, portal_taxable_paise: null, portal_tax_paise: null,
  decision: null, decision_label: null, signed_off: false, history: [], ...over });

const answer = (rows, over = {}) => ({ period: "082026", gstin: GSTIN, reconciled: true, reconciled_at: "2026-09-15T05:00:00+00:00", what_this_is: WHAT, books_moved_note: null, decisions: DECISIONS, rows,
  settled: [], counts: { differences: rows.length, signed_off: rows.filter((r) => r.signed_off).length, decided: rows.filter((r) => r.decision).length, open: rows.filter((r) => !r.decision).length }, ...over });

const FIRST = [row("bill|b1", "B-1"), row(`document|b2b|invoice|${SUPPLIER}|B-7`, "B-7", { status: "amount_mismatch", difference_paise: 150000, portal_tax_paise: 1600000, book_tax_paise: 1750000, history: [OLD] })];

async function open(env, permissions, { rows = FIRST, reply } = {}) {
  const { page, stub } = env;
  const sent = [];
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Executive", permissions: { client: ["read"], ...permissions } }) });
  stub.route({ method: "GET", re: /gstr2b\/reconciled-months\?/, reply: () => ok({ months: [
    { period: "082026", gstin: GSTIN, reconciled_at: "2026-09-15T05:00:00+00:00" }, { period: "072026", gstin: GSTIN, reconciled_at: "2026-08-15T05:00:00+00:00" }] }) });
  stub.route({ method: "GET", re: /gstr2b\/differences\?/, reply: () => ok(answer(rows)) });
  stub.route({ method: "POST", re: /gstr2b\/differences\/decisions$/, ...(reply ?? { reply: (_req, raw) => {
    const body = JSON.parse(raw); sent.push(body);
    return ok(answer(rows.map((r) => (body.keys.includes(r.key) ? { ...r, decision: body.decision, decision_label: DECISIONS.find((d) => d.key === body.decision).label, signed_off: body.decision === "accepted" } : r))));
  } }) });
  await page.goto(env.at("/compliance/gst/?tab=gstr2b"), { waitUntil: "networkidle" });
  const panel = page.getByRole("region", { name: "Differences and what was decided" });
  await panel.getByRole("table").waitFor();
  return { page, panel, sent };
}

export const scenarios = [
  {
    id: "a-reconciled-month-opens-with-no-file-and-an-old-decision-says-its-figures-moved",
    title: "GSTR-2B: the latest month's differences are listed with no file chosen, and a decision made on other figures no longer answers its row",
    async run(env) {
      const { panel } = await open(env, { gst: ["read", "compute", "approve"] });
      const text = (await panel.innerText()).replace(/\s+/g, " ");
      assert.ok(text.includes(WHAT), text);
      assert.match(text, /2 differences: 0 accepted, 0 waiting on somebody, 2 not decided/);
      assert.match(text, /Supplier has not filed ₹18,000\.00 — ₹18,000\.00 Not decided/);
      assert.match(text, /Decided when the books said ₹18,000\.00 and GSTR-2B ₹16,000\.00\. The row reads differently now\./);
      assert.match(text, /Accepted as it stands, Meera Rao/);
    },
  },
  {
    id: "a-decision-is-sent-once-for-the-rows-chosen-and-carries-no-figure",
    title: "GSTR-2B: accepting asks for the reason, sends the server's own addresses once, and the counts follow the answer",
    async run(env) {
      const { page, panel, sent } = await open(env, { gst: ["read", "compute", "approve"] });
      assert.ok(await panel.getByRole("button", { name: "Choose the rows first" }).isDisabled());
      await panel.getByLabel("Choose every row shown").check();
      await panel.getByLabel("What was decided").selectOption({ label: "Accepted as it stands" });
      const save = panel.getByRole("button", { name: "Record for 2 rows" });
      await save.click();
      await panel.getByText("Write the reason. A later reader has only this note to go by.").waitFor();
      assert.equal(sent.length, 0);
      await panel.getByLabel("Why", { exact: true }).fill("Agreed with the supplier by phone");
      await sameTickDouble(save);
      await panel.getByText("Recorded for 2 rows: accepted as it stands.").waitFor();
      await page.waitForLoadState("networkidle");
      assert.equal(sent.length, 1);
      assert.deepEqual(Object.keys(sent[0]).sort(), ["client_id", "decision", "gstin", "keys", "note", "period"]);
      assert.deepEqual([sent[0].decision, sent[0].note, sent[0].period, sent[0].gstin], ["accepted", "Agreed with the supplier by phone", "082026", GSTIN]);
      assert.deepEqual([...sent[0].keys].sort(), FIRST.map((r) => r.key).sort());
      assert.match((await panel.innerText()).replace(/\s+/g, " "), /2 differences: 2 accepted, 0 waiting on somebody, 0 not decided/);
      await panel.getByLabel("Only those nobody has decided on").check();
      await panel.getByText("Every difference of this month has been decided on.").waitFor();
    },
  },
  {
    id: "the-sign-off-is-offered-only-to-somebody-who-may-approve-a-gst-return",
    title: "GSTR-2B: without gst.approve the sign-off is not offered and the page says why; with gst.read alone there is no form",
    async run(env) {
      const { panel, page } = await open(env, { gst: ["read", "compute"] });
      const offered = await panel.getByLabel("What was decided").locator("option").allInnerTexts();
      assert.deepEqual(offered, ["Choose", "With the supplier, to file or amend", "Note only"]);
      await panel.getByText("Accepting a difference is a sign-off and needs permission to approve GST returns, so it is not offered to you.").waitFor();
      env.stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Reviewer", permissions: { client: ["read"], gst: ["read"] } }) });
      await page.reload({ waitUntil: "networkidle" });
      await panel.getByRole("table").waitFor();
      await until(async () => (await panel.getByRole("checkbox").count()) === 1, "only the filter's own box");
      assert.equal(await panel.getByRole("group", { name: "Record a decision" }).count(), 0);
    },
  },
  {
    id: "a-refused-decision-is-said-and-keeps-what-was-typed",
    title: "GSTR-2B: the server's refusal of a decision is shown in its words, with the rows and the reason still there",
    async run(env) {
      const words = "One of the differences chosen is not on the list any more: the books or the reconciliation have changed. Nothing was recorded. Read the list again.";
      const { panel } = await open(env, { gst: ["read", "compute", "approve"] }, { reply: refuse(words, 409) });
      await panel.getByLabel("Choose B-1 of Beta Traders").check();
      await panel.getByLabel("What was decided").selectOption({ label: "Note only" });
      await panel.getByLabel("Why", { exact: true }).fill("Asked for the invoice");
      await panel.getByRole("button", { name: "Record for 1 row" }).click();
      await panel.getByRole("alert").filter({ hasText: words }).waitFor();
      assert.equal(await panel.getByLabel("Why", { exact: true }).inputValue(), "Asked for the invoice");
      assert.ok(await panel.getByLabel("Choose B-1 of Beta Traders").isChecked());
    },
  },
];
