/**
 * WHAT A SUPPLIER WAS CREDITED BEFORE THE BOOKS CAME HERE (POST-B-139) AND WHAT A PAYMENT IS (POST-B-133).
 *
 * A client's Compliance > TDS > Dashboard: the CA records one supplier's figure for a section and year; it is sent as exact paise with the
 * day it runs to, a figure the books here also hold is said to count twice, a refusal is the server's own sentence with the form kept, and
 * Take off asks first. TDS > Add Deduction and Purchases > Vendors: the server's choices for what a payment is are offered for the sections
 * that have them and for no other, the one chosen is sent, the payment code or the reason there is none is shown as sent, another section
 * starts with nothing said, and a supplier's answer put back to "Not stated" is sent as null.
 */
import assert from "node:assert/strict";
import { pick, sameTickDouble, expectWrites, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { openTdsDeductionForm } from "../flows.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "tds-earlier-in-the-year";

const EARLIER = /api\/tds-workspace\/earlier-in-the-year/;
const SUPPLIER = { id: "v-kiran", client_id: "c1", name: "Kiran Consultants", gstin: null, pan: "AAKPK1234F", tds_applicable: true, tds_section: "194J(B)", tds_rate_bps: null,
                   credit_days: null, credit_limit_paise: null, is_active: true };
const SECTIONS_THAT_ADD_UP = [{ section: "194C", label: "Payments to contractors" }, { section: "194J(B)", label: "Professional fees" }];
const flat = async (locator) => (await locator.innerText()).replace(/\s+/g, " ");

async function openPanel(env, { rows = [], save, permissions = ["read", "write", "compute", "approve"] } = {}) {
  const { page, stub } = env;
  const kept = [...rows];
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { tds: permissions } }) });
  stub.route({ method: "GET", re: /api\/tds-workspace\/\?client_id=/, reply: () => ok({ summary: { total_challans: 0, total_deposited_paise: 0, total_returns: 0, total_certificates: 0 } }) });
  stub.route({ method: "GET", re: /api\/vendors\/\?/, reply: () => ok([SUPPLIER]) });
  stub.route({ method: "GET", re: EARLIER, reply: () => ok({ rows: kept, sections: SECTIONS_THAT_ADD_UP }) });
  stub.route({ method: "PUT", re: EARLIER, ...(save ?? { reply: (_req, raw) => {
    const body = JSON.parse(raw);
    kept.splice(0, kept.length, { id: "e1", vendor_name: SUPPLIER.name, also_recorded_here: { count: 0, credited_paise: 0 }, ...body });
    return ok(kept[0]);
  } }) });
  stub.route({ method: "DELETE", re: EARLIER, reply: () => { kept.length = 0; return ok({ removed: "e1" }); } });
  await page.goto(env.at("/compliance/tds/"), { waitUntil: "networkidle" });
  const panel = page.getByRole("region", { name: "Credited earlier in the year, before the books came here" });
  await until(async () => (await panel.count()) === 1 && (await panel.getByText(/Reading what was/).count()) === 0, "the panel");
  return panel;
}

const ROW = { id: "e1", vendor_id: SUPPLIER.id, vendor_name: SUPPLIER.name, financial_year: "2026-27", section: "194C", credited_paise: 9_00_000_00, tds_paise: 18_000_00,
              up_to: "2026-08-31", note: "As per Tally", also_recorded_here: { count: 2, credited_paise: 1_20_000_00 } };

const KINDS = [{ key: "in_money", label: "A benefit or perquisite in money, the tax taken out of it" }, { key: "in_kind", label: "A benefit in kind, or money that does not cover the tax, the tax being paid before release" }];
const PAID_FOR = [{ key: "professional_fee", label: "Fees for professional services" }, { key: "royalty", label: "Royalty, other than for a film" }];
const SECTIONS = { fy: "2026-27", rates_verified: true, rate_gap: null, sections: [
  { section: "194J(B)", label: "Professional fees", vendor_eligible: true, register_eligible: true, threshold_classes: [], payee_institutions: [], payment_kinds: PAID_FOR, supplier_payment_kinds: PAID_FOR },
  { section: "194R", label: "Benefit or perquisite", vendor_eligible: false, register_eligible: true, threshold_classes: [], payee_institutions: [], payment_kinds: KINDS, supplier_payment_kinds: [] },
  { section: "194H", label: "Commission or brokerage", vendor_eligible: true, register_eligible: true, threshold_classes: [], payee_institutions: [], payment_kinds: [], supplier_payment_kinds: [] },
] };
const NO_CODE = "What this benefit was is not recorded, so its payment code cannot be given.";

export const scenarios = [
  {
    id: "a-suppliers-earlier-figure-is-recorded-once-in-exact-paise",
    title: "a supplier's figure for a section is sent once, in paise, with the day it runs to, and is then on the list",
    async run(env) {
      const { page, stub } = env;
      const panel = await openPanel(env);
      assert.match(await flat(panel), /None recorded for 2026-27/);
      await panel.getByRole("button", { name: "Record a supplier", exact: true }).click();
      await pick(page, panel.getByRole("button", { name: "Supplier", exact: true }), SUPPLIER.name);
      await panel.locator("#earlier-section").selectOption("194J(B)");
      await typeAndLeave(panel.locator("#earlier-up-to"), "31/08/2026");
      await panel.locator("#earlier-credited").fill("4,25,000.50");
      await panel.locator("#earlier-tds").fill("42,500");
      await sameTickDouble(panel.getByRole("button", { name: "Record", exact: true }));
      await expectWrites(stub, EARLIER, 1, "two same-tick clicks on Record", "PUT");
      const body = JSON.parse(stub.writesTo(EARLIER, "PUT")[0].body);
      assert.deepEqual({ ...body, client_id: undefined }, { client_id: undefined, vendor_id: SUPPLIER.id, financial_year: "2026-27", section: "194J(B)", credited_paise: 42500050,
        tds_paise: 4250000, up_to: "2026-08-31", note: null });
      await until(async () => /₹4,25,000\.50/.test(await flat(panel)), "the row on the list");
      assert.match(await flat(panel), /counts towards the supplier's limit/);
    },
  },
  {
    id: "an-earlier-figure-the-books-also-hold-is-said-and-taking-it-off-asks-first",
    title: "a figure that covers bills recorded here says how many are counted twice; Change fills the form; Take off asks before it removes",
    async run(env) {
      const { page, stub } = env;
      const panel = await openPanel(env, { rows: [ROW] });
      assert.match(await flat(panel), /2 bills of ₹1,20,000\.00 dated on or before 31 Aug 2026 are also in these books, so counted twice/);
      await panel.getByRole("button", { name: "Change Kiran Consultants, section 194C" }).click();
      assert.equal(await panel.locator("#earlier-credited").inputValue(), "900000.00");
      assert.equal(await panel.locator("#earlier-section").inputValue(), "194C");
      await panel.getByRole("button", { name: "Cancel", exact: true }).click();
      await panel.getByRole("button", { name: "Take off Kiran Consultants, section 194C" }).click();
      await page.getByText("Take this figure off?").waitFor();
      assert.equal(stub.writesTo(EARLIER, "DELETE").length, 0, "it was taken off before the question was answered");
      await page.getByRole("button", { name: "Take it off", exact: true }).click();
      await until(async () => /None recorded/.test(await flat(panel)), "the empty list");
      assert.equal(stub.writesTo(EARLIER, "DELETE").length, 1);
    },
  },
  {
    id: "an-earlier-figure-the-server-refuses-keeps-the-form",
    title: "a refusal is the server's own sentence and what was typed stays; a member who may only read has no button",
    async run(env) {
      const { page } = env;
      const panel = await openPanel(env, { save: refuse("The tax deducted cannot be more than what was credited.") });
      await panel.getByRole("button", { name: "Record a supplier", exact: true }).click();
      await panel.getByRole("button", { name: "Record", exact: true }).click();
      await panel.getByText("Choose the supplier, the section and the last day the figure covers.").waitFor();
      await pick(page, panel.getByRole("button", { name: "Supplier", exact: true }), SUPPLIER.name);
      await panel.locator("#earlier-section").selectOption("194C");
      await typeAndLeave(panel.locator("#earlier-up-to"), "31/08/2026");
      await panel.locator("#earlier-credited").fill("100");
      await panel.locator("#earlier-tds").fill("200");
      await panel.getByRole("button", { name: "Record", exact: true }).click();
      await panel.getByText("The tax deducted cannot be more than what was credited.").waitFor();
      assert.equal(await panel.locator("#earlier-credited").inputValue(), "100", "what was typed went with the refusal");
      const read = await openPanel(env, { rows: [ROW], permissions: ["read"] });
      assert.equal(await read.getByRole("button", { name: /Record a supplier|Change|Take off/ }).count(), 0);
      assert.match(await flat(read), /needs the TDS compute permission/);
    },
  },
  {
    id: "a-typed-deduction-says-what-the-payment-is-and-shows-its-code",
    title: "TDS > Add Deduction: 194R asks what the benefit was, the answer is sent and its payment code shown; 194H asks nothing and starts with nothing said",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /api\/vendors\/\?/, reply: () => ok([]) });
      stub.route({ method: "GET", re: /api\/tds\/sections/, reply: () => ok(SECTIONS) });
      const previews = [];
      stub.route({ method: "POST", re: /tds-workspace\/deductions\/preview$/, reply: (_req, raw) => {
        const sent = JSON.parse(raw);
        previews.push(sent);
        const code = sent.section !== "194R" ? "1006" : sent.payment_kind === "in_kind" ? "1034" : null;
        return ok({ tds_rate_pct: 10, tds_paise: 5000000, quarter: "Q2", financial_year: "2026-27", explain: { applies: true, reason: null, rate_pct: 10, tds_paise: 5000000, rate_basis: "At 10%.",
          fy_prior_taxable_paise: 0, fy_prior_tds_paise: 0, gaps: [], gap_messages: [], payment_code: { code, gap: code ? null : NO_CODE, assumption: null } } });
      } });
      const form = await openTdsDeductionForm(env);
      await typeAndLeave(form.locator("#tds-payment-date"), "15/08/2026");
      await pick(page, form.getByRole("button", { name: "TDS Section", exact: true }), "194R");
      const kind = form.locator("#tds-payment-kind");
      await kind.waitFor();
      await form.getByText(NO_CODE).waitFor();
      await kind.selectOption("in_kind");
      await form.getByText("Payment code 1034 on the statement.").waitFor();
      stub.forgetWrites();
      await form.getByRole("button", { name: "Add Deduction", exact: true }).click();
      await until(async () => stub.writesTo(/tds-workspace\/deductions$/, "POST").length === 1, "the save");
      assert.equal(JSON.parse(stub.writesTo(/tds-workspace\/deductions$/, "POST")[0].body).payment_kind, "in_kind");
      assert.ok(previews.some((p) => p.payment_kind === "in_kind"), "the quote was not asked with the answer");
    },
  },
  {
    id: "another-section-starts-with-nothing-said-about-the-payment",
    title: "TDS > Add Deduction: choosing another section takes the answer away, and a section with no choices asks nothing",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /api\/tds\/sections/, reply: () => ok(SECTIONS) });
      const form = await openTdsDeductionForm(env);
      const kind = form.locator("#tds-payment-kind");
      await pick(page, form.getByRole("button", { name: "TDS Section", exact: true }), "194R");
      await kind.selectOption("in_money");
      await pick(page, form.getByRole("button", { name: "TDS Section", exact: true }), "194H");
      await until(async () => (await kind.count()) === 0, "the question to go for a section without choices");
      await pick(page, form.getByRole("button", { name: "TDS Section", exact: true }), "194R");
      assert.equal(await kind.inputValue(), "", "the answer to another section came back");
    },
  },
  {
    id: "a-supplier-says-what-it-is-paid-for-and-not-stated-clears-it",
    title: "Purchases > Vendors: a supplier's answer shows as recorded, and put back to Not stated it is sent as null",
    async run(env) {
      const { page, stub } = env;
      const row = { ...SUPPLIER, id: "v-roy", name: "Tuneful Rights", tds_payment_kind: "royalty", interest_threshold_class: null };
      stub.route({ method: "GET", re: /api\/tds\/sections/, reply: () => ok(SECTIONS) });
      stub.setTable("vendors", [row]);
      stub.route({ method: "PATCH", re: /api\/vendors\/v-roy$/, reply: (_req, raw) => ok({ ...row, ...JSON.parse(raw) }) });
      await page.goto(env.at("/purchases/?tab=vendors"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Actions for Tuneful Rights" }).click();
      await page.getByRole("button", { name: "Edit", exact: true }).click();
      const kind = page.locator("#vendor-payment-kind");
      await until(async () => (await kind.count()) === 1, "the question on the supplier form");
      assert.equal(await kind.inputValue(), "royalty");
      await kind.selectOption("");
      await page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await until(async () => stub.writesTo(/api\/vendors\/v-roy$/, "PATCH").length === 1, "the save");
      const body = JSON.parse(stub.writesTo(/api\/vendors\/v-roy$/, "PATCH")[0].body);
      assert.ok("tds_payment_kind" in body && body.tds_payment_kind === null, JSON.stringify(body));
      assert.ok(!("interest_threshold_class" in body), "a class nobody recorded was sent");
    },
  },
];
