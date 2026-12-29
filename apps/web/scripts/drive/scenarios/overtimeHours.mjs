/**
 * PAYROLL > ATTENDANCE > ONE-TIME EARNINGS: overtime as hours at a rate (POST-B-148).
 *
 *   1. hours and a rate are sent as typed and no amount of the browser's own; a row left without hours is not sent; a blank rate is the server's least rate;
 *   2. somebody whose last payment is taken off the screen is named to the server, so it does not come back.
 */
import assert from "node:assert/strict";
import { CLIENT_ID } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "overtime-hours";

const PUT = /payroll\/one-time-earnings$/;
const sent = (stub) => stub.writesTo(PUT).map((w) => (typeof w.body === "string" ? JSON.parse(w.body) : w.body));

async function open(env, rows) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /payroll\/attendance-board/, reply: (_req, _body, url) => ok({ month: url.searchParams.get("month"), practice_client_id: null, attendance: [],
    employees: [{ id: "emp-1", name: "Ravi Kumar", designation: null, client_id: CLIENT_ID }, { id: "emp-2", name: "Asha Rao", designation: null, client_id: CLIENT_ID }] }) });
  stub.route({ method: "GET", re: /payroll\/one-time-earnings\?/, reply: () => ok({ locked: false, payroll_enabled: true, rows }) });
  stub.route({ method: "GET", re: /one-time-earnings\/defaults/, reply: () => ok({ pf_wages: false, esi_wages: false, taxable: true, reason: "Clause (h)." }) });
  stub.route({ method: "GET", re: /one-time-earnings\/overtime-rates/, reply: () => ok({ month: "2026-10", how: "The least rate is twice the month's wages, over 26 days of 8 hours.",
    rates: [{ employee_id: "emp-1", least_rate_paise: 20000 }, { employee_id: "emp-2", least_rate_paise: 14424 }] }) });
  stub.route({ method: "PUT", re: PUT, reply: () => ok({ saved: 1, employees_touched: 1 }) });
  await page.goto(`${env.base}/payroll/attendance/`, { waitUntil: "networkidle" });
  await page.getByRole("tab", { name: "One-time Earnings" }).click();
  await page.getByLabel("Client").selectOption(CLIENT_ID);
}

export const scenarios = [
  {
    id: "overtime-goes-as-hours-at-a-rate",
    title: "Payroll > Attendance: overtime goes as the hours and the rate, a row with no hours is left out, and a blank rate is the server's least one",
    async run(env) {
      const { page, stub } = env;
      await open(env, []);
      await page.getByRole("button", { name: "Overtime for everybody" }).click();
      const hours = page.getByLabel("Hours of overtime");
      await until(async () => (await hours.count()) === 2, "a row for each of the two");
      await page.getByText("over 26 days of 8 hours").waitFor();
      await hours.nth(0).fill("12.5");
      await until(async () => (await page.getByLabel("Rate for an hour (₹)").nth(0).getAttribute("placeholder")) === "200.00", "the least rate in the box");
      assert.equal(await page.getByLabel("Amount (₹)").nth(0).isDisabled(), true, "an amount could be typed beside the hours");
      await page.getByRole("button", { name: "Save", exact: false }).last().click();
      await until(async () => sent(stub).length === 1, "the save");
      assert.deepEqual(sent(stub)[0].rows, [{ employee_id: "emp-1", kind: "overtime", label: null, quantity: 12.5, rate_paise: 20000, pf_wages: false, esi_wages: false, taxable: true, payment_interval_months: null }]);
      assert.deepEqual(sent(stub)[0].cleared_employee_ids, []);
    },
  },
  {
    id: "a-payment-taken-away-is-said-to-the-server",
    title: "Payroll > Attendance: somebody whose last payment is taken off the screen is named to the server, so it goes",
    async run(env) {
      const { page, stub } = env;
      await open(env, [{ id: "r1", employee_id: "emp-2", kind: "bonus", label: "Diwali", amount_paise: 500000, quantity: null, rate_paise: null, pf_wages: false, esi_wages: false, taxable: true,
        payment_interval_months: null, divergence: null }]);
      await page.getByRole("button", { name: "Remove earning" }).click();
      await page.getByRole("button", { name: "Save", exact: false }).last().click();
      await until(async () => sent(stub).length === 1, "the save");
      assert.deepEqual([sent(stub)[0].rows, sent(stub)[0].cleared_employee_ids], [[], ["emp-2"]]);
    },
  },
];
