/**
 * Group: what the Tax Filing screen says when an UPDATED return is recorded as filed for the year a loss on record arose in (POST-A-366),
 * driven in a browser.
 *
 * The server writes an updated return's use of a brought-forward loss back like a revised return's (s.139(8A) with s.140B(2); s.263(6) of
 * the 2025 Act), and for the year a loss arose in it adds that an updated return may be due for each later year (the seventh proviso),
 * marking the answer `attention` because no record may have changed. The screen shows a note for a written or refused write and is silent
 * otherwise, so this proves the marked answer is shown even when its state is a quiet one, and an unmarked quiet answer still is not.
 *
 * No scenario has a date of its own beyond the filing date it types, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { until } from "../kit.mjs";
import { typeAndLeave } from "./dates.mjs";
import { CLIENT_ROW } from "../fixtures.mjs";

export const group = "updated-return-loss-note";

const NOTE = "This updated return is for the year 1 loss record(s) on file arose in (assessment year 2026-27). If it reduces the loss, correct "
  + "the loss record on the Tax Computation screen, and an updated return is due for each later year whose return set off the part that goes "
  + "(the seventh proviso to section 139(8A); section 263(6)(e) of the Income-tax Act 2025).";

async function recordAs(env, answer) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute", "approve"] } }) });
  stub.route({ method: "POST", re: /api\/itr\/filings\/itr-u1\/acknowledge$/, reply: () => ok({ id: "itr-u1", client_id: CLIENT_ROW.id, status: "filed", brought_forward_losses: answer }) });
  stub.setTable("itr_filings", [{
    id: "itr-u1", client_id: CLIENT_ROW.id, itr_form: "ITR-3", financial_year: "2025-26", assessment_year: "2026-27", status: "ready_for_filing",
    acknowledgement_number: null, filing_date: null, created_at: "2026-10-01T00:00:00Z", return_type: "updated",
    original_acknowledgement_number: null, original_filing_date: null, computation_snapshot_id: "s-1" }]);
  await page.goto(env.at("/tax/filing/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /ITR-3/ }).first().click();
  await page.getByRole("button", { name: "Record Acknowledgement", exact: true }).click();
  await page.getByLabel("Acknowledgement Number", { exact: true }).fill("123456789012345");
  await typeAndLeave(page.locator("#itr-ack-filing-date"), "05/10/2026");
  await page.getByRole("button", { name: "Record as Filed", exact: true }).click();
  await until(async () => env.stub.writesTo(/api\/itr\/filings\/itr-u1\/acknowledge$/, "POST").length === 1, "the acknowledgement to be sent");
}

export const scenarios = [
  {
    id: "an-updated-return-for-the-loss-year-is-told-later-returns-may-be-due",
    title: "an updated return for the year a loss arose in: the screen shows the server's note though no record changed",
    async run(env) {
      await recordAs(env, { state: "no_losses", message: `The saved computation set off no brought-forward loss, so no loss record was changed. ${NOTE}`, losses: [], attention: true });
      const callout = env.page.getByText("Recorded as filed. The brought-forward loss records:");
      await callout.waitFor();
      await env.page.getByText(/seventh proviso to section 139\(8A\)/).waitFor();
    },
  },
  {
    id: "a-quiet-answer-without-attention-shows-no-note",
    title: "the same quiet answer without the mark shows no note, as before",
    async run(env) {
      await recordAs(env, { state: "no_losses", message: "The saved computation set off no brought-forward loss, so no loss record was changed.", losses: [] });
      await env.page.waitForTimeout(500);
      assert.equal(await env.page.getByText("Recorded as filed. The brought-forward loss records:").count(), 0, "a quiet answer drew a note");
    },
  },
];
