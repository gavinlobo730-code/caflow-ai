/**
 * A LEAVER'S GRATUITY SAYS WHICH WAGE IT IS ON, AND A FIXED TERM LEFT EARLY IS PAID ONLY ON THE CA'S TICK (POST-C-132). The settlement
 * shows the server's sentences (which wage, on whose word, the figure on basic and DA) and, for a fixed-term employee only, the tick that
 * pays on one year of service. The tick goes when "the fixed term has expired" is chosen, because the two cannot both be true, and is not
 * sent with it. The Statutory Deductions screen names the wage a month beside a gratuity that is not on that month's basic and DA.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { openEmployeeDrawer, typeAndLeave } from "../scenarios/dates.mjs";

export const group = "leaver-gratuity";

const BASIS = "Gratuity is worked on the Code's wages, ₹32,500.00 a month, because the employment ended on or after 21-11-2025. On basic pay and "
  + "dearness allowance alone, ₹20,000.00 a month, it would be ₹1,26,923.07.";
const LEFT_EARLY = "3 completed years of service. Section 53(1) waives the five years only where the employment ends by the expiry of the fixed "
  + "term, so nothing is shown as payable. On the Ministry's reading the gratuity would be ₹56,250.00.";

const settlement = (gratuity, gaps) => ok({
  employee_id: "emp-1", problems: [], deductions: [], gaps,
  components: [{ label: "Gratuity", gross_paise: gratuity, exempt_paise: gratuity, taxable_paise: 0, tax_head: "17(3)", exempt_section: "10(10)",
    statute: "Code on Social Security, 2020 section 53; Income-tax Act, 2025 section 19(1)" }],
  totals: { gross_paise: gratuity, taxable_paise: 0, net_payable_paise: gratuity },
});

const fixedTermEmployee = async (env, sent) => {
  await openEmployeeDrawer(null)({ ...env, page: env.page, stub: new Proxy(env.stub, {
    get: (t, k) => (k === "route" ? (r) => t.route(/payroll\\\/employees\\\?/.test(String(r.re)) ? { ...r, reply: () => ok([{
      id: "emp-1", name: "Asha Rao", designation: "Accountant", basic_paise: 20_000_00, hra_percent: 40, pf_applicable: true, esi_applicable: false,
      pt_applicable: true, status: "active", joining_date: "2024-01-01", fixed_term_employment: true }]) } : r) : t[k]) }) });
  env.stub.route({ method: "POST", re: /employees\/emp-1\/settlement$/, reply: (_req, raw) => {
    const body = JSON.parse(raw); sent.push(body);
    return body.fixed_term_one_year_though_left_early ? settlement(56_250_00, [BASIS]) : settlement(0, [LEFT_EARLY]);
  } });
  await env.page.getByRole("button", { name: "Full & final", exact: true }).click();
};

export const scenarios = [
  {
    id: "leaver-gratuity-is-paid-on-the-early-reading-only-when-ticked",
    title: "Payroll > an employee > Full & final: a fixed term left early shows both readings, and the tick pays on the Ministry's",
    async run(env) {
      const { page } = env;
      const sent = [];
      await fixedTermEmployee(env, sent);
      await typeAndLeave(page.locator("#drawer-last-working-day"), "31/12/2026");
      await page.getByRole("button", { name: "Compute", exact: true }).click();
      await page.getByText("On the Ministry's reading the gratuity would be").waitFor();
      assert.equal(sent[0].fixed_term_one_year_though_left_early, false);
      const tick = page.getByRole("checkbox", { name: /Left before the term ended/ });
      await tick.check();
      await page.getByRole("button", { name: "Compute", exact: true }).click();
      await page.getByText("On basic pay and dearness allowance alone").waitFor();
      assert.equal(sent[1].fixed_term_one_year_though_left_early, true);
      assert.equal(sent[1].fixed_term_contract_expired, false);
      // "the term has expired" takes the other tick away and stops it being sent
      await page.getByRole("checkbox", { name: /The fixed term has expired/ }).check();
      assert.equal(await tick.count(), 0);
      await page.getByRole("button", { name: "Compute", exact: true }).click();
      await until(async () => sent.length === 3, "the third computation");
      assert.equal(sent[2].fixed_term_contract_expired, true);
      assert.equal(sent[2].fixed_term_one_year_though_left_early, false);
    },
  },
  {
    id: "leaver-gratuity-position-names-the-wage-a-month",
    title: "Payroll > Statutory Deductions: a gratuity on the Code's wages names the wage, and one on this month's basic and DA does not",
    async run(env) {
      const { page, stub } = env;
      const row = (id, name, over) => ({ employee_id: id, name, basic_paise: 20_000_00, da_paise: 0, gross_paise: 35_000_00, pf_wages_paise: 0,
        pf_wages_addback_paise: 0, pf_wages_rule_applied: true, pf_applicable: false, pf_on_actual_wages: false, esi_applicable: false,
        pf_employee_paise: 0, pf_employer_paise: 0, pf_employer_eps_paise: 0, pf_employer_epf_paise: 0, edli_paise: 0, pf_admin_paise: 0,
        eps_eligible: true, esi_employee_paise: 0, esi_employer_paise: 0, joining_date: "2016-01-01", gratuity_eligible: true, gratuity_years: 10,
        gratuity_reasons: [], ...over });
      stub.route({ method: "GET", re: /payroll\/statutory-position\?/, reply: () => ok({ month: "2026-12", financial_year: "2026-27", gaps: [],
        totals: { gratuity_paise: 3_33_173_07 }, rows: [
          row("e1", "Asha Rao", { gratuity_payable_paise: 2_06_250_00, gratuity_wages_paise: 32_500_00, gratuity_basis: "code_wages" }),
          row("e2", "Dev Shah", { gratuity_payable_paise: 1_26_923_07, gratuity_wages_paise: 20_000_00, gratuity_basis: "code_wages" })] }) });
      await page.goto(`${env.base}/payroll/statutory/?client=${CLIENT_ID}`, { waitUntil: "networkidle" });
      const table = page.getByRole("row").filter({ hasText: "Asha Rao" });
      await table.waitFor();
      assert.match((await table.innerText()).replace(/\s+/g, " "), /on ₹32,500(\.00)? a month/);
      assert.doesNotMatch(await page.getByRole("row").filter({ hasText: "Dev Shah" }).innerText(), /a month/);
      await page.getByRole("button", { name: "Generate Challan Summary", exact: true }).click();
      await page.getByText("Total gratuity liability", { exact: true }).waitFor();
      assert.match((await page.locator("main").innerText()).replace(/\s+/g, " "), /From 21 November 2025 it is the Code.s/);
    },
  },
];
