/**
 * Group: the email that says a payslip is ready (POST-B-158).
 *
 *   1. Payroll > Release: a released run says who was emailed, who was not and why, in the server's words; Send goes once and the answer
 *      it returns is what is drawn; a draft run offers no such button;
 *   2. with the practice's mail switched off the reason is shown and nothing can be sent;
 *   3. the employee portal's Profile: the employee switches their own email off, the request names nobody, and the page says it is off.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { until } from "../kit.mjs";

export const group = "payslip-emails";

const RUNS = [
  { id: "run-1", month: "2026-09", status: "finalized", total_gross_paise: 9000000, total_net_paise: 8200000, headcount: 4 },
  { id: "run-2", month: "2026-10", status: "draft", total_gross_paise: 9000000, total_net_paise: 8200000, headcount: 4 },
];
const NOTE = "Emailed means the message was handed over for sending. One that cannot be delivered comes back here as not sent.";
const row = (n, name, state, said) => ({ slip_id: `s-${n}`, employee_id: `e-${n}`, name, employee_code: `E0${n}`, state, said });
const REST = [row(3, "Chitra Nair", "opted_out", "Chose not to be emailed."),
  row(4, "Dev Shah", "not_on_portal", "Not on the employee portal, so there is nothing for a link to open. Invite them from the employee's record.")];
const BEFORE = { mail_on: true, released_on: "2026-10-01", can_send: true, why_not: null, to_send: 1, note: NOTE,
  rows: [row(1, "Asha Rao", "emailed", "Emailed."), row(2, "Balu Iyer", "failed", "The email did not go. It can be sent again."), ...REST] };
const AFTER = { ...BEFORE, can_send: false, to_send: 0, why_not: "There is nobody left to email for this payroll run.",
  rows: [row(1, "Asha Rao", "emailed", "Emailed."), row(2, "Balu Iyer", "emailed", "Emailed."), ...REST] };

const partner = (stub) => stub.route({ method: "GET", re: /identity\/permissions$/,
  reply: () => ok({ role: "Partner", permissions: { payroll: ["read", "write", "approve", "finalize"] } }) });
const runs = (stub) => stub.route({ method: "GET", re: /payroll\/runs\?/, reply: () => ok(RUNS) });

export const scenarios = [
  {
    id: "who-was-told-and-the-retry",
    title: "Release: a released run lists who was emailed and why the others were not; Send goes once and its answer is drawn",
    async run(env) {
      const { page, stub } = env;
      partner(stub); runs(stub);
      let sends = 0;
      stub.route({ method: "GET", re: /runs\/run-1\/payslip-emails$/, reply: () => ok(BEFORE) });
      stub.route({ method: "POST", re: /runs\/run-1\/payslip-emails$/, reply: () => { sends++; return ok(AFTER); } });
      await page.goto(env.at("/payroll/?tab=release"), { waitUntil: "networkidle" });
      const open = page.getByRole("button", { name: "Payslip emails", exact: true });
      await open.waitFor();
      assert.equal(await open.count(), 1, "a draft run offered payslip emails");
      await open.click();
      const dialog = page.getByRole("dialog");
      await dialog.getByText("The email did not go. It can be sent again.").waitFor();
      const text = (await dialog.innerText()).replace(/\s+/g, " ");
      for (const said of ["Released on 01 Oct 2026.", "Asha Rao (E01)", "Chose not to be emailed.", "Not on the employee portal", NOTE]) {
        assert.ok(text.includes(said), `not shown: ${said}`);
      }
      const send = dialog.getByRole("button", { name: "Email 1 employee" });
      await send.click();
      await dialog.getByText("There is nobody left to email for this payroll run.").waitFor();
      assert.equal(sends, 1);
      assert.equal(await dialog.getByRole("button", { name: /^Email / }).count(), 0, "Send stayed after nobody was left");
    },
  },
  {
    id: "the-mail-is-switched-off",
    title: "Release: with the practice's mail off the reason is said and there is no Send",
    async run(env) {
      const { page, stub } = env;
      partner(stub); runs(stub);
      const why = "Email notices are switched off for this deployment, so no employee has been emailed.";
      stub.route({ method: "GET", re: /runs\/run-1\/payslip-emails$/, reply: () => ok({ ...BEFORE, mail_on: false, can_send: false, why_not: why }) });
      await page.goto(env.at("/payroll/?tab=release"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Payslip emails", exact: true }).click();
      await page.getByRole("dialog").getByText(why).waitFor();
      assert.equal(await page.getByRole("dialog").getByRole("button", { name: /^Email / }).count(), 0);
    },
  },
  {
    id: "the-employees-own-switch",
    title: "Employee portal > Profile: the email is switched off by the employee, naming nobody, and the page says it is off",
    async run(env) {
      const { page, stub } = env;
      const puts = [];
      stub.route({ method: "GET", re: /api\/portal\/employee\/access$/, reply: () => ok({ enabled: true }) });
      stub.route({ method: "GET", re: /api\/portal\/employee\/me$/, reply: () => ok({ employee: { id: "e-1", name: "Asha Rao", designation: "Accountant",
        department: null, pan: null, bank_account_no: null, bank_name: null, bank_ifsc: null },
        payslip_email: { enabled: true, chosen: false, address: "asha@work.example", mail_on: false } }) });
      stub.route({ method: "GET", re: /api\/portal\/employee\/payslips$/, reply: () => ok({ payslips: [], runs: [] }) });
      stub.route({ method: "PUT", re: /api\/portal\/employee\/payslip-email$/, reply: (_req, raw) => {
        puts.push(JSON.parse(raw));
        return ok({ enabled: false, chosen: true, address: "asha@work.example", mail_on: false });
      } });
      await page.goto(`${env.base}/portal/employee/`, { waitUntil: "networkidle" });
      const drawer = page.locator("[data-portal-menu-button]");
      if (await drawer.isVisible()) await drawer.click();
      await page.locator("#portal-menu, nav").getByRole("button", { name: "Profile", exact: true }).first().click();
      await page.getByText("On, sent to asha@work.example.").waitFor();
      await page.getByText("These emails are not being sent at the moment.").waitFor();
      await page.getByRole("button", { name: "Switch off" }).click();
      await until(async () => (await page.locator("body").innerText()).includes("Off. You are not emailed when a payslip is ready."), "the page to say it is off");
      assert.deepEqual(puts, [{ enabled: false }]);
      await page.getByRole("button", { name: "Switch on" }).waitFor();
    },
  },
];
