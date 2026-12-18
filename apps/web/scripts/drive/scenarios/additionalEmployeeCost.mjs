/**
 * Group: the additional employee cost working (section 80JJAA; section 146 of the 2025 Act) on a client's Tax, driven in a browser (POST-A-610).
 *
 *   1. the working lists payroll's employees with the server's reason for each, asks the business's facts, sends each answer the person
 *      gives, and offers to record a settled deduction as a claim (the claim carries the section and the server's figure);
 *   2. a year the Act leaves open shows the range and the reading, and offers no claim to record;
 *   3. an earlier year's cost typed as Indian amounts are written is sent in paise, and one that is not an amount is said on the box
 *      and not sent.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { until } from "../kit.mjs";

export const group = "additional-employee-cost";

const LINES = [
  { key: "a", name: "ASHA", emoluments_paise: 24000000, counted: true, reason: "An additional employee.", open_point: null,
    carried_from_previous_year: false, days_employed: 365, months: 12 },
  { key: "b", name: "BIMAL", emoluments_paise: 12000000, counted: false,
    reason: "Employed 182 days in the year, fewer than 240; if employed 240 days in the next year, they are counted there.",
    open_point: null, carried_from_previous_year: false, days_employed: 182, months: 6 },
];

function working({ settled, open }) {
  const cost = open ? null : 24000000;
  return {
    financial_year: "2025-26", provision: "section 80JJAA of the Income-tax Act 1961", report_form: "Form No. 10DA (rule 19AB)",
    payroll_kept_here: true, minimum_days: 240, monthly_limit_paise: 2500000,
    year: { cost_paise: cost, low_paise: open ? 0 : null, high_paise: open ? 24000000 : null, employees_on_preceding_year_end: 10,
            employees_on_year_end: 12, first_year_of_new_business: false, lines: LINES,
            readings: open ? ["Emoluments were paid otherwise than by the prescribed modes to: ASHA. The CA decides."] : [], gaps: [], notes: [] },
    source: { payroll_headcount: { preceding_year_end: 10, year_end: 12 }, headcount_from: { preceding_year_end: "payroll", year_end: "payroll" },
              runs: { runs: 12, paid_through_a_bank_account: 12 }, not_yet_paid: [], carried: [] },
    deduction: {
      financial_year: "2025-26", provision: "section 80JJAA of the Income-tax Act 1961", report_form: "Form No. 10DA (rule 19AB)",
      allowed: settled ? true : null, deduction_paise: settled && !open ? 7200000 : null,
      low_paise: open ? 0 : null, high_paise: open ? 7200000 : null,
      shares: [
        { employment_year: "2025-26", cost_paise: cost, low_paise: null, high_paise: null, share_paise: open ? null : 7200000,
          share_low_paise: open ? 0 : 7200000, share_high_paise: 7200000, source: "worked from payroll", rests_on_reading: false },
        { employment_year: "2024-25", cost_paise: 0, low_paise: 0, high_paise: 0, share_paise: 0, share_low_paise: 0, share_high_paise: 0,
          source: "stated by the CA from that year's report", rests_on_reading: false },
        { employment_year: "2023-24", cost_paise: 0, low_paise: 0, high_paise: 0, share_paise: 0, share_low_paise: 0, share_high_paise: 0,
          source: "stated by the CA from that year's report", rests_on_reading: false },
      ],
      bars: [], gaps: settled ? [] : ["Say whether section 44AB applies to the assessee for the year: the deduction is only for one to whom it does."],
      readings: open ? ["2025-26: Emoluments were paid otherwise than by the prescribed modes to: ASHA. The CA decides."] : [],
    },
    stated_costs: {}, earlier_years: ["2024-25", "2023-24"],
  };
}

const WORKING = /api\/income-tax\/section-80jjaa\?/;
const CLAIM = /api\/itr\/deductions$/;

async function atTheWorking(env, { open = false } = {}) {
  const { page, stub } = env;
  const asked = [];
  stub.route({ method: "GET", re: WORKING, reply: (req, body, url) => {
    asked.push(new URLSearchParams(url.search));
    const settled = url.search.includes("audit_section_applies=true");
    return ok(working({ settled, open }));
  } });
  stub.route({ method: "POST", re: CLAIM, reply: () => ok({ id: "claim-1" }) });
  await page.goto(env.at("/tax/?tool=section-80jjaa"), { waitUntil: "networkidle" });
  await page.getByText("The employees of 2025-26, from payroll").waitFor();
  return asked;
}

export const scenarios = [
  {
    id: "the-working-lists-payrolls-employees-sends-each-answer-and-records-a-settled-claim",
    title: "the working lists payroll's employees with the server's reasons, sends each answer given, and records a settled deduction as a claim",
    async run(env) {
      const { page, stub } = env;
      const asked = await atTheWorking(env);
      await page.getByText("ASHA").first().waitFor();
      await page.getByText(/fewer than 240/).first().waitFor();
      await page.getByText("The deduction cannot be given yet.").waitFor();
      assert.equal(await page.getByRole("button", { name: "Record as a deduction claim" }).count(), 0, "a claim was offered with a gap open");
      await page.getByLabel(/The tax audit section applies/).selectOption("true");
      await until(async () => asked.some((q) => q.get("audit_section_applies") === "true"), "the audit answer reaching the server");
      await page.getByLabel(/^The Government pays the entire EPS contribution for ASHA/).check();
      await until(async () => asked.some((q) => q.get("government_pays_entire_eps") === "a"), "the EPS tick reaching the server");
      await page.getByLabel(/^The Government pays the entire EPS contribution for ASHA/).uncheck();
      const record = page.getByRole("button", { name: "Record as a deduction claim" });
      await record.waitFor();
      await record.click();
      await until(async () => stub.writesTo(CLAIM, "POST").length === 1, "the claim");
      const sent = JSON.parse(stub.writesTo(CLAIM, "POST")[0].body || "{}");
      assert.equal(sent.section, "80JJAA");
      assert.equal(sent.claimed_amount_paise, 7200000);
      assert.equal(sent.financial_year, "2025-26");
      await page.getByText(/Recorded as a claim of/).waitFor();
    },
  },
  {
    id: "a-year-the-act-leaves-open-shows-the-range-and-the-reading-and-offers-no-claim",
    title: "a year the Act leaves open shows the range and the reading, and offers no claim to record",
    async run(env) {
      const { page } = env;
      await atTheWorking(env, { open: true });
      await page.getByLabel(/The tax audit section applies/).selectOption("true");
      await page.getByText("The Act leaves this open; the CA decides.").first().waitFor();
      await page.getByText(/to ₹72,000/).first().waitFor();
      assert.equal(await page.getByRole("button", { name: "Record as a deduction claim" }).count(), 0, "a claim was offered on an open reading");
    },
  },
  {
    id: "an-earlier-years-cost-is-sent-in-paise-and-an-unreadable-one-is-said-and-not-sent",
    title: "an earlier year's cost typed as 1,25,000 is sent in paise, and one that is not an amount is said on the box and not sent",
    async run(env) {
      const { page } = env;
      const asked = await atTheWorking(env);
      const box = page.getByLabel("Additional employee cost of 2024-25 (rupees)");
      await box.fill("1,25,000");
      await until(async () => asked.some((q) => (q.get("stated_costs") ?? "").includes("2024-25=12500000")), "the stated cost reaching the server");
      const before = asked.length;
      await box.fill("12abc");
      await page.getByText("Type an amount, as 1,25,000.").waitFor();
      assert.equal(await box.getAttribute("aria-invalid"), "true");
      await page.waitForTimeout(600);
      assert.ok(asked.slice(before).every((q) => !(q.get("stated_costs") ?? "").includes("12abc")), "an unreadable amount was sent");
    },
  },
];
