/**
 * AN ADVANCE CARRIES A RECEIPT VOUCHER AND, WHERE NO SUPPLY IS MADE, A REFUND VOUCHER (POST-A-770, migration 872). Sales > Receipts > Vouchers:
 * the voucher is worked out again when what it depends on changes, is issued once with the figures on the screen, and can then be downloaded; a
 * refund voucher follows it and an amount that cannot be read never leaves the browser; a receipt with nothing to give a voucher for says so.
 *
 * Every sentence is the server's. The dates are typed days, so it has no zone.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { sameTickDouble, until } from "../kit.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "advance-vouchers";

const RECEIPT = { id: "rcpt-1", receipt_no: "REC-0007", receipt_date: "2026-09-05", customer_id: "cust-1", amount_paise: 118_000_00, allocated_paise: 0,
  unallocated_paise: 118_000_00, payment_mode: "neft", is_reversed: false, txn_currency: "INR", tds_paise: 0, customers: { name: "Meera Textiles" } };
const party = (name, gstin) => ({ name, address: "Pune", gstin, state_code: "27" });

/** What the server says for one question, worked the way the rule works it, so the screen can be asked about each part of the answer. */
function answer(state, body) {
  const refund = body.kind === "refund_voucher";
  const first = state.issued.receipt_voucher ?? null;
  const base = { kind: body.kind, title: refund ? "Refund voucher" : "Receipt voucher", section: refund ? "CGST Act s.31(3)(e)" : "CGST Act s.31(3)(d)",
    rule: refund ? "CGST Rule 51" : "CGST Rule 50", due: true, reasons: [], gaps: [], problems: [], existing: state.issued[body.kind] ?? null, receipt_voucher: first,
    left_paise: 118_000_00, particulars: null };
  if (refund && !first) return { ...base, due: false, gaps: ["None has been issued for this receipt. Issue the receipt voucher first."] };
  const amount = body.amount_paise ?? 118_000_00;
  const taxed = !(refund ? first.particulars_json.tax_payable_on_reverse_charge : body.reverse_charge);
  const taxable = taxed ? Math.floor((amount * 10000) / 11800) : amount;
  const half = (amount - taxable) / 2;
  const description = body.description || (refund ? first.particulars_json.description : "");
  return { ...base, particulars: { kind: body.kind, title: base.title, section: base.section, rule: base.rule,
    document_no: body.document_no ?? (refund ? "RFV/2026-27/001" : "RV/2026-27/001"), document_date: body.document_date ?? (refund ? "2026-10-08" : "2026-09-05"),
    supplier: party("Acme Traders", "27AAACA1234A1ZK"), recipient: party("Meera Textiles", null), description, amount_paise: amount, taxable_paise: taxable,
    rate_bps: taxed ? 1800 : null, taxes: taxed ? [{ head: "CGST", amount_paise: half }, { head: "SGST", amount_paise: half }] : [], total_tax_paise: amount - taxable,
    place_of_supply: { code: "27", name: "Maharashtra" }, tax_payable_on_reverse_charge: !taxed, receipt: { no: "REC-0007", date: "2026-09-05" },
    receipt_voucher: refund ? { no: first.document_no, date: first.document_date } : null,
    gaps: description ? [] : ["CGST Rule 50(e) asks what the advance is for. State it."],
    caveats: taxed ? [] : ["Tax on this supply is payable by the recipient on reverse charge, so the voucher charges none."] } };
}

async function open(env, state) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: state.may ?? ["read", "write", "approve"] } }) });
  stub.setTable("receipts", [RECEIPT]);
  stub.route({ method: "POST", re: /api\/advance-vouchers\/preview$/, reply: (_q, raw) => {
    const body = JSON.parse(raw);
    state.asked.push(body);
    return ok(state.nothing ? { ...answer(state, body), due: false, reasons: [state.nothing] } : answer(state, body));
  } });
  stub.route({ method: "POST", re: /api\/advance-vouchers$/, reply: (_q, raw) => {
    const body = JSON.parse(raw);
    state.sent.push(body);
    const said = answer(state, body).particulars;
    state.issued[body.kind] = { id: `v-${body.kind}`, kind: body.kind, document_no: said.document_no, document_date: said.document_date, amount_paise: said.amount_paise, particulars_json: said };
    return ok(state.issued[body.kind]);
  } });
  await page.goto(env.at("/sales/?tab=receipts"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Vouchers", exact: true }).first().click();
  return page.getByRole("dialog", { name: "Vouchers for REC-0007" });
}
const fresh = (over = {}) => ({ asked: [], sent: [], issued: {}, ...over });

export const scenarios = [
  {
    id: "a-receipt-voucher-is-issued-once-then-a-refund-voucher-against-it",
    title: "an advance's receipt voucher is issued once with what was read, then a refund voucher for part of it",
    async run(env) {
      const { page } = env;
      const state = fresh();
      const panel = await open(env, state);
      const issue = panel.getByRole("button", { name: "Issue voucher" });
      await panel.getByText("CGST Rule 50(e) asks what the advance is for. State it.").waitFor();
      assert.equal(await issue.isDisabled(), true, "a voucher that does not say what it is for can be issued");
      const figures = panel.getByTestId("voucher-figures");
      await figures.getByText("₹1,00,000.00").waitFor();
      assert.equal(await figures.getByText("₹9,000.00").count(), 2, "the two halves of the tax are not both shown");

      await panel.getByLabel("What the advance is for").fill("Uniforms for March 2027");
      await until(async () => !(await issue.isDisabled()), "the voucher to be ready");
      await panel.getByRole("checkbox").check();
      await figures.getByText("None", { exact: true }).waitFor();
      await panel.getByRole("checkbox").uncheck();
      await figures.getByText("₹1,00,000.00").waitFor();
      await typeAndLeave(panel.getByLabel("Date of issue"), "06/09/2026");
      await until(async () => state.asked.at(-1).document_date === "2026-09-06", "the typed day to be asked about");
      await until(async () => !(await issue.isDisabled()), "the voucher to be ready again");
      await sameTickDouble(issue);
      await panel.getByText("Issued as", { exact: false }).waitFor();
      assert.equal(state.sent.length, 1, "two presses issued two vouchers");
      assert.deepEqual(state.sent[0], { client_id: CLIENT_ID, receipt_id: "rcpt-1", kind: "receipt_voucher", description: "Uniforms for March 2027",
        reverse_charge: false, document_no: "RV/2026-27/001", document_date: "2026-09-06" });
      assert.equal(await panel.getByRole("button", { name: "Issue voucher" }).count(), 0, "a second receipt voucher is offered");
      const [file] = await Promise.all([page.waitForEvent("download"), (async () => {
        env.stub.route({ method: "GET", re: /api\/advance-vouchers\/v-receipt_voucher\/pdf\?/, reply: () => ({ status: 200, contentType: "application/pdf", body: "%PDF-1.4" }) });
        await panel.getByRole("button", { name: "Download PDF" }).click();
      })()]);
      assert.equal(file.suggestedFilename(), "RV-2026-27-001.pdf");

      await panel.getByRole("button", { name: "Refund voucher" }).click();
      await panel.getByText("Against receipt voucher").waitFor();
      const amount = panel.getByLabel("Amount refunded (₹)");
      assert.equal(await panel.getByLabel("What the refund is for").inputValue(), "Uniforms for March 2027", "what the receipt voucher said is not repeated");
      const before = state.asked.length;
      await amount.fill("50,00");
      await panel.getByText("This is not an amount.").waitFor();
      await page.waitForTimeout(500);
      assert.equal(state.asked.length, before, "an amount that cannot be read was asked about");
      assert.equal(await panel.getByRole("button", { name: "Issue voucher" }).isDisabled(), true, "it can be issued over an amount that cannot be read");
      await amount.fill("59,000");
      await figures.getByText("₹50,000.00").waitFor();
      await panel.getByRole("button", { name: "Issue voucher" }).click();
      await until(async () => state.sent.length === 2, "the refund voucher to be sent");
      assert.equal(state.sent[1].kind, "refund_voucher");
      assert.equal(state.sent[1].amount_paise, 59_000_00);
      await panel.getByText("RFV/2026-27/001").waitFor();
    },
  },
  {
    id: "a-receipt-with-no-advance-says-so-and-a-refusal-is-the-servers-words",
    title: "a receipt that settled invoices offers no voucher, a refund with no receipt voucher says what comes first, and a refusal is shown",
    async run(env) {
      const { page } = env;
      const state = fresh({ nothing: "All of this receipt settled invoices that already existed on the day the money came." });
      const panel = await open(env, state);
      await panel.getByText(state.nothing).waitFor();
      assert.equal(await panel.getByRole("button", { name: "Issue voucher" }).isDisabled(), true, "a voucher is offered for no advance");
      state.nothing = null;
      await panel.getByRole("button", { name: "Refund voucher" }).click();
      await panel.getByText("Issue the receipt voucher first.", { exact: false }).waitFor();
      await panel.getByRole("button", { name: "Receipt voucher" }).click();
      await panel.getByLabel("What the advance is for").fill("Deposit");
      const issue = panel.getByRole("button", { name: "Issue voucher" });
      await until(async () => !(await issue.isDisabled()), "the voucher to be ready");
      env.stub.route({ method: "POST", re: /api\/advance-vouchers$/, ...refuse("The GSTR-1 for 092026 is filed.") });
      await issue.click();
      await panel.getByText("The GSTR-1 for 092026 is filed.").waitFor();
      assert.equal(await panel.getByLabel("What the advance is for").inputValue(), "Deposit", "a refusal emptied the form");
      await page.keyboard.press("Escape");
      await until(async () => (await page.getByRole("dialog").count()) === 0, "the panel to close");
    },
  },
];
