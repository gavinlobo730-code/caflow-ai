/**
 * Group: what a CA records once for a client's income tax, driven in a browser (POST-A-074, POST-B-124, POST-B-130).
 *
 *   1. THE REGIME OPTION: the years on record are listed; a year is added with the form's date typed as an Indian date and sent as the ISO day,
 *      and a year whose return carries the option is asked for no form; a year is taken off by its own label;
 *   2. A LOSS WITH NO LIMIT OF TIME: the form asks for no last year, sends none, and the list says it never expires;
 *   3. A LOSS OF THE YEAR BESIDE A CAPITAL GAIN: the boxes appear only then, the paise typed travel, and the working says what went where;
 *   4. A CARRIED-OVER BILL: "Not said" is not 0; the amount is sent once in paise and the server's answer is what the row then shows.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { sameTickDouble, expectWrites, until } from "../kit.mjs";
import { CLIENT_ID, CLIENT_ROW } from "../fixtures.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "income-tax-records";

const OPTION = /income-tax\/regime-election$/;
const LOSSES = /itr\/bf-losses$/;
const COMPUTE = /income-tax\/compute$/;
const STATE = /income-tax\/msme-43bh\/carried-over$/;
const ACTIONS = [{ code: "opted_out", label: "Opted out of the new regime" }, { code: "withdrew", label: "Withdrew the option" },
                 { code: "none_before", label: "No option before this year" }];
const YEARS = [{ financial_year: "2026-27", form_10iea: false }, { financial_year: "2025-26", form_10iea: true }, { financial_year: "2024-25", form_10iea: true }];
const TYPES = [
  { loss_type: "business", label: "Business loss", section: "§72(3)", years: 8, never_expires: false, note: "Eight assessment years, against business income." },
  { loss_type: "unabsorbed_depreciation", label: "Unabsorbed depreciation", section: "§32(2)", years: null, never_expires: true, note: "No limit of time." },
];

async function openComputation(env, { recorded = () => [], business = true } = {}) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "approve", "compute"] } }) });
  stub.setTable("clients", [{ ...CLIENT_ROW, entity_type: "Individual" }]);
  stub.route({ method: "GET", re: /income-tax\/financial-years$/, reply: () => ok({ financial_years: [{ fy: "2025-26", verified: true }], current_fy: "2025-26" }) });
  stub.route({ method: "GET", re: /income-tax\/assessee-kind\?/, reply: () => ok({
    kind: "individual", refusal: null, implies_business_income: business, unavailable_reliefs: [], basis_note: null, asks_about_members: false }) });
  stub.route({ method: "GET", re: /itr\/loss-types$/, reply: () => ok({ types: TYPES, verified: true }) });
  stub.route({ method: "GET", re: /income-tax\/regime-election\?/, reply: () => ok({
    financial_year: "2025-26", regime: "old", route: "form_10iea", headline: recorded().length ? "The option made earlier still applies" : "Form 10-IEA is required",
    form_10iea_required: !recorded().length, due_date: recorded().length ? null : "2026-08-31", election_is_available: true, history_unknown: !recorded().length,
    reasons: ["The server's own sentence about the option."], recorded: recorded(), actions: ACTIONS, years: YEARS }) });
  await page.goto(env.at("/tax/computation/"), { waitUntil: "networkidle" });
}

async function openCarriedOver(env, bill) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "write", "compute"], accounting: ["read", "write"] } }) });
  stub.route({ method: "GET", re: /income-tax\/msme-43bh\?/, reply: () => ok({
    financial_year: "2026-27", applicable: true, disallowed_paise: 0, allowed_on_payment_paise: bill().allowed_this_year_paise ?? 0, bills: [], caveats: ["A caveat."], source: "derived",
    gaps: bill().disallowed_paise === null ? ["1 bill(s) carried over from the client's old system do not say whether the return for their own year disallowed them."] : [],
    carried_over_bills: [bill()], ca_review_required: true,
    msmed_interest: { as_at: "2027-03-31", bank_rate_source: null, charged_rate_bps: null, interest_paise: 0, amounts: [], gaps: [], caveats: [] } }) });
  await page.goto(env.at("/purchases/?tab=msme"), { waitUntil: "networkidle" });
  await page.getByRole("region", { name: "Bills carried over" }).waitFor();
}

export const scenarios = [
  {
    id: "the-regime-option-is-recorded-once-with-its-form",
    title: "a year of the option is recorded with its form's date and number; a year made in the return asks for no form; a year is taken off",
    async run(env) {
      const { page, stub } = env;
      let held = [];
      await openComputation(env, { recorded: () => held });
      await page.getByRole("button", { name: "Run Computation" }).click();
      const panel = page.getByTestId("regime-election");
      await panel.getByText("Form 10-IEA is required, on or before 31 Aug 2026").waitFor();
      await panel.getByText("Nothing yet. If the client never opted out, record that too.").waitFor();
      stub.route({ method: "PUT", re: OPTION, reply: (_req, raw) => {
        const b = JSON.parse(raw);
        held = [{ id: "e1", financial_year: b.financial_year, action: b.action, words: "Opted out of the new regime", form_10iea_filed_on: b.form_10iea_filed_on, form_10iea_acknowledgement: b.form_10iea_acknowledgement }];
        return ok({ recorded: held, actions: ACTIONS, years: YEARS });
      } });
      await panel.getByRole("button", { name: "Record a year" }).click();
      await panel.getByRole("button", { name: "Record", exact: true }).click();
      await panel.getByText("Choose the year and what happened in it.").waitFor();
      await panel.getByLabel("What happened").selectOption("opted_out");
      await panel.getByLabel("Financial year").selectOption("2026-27");
      assert.equal(await panel.getByLabel("Form 10-IEA filed on").count(), 0, "a year whose return carries the option was asked for a form");
      await panel.getByLabel("Financial year").selectOption("2024-25");
      await typeAndLeave(panel.getByLabel("Form 10-IEA filed on"), "20/07/2025");
      await panel.getByLabel("Acknowledgement number").fill("123456789012345");
      await sameTickDouble(panel.getByRole("button", { name: "Record", exact: true }));
      await expectWrites(stub, OPTION, 1, "two same-tick clicks on Record");
      assert.deepEqual(JSON.parse(stub.writesTo(OPTION)[0].body), {
        client_id: CLIENT_ID, financial_year: "2024-25", action: "opted_out", form_10iea_filed_on: "2025-07-20", form_10iea_acknowledgement: "123456789012345" });
      await panel.getByText("The option made earlier still applies").waitFor();
      await panel.getByText("Form 10-IEA of 20 Jul 2025, 123456789012345").waitFor();
      let taken = null;
      stub.route({ method: "DELETE", re: /income-tax\/regime-election\?/, reply: (_req, _raw, url) => { taken = String(url); held = []; return ok({ recorded: [], actions: ACTIONS, years: YEARS }); } });
      await panel.getByRole("button", { name: "Take FY 2024-25 off the record" }).click();
      await panel.getByText("Form 10-IEA is required, on or before 31 Aug 2026").waitFor();
      assert.match(taken, /financial_year=2024-25/);
    },
  },
  {
    id: "an-option-that-cannot-be-true-is-refused-in-the-panel",
    title: "the server's refusal of a year is shown in the panel in its own words and what was typed stays",
    async run(env) {
      const { page, stub } = env;
      await openComputation(env);
      const sentence = "The option can be withdrawn only once, and FY 2024-25 already records it.";
      stub.route({ method: "PUT", re: OPTION, ...refuse(sentence, 422) });
      await page.getByRole("button", { name: "Run Computation" }).click();
      const panel = page.getByTestId("regime-election");
      await panel.getByRole("button", { name: "Record a year" }).click();
      await panel.getByLabel("Financial year").selectOption("2025-26");
      await panel.getByLabel("What happened").selectOption("none_before");
      assert.equal(await panel.getByLabel("Form 10-IEA filed on").count(), 0, "no option was made, so there is no form to ask about");
      await panel.getByRole("button", { name: "Record", exact: true }).click();
      await panel.getByRole("alert").getByText(sentence).waitFor();
      assert.equal(await panel.getByLabel("Financial year").inputValue(), "2025-26");
    },
  },
  {
    id: "depreciation-brought-forward-has-no-last-year",
    title: "a kind the Act carries forward with no limit is asked for no last year, sends none, and the list says it never expires",
    async run(env) {
      const { page, stub } = env;
      await openComputation(env);
      stub.route({ method: "POST", re: LOSSES, reply: (_req, raw) => {
        const b = JSON.parse(raw);
        stub.setTable("brought_forward_losses", [{ id: "l1", client_id: CLIENT_ID, ...b, remaining_amount_paise: b.original_amount_paise, expiry_assessment_year: null, assessed_amount_paise: null, assessment_order_reference: null }]);
        return ok({ id: "l1" });
      } });
      await page.getByRole("button", { name: /Brought Forward Losses/ }).click();
      await page.getByText("§32(2) (unabsorbed depreciation, no limit)").waitFor();
      await page.getByRole("button", { name: "Record a loss" }).click();
      await page.locator("#bf-loss-type").selectOption("business");
      await page.locator("#bf-loss-expiry").waitFor();
      await page.locator("#bf-loss-type").selectOption("unabsorbed_depreciation");
      assert.equal(await page.locator("#bf-loss-expiry").count(), 0, "a last year was asked for depreciation that has none");
      await page.locator("#bf-loss-ay").selectOption("2024-25");
      await page.locator("#bf-loss-amount").fill("3,50,000");
      await sameTickDouble(page.getByRole("button", { name: "Record", exact: true }));
      await expectWrites(stub, LOSSES, 1, "two same-tick clicks on Record");
      assert.deepEqual(JSON.parse(stub.writesTo(LOSSES)[0].body), {
        client_id: CLIENT_ID, assessment_year: "2024-25", loss_type: "unabsorbed_depreciation", original_amount_paise: 350_000_00 });
      await page.getByText("Unabsorbed depreciation — AY 2024-25").waitFor();
      await page.getByText("Never expires").waitFor();
    },
  },
  {
    id: "a-loss-goes-against-a-gain-only-as-far-as-it-is-said",
    title: "the boxes appear only for a loss beside a capital gain, the amount typed travels in paise, and the working says what went where",
    async run(env) {
      const { page, stub } = env;
      await openComputation(env);
      stub.route({ method: "POST", re: COMPUTE, reply: () => ok({
        income: { taxable_income_paise: 700_000_00 }, tax: { total_tax_paise: 0, rebate_87a_paise: 0 }, payable: { net_payable_paise: 0, is_refund: false },
        warnings: [], current_year: { set_off_paise: 300_000_00, lines: [{ head: "business income", section: "s.71(1) with s.71(2A)", loss_paise: 500_000_00,
          against: [{ head: "short-term capital gains", amount_paise: 300_000_00 }], left_paise: 200_000_00 }] },
        brought_forward: { set_off_paise: 0, lines: [], offered_from_record: [] } }) });
      stub.route({ method: "POST", re: /itr\/snapshots$/, reply: () => ok({ id: "s1" }) });
      await page.getByRole("button", { name: "Run Computation" }).click();
      const box = page.getByTestId("losses-against-gains");
      await page.getByLabel("Short-Term Capital Gains (₹)").fill("4,00,000");
      assert.equal(await box.count(), 0, "asked with no loss");
      await page.getByLabel("Business Income (₹)").fill("-500000");
      await page.getByLabel("Resident in India in the year").selectOption("yes");   // the age decides nothing under the new regime, so it is not asked
      await box.getByLabel("Against short-term gains (₹)").fill("3,00,000");
      await page.getByRole("button", { name: /^Compute/ }).click();
      await until(async () => stub.writesTo(COMPUTE).length === 1, "the computation to be sent");
      assert.deepEqual(JSON.parse(stub.writesTo(COMPUTE)[0].body).losses_against_gains, { stcg_paise: 300_000_00, ltcg_paise: 0, ltcg_other_paise: 0 });
      const working = page.getByTestId("current-year-losses");
      await working.getByText(/₹3,00,000 against short-term capital gains; ₹2,00,000 left/).waitFor();
    },
  },
  {
    id: "what-an-earlier-return-disallowed-is-stated-on-the-bill",
    title: "a carried-over bill that says nothing is not nil; the amount is sent once in paise and the row then shows the server's figures",
    async run(env) {
      const { page, stub } = env;
      let bill = { bill_id: "b1", bill_no: "OLD/9", bill_date: "2025-06-10", bill_financial_year: "2025-26", vendor_name: "Bolt Works", total_paise: 118_000_00, disallowed_paise: null };
      await openCarriedOver(env, () => bill);
      const region = page.getByRole("region", { name: "Bills carried over" });
      const box = region.getByLabel("Disallowed in FY 2025-26 (₹)");
      assert.equal(await box.inputValue(), "", "an unstated amount read as a figure");
      const save = region.getByRole("button", { name: "Save" });
      assert.equal(await save.isDisabled(), true, "Save was live with nothing changed");
      stub.route({ method: "PUT", re: STATE, reply: (_req, raw) => {
        bill = { ...bill, disallowed_paise: JSON.parse(raw).disallowed_paise, allowed_before_paise: 0, allowed_this_year_paise: 50_000_00, left_paise: 50_000_00 };
        return ok({ bill_id: "b1", disallowed_paise: bill.disallowed_paise });
      } });
      await box.fill("1,00,000");
      await sameTickDouble(save);
      await expectWrites(stub, STATE, 1, "two same-tick clicks on Save");
      assert.deepEqual(JSON.parse(stub.writesTo(STATE)[0].body), { client_id: CLIENT_ID, bill_id: "b1", disallowed_paise: 100_000_00 });
      await region.getByText(/allowed in FY 2026-27, ₹50,000.00 still disallowed/).waitFor();
      assert.equal(await page.getByText(/do not say whether the return/).count(), 0);
    },
  },
];
