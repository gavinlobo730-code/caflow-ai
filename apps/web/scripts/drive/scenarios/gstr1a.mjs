/**
 * GST > AMENDMENTS: A GSTR-1A IS PREPARED FROM WHAT THE FILED GSTR-1 LEFT OUT, AND RECORDED ONCE FILED (POST-B-097).
 *
 *   1. the list names each entry's table, what to do and the figures, a difference with its minus sign, and an entry the form does not take has no box to tick;
 *   2. opening the month and recording the GSTR-1A are each sent once, and what is recorded is exactly what was ticked;
 *   3. somebody who may not approve GST returns sees the list and neither button; the Reports page offers none to anybody;
 *   4. a refusal is said in the server's words and keeps what was ticked and typed.
 */
import assert from "node:assert/strict";
import { sameTickDouble } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "gstr-one-a";

const heads = (taxable, tax) => ({ taxable_paise: taxable, igst_paise: 0, cgst_paise: tax, sgst_paise: tax, cess_paise: 0 });
const ENTRIES = [
  { key: "invoice:INV-9", table: "4A", action: "add", why: "Not in the filed GSTR-1.", kind: "invoice", doc_no: "INV-9", doc_date: "10-08-2026", party: "27AAACB1234B1ZM", can_be_entered: true,
    ...heads(10000000, 900000), rows: [{ rate: 18, ...heads(10000000, 900000) }] },
  { key: "invoice:INV-4", table: "9A", action: "ask", why: "GSTR-1A does not take a change of the recipient's GSTIN.", kind: "invoice", doc_no: "INV-4", doc_date: "02-08-2026",
    party: "27AAACB1234B1ZM", can_be_entered: false, ...heads(5000000, 450000), rows: [{ rate: 18, ...heads(5000000, 450000) }] },
  { key: "invoice:INV-2", table: "9A", action: "ask", why: "This is no longer in the books.", kind: "invoice", doc_no: "INV-2", doc_date: "01-08-2026", party: "27AAACB1234B1ZM", can_be_entered: true,
    ...heads(2000000, 180000), rows: [{ rate: 18, ...heads(2000000, 180000) }] },
  { key: "hsn", table: "12", action: "amend", why: "Only the difference.", kind: "total", about: "Summary by HSN or SAC code", can_be_entered: true, ...heads(-300000, -27000),
    rows: [{ tab: "B2B", code: "7308", uqc: "NOS", quantity: -3, rate: 18, ...heads(-300000, -27000) }] },
];
const sheet = (over = {}) => ({ period: "082026", gstin: "27AAACA1234A1ZK", status: "available", message: null, gstr1_filed_on: "2026-09-11", gstr1_arn: "AA1", portal_opens_on: "2026-09-11",
  gstr3b_filed_on: null, statement: null, left_over: 0, notes: ["GSTR-1A is entered on the portal by hand from this list."], registration_caveat: null, entries: ENTRIES, ...over });

async function open(env, permissions, { path = "/compliance/gst/?tab=amendments", reply } = {}) {
  const { page, stub } = env;
  const sent = [];
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Manager", permissions: { client: ["read"], ...permissions } }) });
  stub.route({ method: "GET", re: /gst-workspace\/gstr1a\?/, reply: () => ok(sheet()) });
  stub.route({ method: "POST", re: /gst-workspace\/gstr1a\/open$/, reply: (_req, raw) => { sent.push(["open", JSON.parse(raw)]); return ok(sheet({ status: "open" })); } });
  stub.route({ method: "POST", re: /gst-workspace\/gstr1a\/filed$/, ...(reply ?? { reply: (_req, raw) => {
    const body = JSON.parse(raw); sent.push(["filed", body]);
    return ok(sheet({ status: "filed", entries: ENTRIES.filter((e) => body.entered.includes(e.key)), left_over: 1, statement: { arn: body.arn, filed_on: body.filed_on } }));
  } }) });
  await page.goto(env.at(path), { waitUntil: "networkidle" });
  await page.getByLabel("Filed period to check").fill("082026");
  await page.getByRole("button", { name: "Prepare a GSTR-1A" }).click();
  const panel = page.getByRole("region", { name: "GSTR-1A for August 2026" });
  await panel.getByRole("table").waitFor();
  return { page, panel, sent };
}

export const scenarios = [
  {
    id: "a-gstr1a-is-opened-listed-and-recorded-once",
    title: "GSTR-1A: the entries by table, the month opened once, and what is recorded is what was ticked",
    async run(env) {
      const { panel, sent } = await open(env, { gst: ["read", "compute", "approve"] });
      const text = (await panel.innerText()).replace(/\s+/g, " ");
      assert.match(text, /The portal takes a GSTR-1A from 11 Sep 2026 until this period.s GSTR-3B is filed/);
      assert.match(text, /4A Add INV-9/);
      assert.match(text, /B2B 7308, -3 NOS, 18%: −₹3,000\.00 · C −₹270\.00 · S −₹270\.00/);
      assert.equal(await panel.getByLabel("Entered: Table 9A, INV-4").count(), 0, "a change of recipient is not an entry of this form");
      await sameTickDouble(panel.getByRole("button", { name: "Open the month" }));
      await panel.getByText("The month is open: its sales invoices and notes can be entered and corrected.").waitFor();
      await panel.getByLabel("Every entry drafted").check();
      assert.equal(await panel.getByLabel("Entered: Table 9A, INV-2").isChecked(), false, "one amended to nil is ticked by whoever did it");
      await panel.getByLabel("ARN of the GSTR-1A").fill("AC270826000001Z");
      await panel.getByLabel("Filed on", { exact: true }).fill("15/09/2026");
      await panel.getByLabel("Filed on", { exact: true }).blur();
      await sameTickDouble(panel.getByRole("button", { name: "Record the GSTR-1A as filed" }));
      await panel.getByText(/Filed on 15 Sep 2026, ARN AC270826000001Z/).waitFor();
      await panel.getByText(/1 more difference since: a later month.s GSTR-1 carries it/).waitFor();
      assert.deepEqual(sent.map(([what]) => what), ["open", "filed"]);
      assert.deepEqual([...sent[1][1].entered].sort(), ["hsn", "invoice:INV-9"]);
      assert.deepEqual([sent[1][1].arn, sent[1][1].filed_on, sent[1][1].period], ["AC270826000001Z", "2026-09-15", "082026"]);
      assert.equal(await panel.getByRole("group", { name: "Record the GSTR-1A" }).count(), 0);
    },
  },
  {
    id: "a-gstr1a-is-opened-and-recorded-only-by-somebody-who-may-approve",
    title: "GSTR-1A: without gst.approve, and on the Reports page, the list is there and no button writes",
    async run(env) {
      const { panel } = await open(env, { gst: ["read", "compute"] });
      await panel.getByText("Opening it needs permission to approve GST returns.").waitFor();
      for (const name of ["Open the month", "Record the GSTR-1A as filed"]) assert.equal(await panel.getByRole("button", { name }).count(), 0, name);
      const { panel: there } = await open(env, { gst: ["read", "compute", "approve"], accounting: ["read"] }, { path: "/reports/?report=gst-amendments" });
      assert.equal(await there.getByRole("button", { name: "Open the month" }).count(), 0, "the Reports page writes nothing");
      assert.equal(await there.getByRole("checkbox").count(), 0);
    },
  },
  {
    id: "a-refused-gstr1a-is-said-and-keeps-what-was-ticked",
    title: "GSTR-1A: the server's refusal is shown in its words and the ticks and the number stay",
    async run(env) {
      const words = "The books have changed since this list was read. Nothing was recorded. Read it again and check what you entered on the portal.";
      const { panel } = await open(env, { gst: ["read", "compute", "approve"] }, { reply: refuse(words, 409) });
      const save = panel.getByRole("button", { name: "Record the GSTR-1A as filed" });
      await save.click();
      await panel.getByText("Tick what you entered on the portal.", { exact: true }).waitFor();
      await panel.getByLabel("Entered: Table 4A, INV-9").check();
      await panel.getByLabel("ARN of the GSTR-1A").fill("AC1");
      await panel.getByLabel("Filed on", { exact: true }).fill("15/09/2026");
      await panel.getByLabel("Filed on", { exact: true }).blur();
      await save.click();
      await panel.getByRole("alert").filter({ hasText: words }).waitFor();
      assert.ok(await panel.getByLabel("Entered: Table 4A, INV-9").isChecked());
      assert.equal(await panel.getByLabel("ARN of the GSTR-1A").inputValue(), "AC1");
    },
  },
];
