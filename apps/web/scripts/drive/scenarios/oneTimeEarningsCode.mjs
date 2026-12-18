/**
 * ONE-TIME EARNINGS ASK THE SERVER FOR THE MONTH ON SCREEN (POST-A-751). Payroll > Attendance > One-time Earnings: the card says
 * that for a month from 21 Nov 2025 PF and ESI wages both follow section 2(88) of the Code on Social Security, and choosing a kind
 * of payment asks the server for its proposal WITH the month shown, so the server can answer under the Code or under the Acts it
 * replaced. The three boxes then show the server's answer. The rule is the server's; the screen only sends the month.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { until } from "../kit.mjs";

export const group = "one-time-earnings";

export const scenarios = [
  {
    id: "one-time-earnings-send-the-month-and-say-the-code",
    title: "choosing a kind of one-time payment asks for the month's proposal, and the card says the Code decides from 21 Nov 2025",
    async run(env) {
      const { page, stub } = env;
      const asked = [];
      page.on("request", (r) => { if (/one-time-earnings\/defaults/.test(r.url())) asked.push(r.url()); });
      stub.route({ method: "GET", re: /payroll\/attendance-board/, reply: (req, body, url) => ok({
        month: url.searchParams.get("month"), practice_client_id: null,
        employees: [{ id: "emp-1", name: "Ravi Kumar", designation: "Accountant", client_id: CLIENT_ID }],
        attendance: [],
      }) });
      stub.route({ method: "GET", re: /payroll\/one-time-earnings\?/, reply: () => ok({ locked: false, payroll_enabled: true, rows: [] }) });
      stub.route({ method: "GET", re: /payroll\/one-time-earnings\/defaults/, reply: () => ok({
        kind: "incentive", payment_interval_months: null, month: null, pf_wages: true, esi_wages: true, taxable: true,
        reason: "s.2(88) of the Code on Social Security counts all remuneration unless an exclusion names it.",
      }) });
      await page.goto(`${env.base}/payroll/attendance/`, { waitUntil: "networkidle" });
      await page.getByRole("tab", { name: "One-time Earnings" }).click();
      const card = page.getByText(/both follow section 2\(88\) of the Code on Social Security/);
      await until(async () => (await card.count()) === 1, "the card's sentence about the Code");
      await page.getByLabel("Client").selectOption(CLIENT_ID);
      await page.getByRole("button", { name: /Add earning/ }).click();
      const kind = page.getByLabel("Kind of payment").first();
      await until(async () => (await kind.count()) === 1, "the new row");
      await kind.selectOption("incentive");
      await until(async () => asked.length >= 1, "the proposal request");
      assert.match(asked.at(-1), /kind=incentive/);
      assert.match(asked.at(-1), /[?&]month=\d{4}-\d{2}(&|$)/, `the request carries the month on screen: ${asked.at(-1)}`);
      await until(async () => (await page.getByLabel("Counts as PF wages").first().isChecked())
        && (await page.getByLabel("Counts as ESI wages").first().isChecked()), "the server's answer in the boxes");
    },
  },
];
