/**
 * A PURCHASE THAT BEARS NO GST SAYS WHY, SO GSTR-3B TABLE 5 CAN DECLARE IT (POST-A-059), and the State turnover that limits the annual
 * return's late fee has a box (POST-A-061):
 *
 *   1. a draft bill asks the reason only of its 0% line, and sends it with that line;
 *   2. a RECEIVED bill takes the reason too, sending only the line that changed and none of its locked fields;
 *   3. a standing bill's 0% line asks it, and a taxed one does not;
 *   4. the reconciliation statement's Table 17 takes the State turnover, reads it back and sends an emptied box as null.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { VENDOR, billRow } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { RECURRING_BILL, openEditRecurringBill } from "./dates.mjs";

export const group = "untaxed-purchases";

const REASON = (n) => `Why line ${n} bears no GST`;

async function openBill(env, status) {
  const { page, stub } = env;
  const row = billRow(status, "b9");
  const rice = { ...row.lines[0], id: "bl2", description: "Rice, unbranded", hsn_sac: "1006", gst_rate_bps: 0, cgst_paise: 0, sgst_paise: 0,
    line_total_paise: 1000000, untaxed_kind: null };
  const bill = { ...row, lines: [row.lines[0], rice] };
  const sent = [];
  stub.setTable("vendors", [VENDOR]);
  stub.route({ method: "GET", re: /purchase-bills\/b9$/, reply: () => ok(bill) });
  stub.route({ method: "PATCH", re: /purchase-bills\/b9$/, reply: (_req, raw) => { sent.push(JSON.parse(raw)); return ok({ id: "b9" }); } });
  await page.goto(env.at("/purchases/bills/b9/edit/"), { waitUntil: "networkidle" });
  await page.getByLabel(REASON(2), { exact: true }).waitFor({ timeout: 10000 });
  assert.equal(await page.getByLabel(REASON(1), { exact: true }).count(), 0, "a line charged at 18% was asked why it bears no GST");
  return sent;
}

export const scenarios = [
  {
    id: "a-draft-bill-sends-the-reason-with-its-line",
    title: "a draft bill asks why its 0% line bears no GST and sends the answer with that line",
    async run(env) {
      const sent = await openBill(env, "draft");
      await env.page.getByLabel(REASON(2), { exact: true }).selectOption({ label: "Exempt" });
      await env.page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await until(async () => sent.length === 1, "the save");
      assert.deepEqual(sent[0].lines.map((l) => l.untaxed_kind), [undefined, "exempt"]);
    },
  },
  {
    id: "a-received-bill-takes-the-reason-and-sends-nothing-locked",
    title: "a received bill takes the reason, sending the changed line alone and no locked field",
    async run(env) {
      const sent = await openBill(env, "received");
      await env.page.getByLabel(REASON(2), { exact: true }).selectOption("composition");
      await env.page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await until(async () => sent.length === 1, "the save");
      assert.deepEqual(sent[0].line_untaxed_kinds, { bl2: "composition" });
      for (const locked of ["lines", "bill_no", "bill_date"]) assert.ok(!(locked in sent[0]), `${locked} was sent on a received bill`);
    },
  },
  {
    id: "a-standing-bill-asks-a-0-per-cent-line-and-not-a-taxed-one",
    title: "a standing bill's line asks the reason at 0% and sends it",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      await openEditRecurringBill(env);
      stub.route({ method: "PUT", re: /api\/recurring-purchase-bills\/rb-1$/, reply: (_req, raw) => { sent.push(JSON.parse(raw)); return ok(RECURRING_BILL); } });
      assert.equal(await page.getByLabel(REASON(1), { exact: true }).count(), 0, "a taxed line was asked");
      await page.getByLabel("GST %", { exact: true }).fill("0");
      await page.getByLabel(REASON(1), { exact: true }).selectOption({ label: "Outside GST" });
      await page.getByRole("button", { name: /^(Save|Update)/ }).last().click();
      await until(async () => sent.length === 1, "the save");
      assert.equal(sent[0].lines[0].untaxed_kind, "non_gst");
    },
  },
  {
    id: "the-state-turnover-that-limits-the-annual-fee-has-a-box",
    title: "GSTR-9C Table 17 takes the turnover in the State, reads it back, and sends an emptied box as null",
    async run(env) {
      const { page, stub } = env;
      const saves = [];
      const row = { current: { id: "r1", turnover_in_state_paise: 1250000000 } };
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "compute", "approve", "write"], client: ["read"] } }) });
      stub.route({ method: "GET", re: /gst-workspace\/gstr9\?/, reply: () => ok(null) });
      stub.route({ method: "GET", re: /gstr9c\/reconciliation\?/, reply: () => ok(row.current) });
      stub.route({ method: "GET", re: /gstr9c\/(rate-wise-lines|expense-lines|.*lines)/, reply: () => ok([]) });
      stub.route({ method: "PUT", re: /gstr9c\/reconciliation$/, reply: (_req, raw) => { saves.push(JSON.parse(raw)); return ok({ id: "r1" }); } });
      stub.route({ method: "POST", re: /gstr9c\/reconciliation$/, reply: (_req, raw) => { saves.push(JSON.parse(raw)); return ok({ id: "r1" }); } });
      await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "GSTR-9", exact: true }).first().click();
      await page.getByRole("button", { name: /^Table 17 — Late fee payable and paid/ }).click();
      const box = page.getByLabel(/Turnover in this State for the year/);
      await box.waitFor({ timeout: 10000 });
      await until(async () => (await box.inputValue()) === "12500000", "the stored turnover");
      await box.fill("1,00,00,000");
      const save = page.getByRole("button", { name: "Save reconciliation", exact: true });
      await save.click();
      await until(async () => saves.length === 1, "the first save");
      assert.equal(saves[0].turnover_in_state_paise, 1000000000);
      await box.fill("");
      await save.click();
      await until(async () => saves.length === 2, "the second save");
      assert.equal(saves[1].turnover_in_state_paise, null);
    },
  },
];
