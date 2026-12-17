/**
 * A FEE IS BILLED UNDER THE SERVICE CODE A PARTNER CHOSE (POST-A-606), driven in a browser.
 *
 * Against a stubbed server, in Chromium, as a Partner:
 *
 *   1. Billing Schedules shows each schedule's code with the description the server gives it; a schedule made before codes
 *      were carried says, in the server's sentence, that it makes no draft until a code is chosen, offers no "Generate draft",
 *      and is given a code in its row, which sends exactly that code;
 *   2. the Monthly Retainer Tracker marks a retainer with no code, offers it no "Generate draft invoice", and its Edit dialog
 *      starts at "Choose a code", refuses to save without one in words, and sends the one chosen.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "practice-sac";

const NEEDS = "This billing schedule has no service code (SAC) yet, so no draft invoice is made from it. A Partner chooses the code for "
  + "the kind of service it bills; the product does not choose one.";

function serve(env, schedules) {
  const { stub } = env;
  stub.route({ method: "GET", re: /\/api\/practice\/?$/, reply: () => ok({ internal_client_id: "c-practice" }) });
  stub.route({ method: "GET", re: /\/api\/billing\/sac-options$/, reply: () => ok({ needs_a_code: NEEDS, options: [
    { code: "998222", description: "Accounting and bookkeeping services" },
    { code: "998239", description: "Other tax consultancy and preparation services" }] }) });
  stub.route({ method: "GET", re: /\/api\/billing\/schedules(\?.*)?$/, reply: () => ok(schedules) });
  stub.route({ method: "GET", re: /\/api\/billing\/service-options$/, reply: () => ok({ internal_client_id: "c-practice",
    services: [{ id: "svc-1", name: "Professional fees", hsn_sac: null, default_rate_paise: null, gst_rate_bps: 1800 }] }) });
  stub.route({ method: "PATCH", re: /\/api\/billing\/schedules\/bs-\d$/, reply: () => ok({ id: "bs-2" }) });
}

const schedule = (id, over = {}) => ({ id, firm_id: "f1", client_id: over.client_id, arrangement: "retainer", cadence: "monthly",
  amount_paise: 1500000, gst_rate: 18, next_run_date: "2026-12-01", is_active: true, service_id: "svc-1", sac_code: null, ...over });

export const scenarios = [
  {
    id: "a-schedule-shows-its-code-and-one-with-none-is-given-one",
    title: "Billing Schedules: a code with its description; a schedule with none says so, makes no draft, and is given the code chosen",
    async run(env) {
      const { page, stub } = env;
      serve(env, [schedule("bs-1", { client_id: env.clientId, sac_code: "998222" }), schedule("bs-2", { client_id: env.clientId })]);
      await page.goto(`${env.base}/practice/billing/`, { waitUntil: "networkidle" });
      const notice = page.locator("#needs-a-code");
      await notice.waitFor();
      assert.match(await notice.innerText(), /no service code \(SAC\) yet, so no draft invoice is made from it/);
      const rows = page.locator("tbody tr");
      await until(async () => (await rows.count()) === 2, "the two schedules");
      assert.match(await rows.nth(0).innerText(), /998222 · Accounting and bookkeeping services/);
      assert.equal(await rows.nth(0).getByRole("button", { name: "Generate draft" }).isDisabled(), false);
      assert.equal(await rows.nth(1).getByRole("button", { name: "Generate draft" }).isDisabled(), true, "a schedule with no code offers a draft");
      const box = rows.nth(1).getByLabel(/Service code for/);
      assert.equal(await box.inputValue(), "");
      assert.equal(await rows.nth(1).getByRole("button", { name: "Save code" }).isDisabled(), true);
      await box.selectOption("998239");
      await rows.nth(1).getByRole("button", { name: "Save code" }).click();
      await until(async () => stub.writesTo(/\/api\/billing\/schedules\/bs-2$/, "PATCH").length === 1, "the code's save");
      assert.deepEqual(JSON.parse(stub.writesTo(/\/api\/billing\/schedules\/bs-2$/, "PATCH")[0].body), { sac_code: "998239" });
      await page.getByText("Service code saved: 998239 · Other tax consultancy and preparation services.").waitFor();
    },
  },
  {
    id: "a-retainer-with-no-code-says-so-and-its-edit-asks-for-one",
    title: "Monthly Retainer Tracker: a retainer with no code is marked and makes no draft; Edit starts at Choose a code, refuses without one, sends the one chosen",
    async run(env) {
      const { page, stub } = env;
      serve(env, [schedule("bs-2", { client_id: env.clientId })]);
      await page.goto(`${env.base}/accounting/retainer/`, { waitUntil: "networkidle" });
      await page.locator("#retainer-needs-a-code").waitFor();
      const row = page.locator("tbody tr").first();
      await until(async () => /Service code not chosen/.test(await row.innerText()), "the row's mark");
      assert.equal(await row.getByRole("button", { name: "Generate draft invoice" }).isDisabled(), true);
      await row.getByRole("button", { name: /Edit retainer/ }).click();
      const dialog = page.getByRole("dialog");
      const box = dialog.locator("#retainer-sac");
      assert.equal(await box.inputValue(), "");
      await dialog.getByRole("button", { name: "Save Retainer" }).click();
      await dialog.getByText("Choose the service code (SAC) for the kind of service this retainer bills.").waitFor();
      assert.equal(stub.writesTo(/\/api\/billing\/schedules/, "PATCH").length, 0, "a retainer was saved with no code");
      await box.selectOption("998222");
      await dialog.getByRole("button", { name: "Save Retainer" }).click();
      await until(async () => stub.writesTo(/\/api\/billing\/schedules\/bs-2$/, "PATCH").length === 1, "the retainer's save");
      assert.equal(JSON.parse(stub.writesTo(/\/api\/billing\/schedules\/bs-2$/, "PATCH")[0].body).sac_code, "998222");
    },
  },
];
