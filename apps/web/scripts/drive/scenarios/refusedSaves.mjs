/**
 * Group: the screens the walk never opened press their save under a refusal, and say the server's sentence (POST-A-669).
 *
 * POST-A-650 made each date editor press its save under a refusal (`refuseNextWrite`) and fail unless the screen said the server's
 * sentence, which found fifteen screens that dropped it. That step runs only where the walk already types a form; a count of the
 * screens whose own file draws a save button against the addresses the walk opens left these unopened. Each scenario here opens
 * one, fills what its save needs, has the stand-in server refuse that one write in a sentence of its own, presses the button and
 * requires the sentence on the screen. A refusal said in other words, or nothing, fails the night.
 *
 * Two of the screens the count named have no save of their own and are not here: Health > Override Controls is a page of
 * directions to each client's Health tab (whose overrides the walk already refuses), and the sign-in, sign-up and password pages
 * talk to the sign-in service, whose refusals are its own and are driven in `refusedSignIns.mjs` beside this file.
 */
import assert from "node:assert/strict";
import { DRIVE_REFUSAL } from "./dates.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { ok } from "../stub.mjs";

export const group = "refused-saves";

/** Press `press` with the next write to `write` refused, and require the sentence on screen within four seconds. */
async function refusedAt(env, write, press, { said = DRIVE_REFUSAL, what }) {
  const { page, stub } = env;
  stub.forgetWrites();
  stub.refuseNextWrite(write, said);
  await press.click();
  await page.getByText(said).first().waitFor({ timeout: 4000 }).catch(() => {
    const sent = stub.allWrites().map((w) => `${w.method} ${w.path}`).join(", ") || "nothing";
    throw new Error(`${what}: the server refused the save in words ("${said}") and the screen said nothing (sent: ${sent})`);
  });
  await stub.quiet();
}

export const scenarios = [
  {
    id: "the-chart-of-accounts-says-a-refused-new-ledger",
    title: "Accounting > Account groups: Add a ledger, refused by the server, says the server's sentence in the dialog",
    async run(env) {
      const { page } = env;
      await page.goto(`${env.base}/accounting/account-groups/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /Add (a )?ledger/i }).first().click();
      await page.getByLabel("Ledger name").fill("Office Rent");
      await page.getByLabel("Code").fill("5105");
      await refusedAt(env, /api\/accounting\/accounts/, page.getByRole("dialog").getByRole("button", { name: "Add ledger", exact: true }),
        { what: "a new ledger" });
    },
  },
  {
    id: "the-practices-billing-says-a-refused-schedule",
    title: "Practice > Billing: a new fee schedule, refused by the server, says the server's sentence",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /api\/practice\/?$/, reply: () => ok({ internal_client_id: CLIENT_ID }) });
      // The fee is billed as one of the practice's own services: the catalogue answers one.
      stub.route({ method: "GET", re: /services|catalogue|products/, reply: () => ok([{ id: "svc-1", name: "Bookkeeping retainer", item_type: "service",
        sac_code: "998222", gst_rate_bps: 1800, unit: "NOS", rate_paise: 25_000_00, is_active: true }]) });
      // The code is the Partner's choice from the server's list (POST-A-606).
      stub.route({ method: "GET", re: /billing\/sac-options$/, reply: () => ok({
        options: [{ code: "998222", description: "Accounting and bookkeeping services" }],
        needs_a_code: "This billing schedule has no service code (SAC) yet, so no draft invoice is made from it." }) });
      await page.goto(`${env.base}/practice/billing/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /New schedule|Add schedule|New/i }).first().click();
      await page.getByLabel("Client").first().click();
      await page.locator("[role=listbox] [role=option]").first().click();
      await page.getByLabel("Product/Service").first().click();
      await page.locator("[role=listbox] [role=option]", { hasText: "Bookkeeping retainer" }).first().click();
      await page.getByLabel("Fee (₹)").fill("25000");
      await page.getByLabel("Service code (SAC)").selectOption("998222");
      await refusedAt(env, /api\/billing\/schedules/, page.getByRole("button", { name: "Create", exact: true }),
        { what: "a fee schedule" });
    },
  },
  {
    id: "the-ratio-note-says-a-refused-explanation",
    title: "A client's Ratios report: an explanation of a ratio that moved, refused by the server, says the server's sentence",
    async run(env) {
      const { page, stub } = env;
      // One ratio moved by more than a quarter (Schedule III clause (Q)) and has no explanation yet.
      stub.route({ method: "GET", re: /schedule-iii\/ratios\?/, reply: () => ok({
        fy: "2025-26", preceding_fy: "2024-25", period: { start: "2025-04-01", end: "2026-03-31" }, statute: "Schedule III, Division I",
        variance_threshold_bps: 2500, has_prior_year: true, moved_count: 1, needs_explanation_count: 1, current_period_label: null, gaps: [],
        ratios: [{ key: "current_ratio", clause: "(a)", label: "Current ratio", unit: "times", numerator: null, denominator: null,
          value_bps: 25000, prior_value_bps: 15000, variance_bps: 6667, needs_explanation: true, unavailable_reason: null, explanation: null }],
      }) });
      await page.goto(env.at("/reports/ratios/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Explain this movement" }).first().click();
      await page.getByLabel("Explanation for Current ratio").fill("Debt was repaid from the year's surplus.");
      const save = page.getByLabel("Explanation for Current ratio").locator("xpath=following-sibling::button[1]");
      await refusedAt(env, /schedule-iii\/ratios\/explanation/, save, { what: "a ratio's explanation" });
    },
  },
  {
    id: "form-26as-says-a-refused-upload",
    title: "A client's Form 26AS tab: pasted 26AS text, refused by the server, says the server's sentence",
    async run(env) {
      const { page } = env;
      await page.goto(env.at("/tax/26as/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /Upload 26AS Text/ }).first().click();
      await page.getByLabel("Form 26AS text").fill("Sr. No.\tName of Deductor\tTAN of Deductor\tTotal Amount Paid / Credited\n1\tABC LTD\tMUMA12345B\t100000");
      await refusedAt(env, /api\/form-26as\/uploads/, page.getByRole("button", { name: /^(Upload|Save|Parse)/ }).last(),
        { what: "a 26AS upload" });
    },
  },
  {
    id: "email-templates-say-a-refused-save",
    title: "Settings > Email templates: an edited template, refused by the server, says the server's sentence",
    async run(env) {
      const { page } = env;
      await page.goto(`${env.base}/settings/email-templates/`, { waitUntil: "networkidle" });
      await page.getByLabel("Subject").fill("Your invoice from us");
      await page.getByLabel("Email body").fill("Please find the invoice attached.");
      await refusedAt(env, /settings\/email-templates/, page.getByRole("button", { name: "Save Template" }),
        { what: "an email template" });
    },
  },
  {
    id: "scheduled-reports-say-a-refused-schedule",
    title: "Settings > Scheduled reports: a new schedule, refused by the server, says the server's sentence",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /scheduled-reports\/schedules$/, reply: () => ok({ schedules: [] }) });
      stub.route({ method: "GET", re: /scheduled-reports\/kinds$/, reply: () => ok({
        kinds: [{ id: "trial_balance", label: "Trial balance", shape: "position", available: true, reason: null }],
        frequencies: ["monthly"], min_day: 1, max_day: 28, max_recipients: 5,
        how_it_works: "A schedule prepares the report on its day; you check it and send it.", mail: { enabled: true, sentence: null },
      }) });
      stub.route({ method: "GET", re: /scheduled-reports\/recipients/, reply: () => ok({
        recipients: [{ address: "owner@acme.example", source: "client", kind: "client", name: "Acme Traders" }], max_recipients: 5,
      }) });
      await page.goto(`${env.base}/settings/scheduled-reports/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "New Schedule" }).click();
      await page.getByRole("dialog").getByLabel("Client").first().click();
      await page.locator("[role=listbox] [role=option]").first().click();
      await page.getByRole("checkbox").first().check();
      await refusedAt(env, /scheduled-reports\/schedules/, page.getByRole("button", { name: "Create Schedule" }),
        { what: "a report schedule" });
    },
  },
  {
    id: "form-3cd-says-a-refused-save",
    title: "Income tax > Tax audit > Form 3CD: the clauses typed by hand, refused by the server, say the server's sentence",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /income-tax\/form-3cd\?/, reply: () => ok({
        financial_year: "2025-26", client_id: CLIENT_ID, derived_count: 0, manual_count: 1, checklist_status: "draft",
        clauses: [{ code: "4", heading: "Whether the assessee is liable to pay indirect tax", derived: false, value: null,
          note: "The CA's own answer." }],
      }) });
      await page.goto(`${env.base}/income-tax/tax-audit/form-3cd/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
      await page.getByLabel("The CA's own answer for clause 4").fill("Yes: GST, registration 27AAACA1234A1Z5.");
      await refusedAt(env, /income-tax\/form-3cd\?/, page.getByRole("button", { name: "Save recorded clauses" }),
        { what: "Form 3CD's typed clauses" });
    },
  },
  {
    id: "the-deductions-planner-says-a-refused-save",
    title: "Income tax > Deductions: Save for Client, refused by the server, says the server's sentence",
    async run(env) {
      const { page } = env;
      await page.goto(`${env.base}/income-tax/deductions/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
      await refusedAt(env, /api\/(income-tax|itr|tax-planning)/, page.getByRole("button", { name: "Save for Client" }),
        { what: "a tax plan" });
      // Said as a refusal, not in the "saved" green it was drawn in until POST-A-669.
      const said = page.getByText(DRIVE_REFUSAL).first();
      assert.equal(await said.getAttribute("role"), "alert", "the refusal is not announced as one");
      assert.doesNotMatch(await said.getAttribute("class") ?? "", /state-ready/, "a refused save is drawn in the saved colour");
    },
  },
  {
    // The firm's Supplier Master until POST-A-678 (11-12-2026) merged it into a client's Purchases, Vendors.
    id: "the-supplier-master-says-a-refused-new-supplier",
    title: "Purchases > Vendors: a new supplier, refused by the server, says the server's sentence",
    async run(env) {
      const { page } = env;
      await page.goto(env.at("/purchases/?tab=vendors"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Add Vendor" }).first().click();
      await page.getByLabel("Name", { exact: true }).fill("ABC Contractors Pvt Ltd");
      // The form's own Add Vendor, not the toolbar's or the empty state's.
      const form = page.locator("div.bg-white.rounded-xl.border").filter({ has: page.getByRole("heading", { name: "New Vendor" }) });
      await refusedAt(env, /api\/vendors/, form.getByRole("button", { name: "Add Vendor", exact: true }), { what: "a new supplier" });
    },
  },
  {
    id: "the-ais-screen-says-a-refused-upload",
    title: "Income tax > AIS: an AIS file, refused by the server, says the server's sentence",
    async run(env) {
      const { page } = env;
      await page.goto(`${env.base}/income-tax/ais/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
      env.stub.forgetWrites();
      env.stub.refuseNextWrite(/api\/ais\/uploads/, DRIVE_REFUSAL);
      await page.getByLabel("AIS JSON file to upload").setInputFiles({ name: "ais.json", mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify({ TaxpayerInfo: { pan: "AAACA1234A" }, records: [] })) });
      await page.getByText(DRIVE_REFUSAL).first().waitFor({ timeout: 4000 }).catch(() => {
        throw new Error(`an AIS upload: the server refused it in words ("${DRIVE_REFUSAL}") and the screen said nothing`);
      });
      await env.stub.quiet();
    },
  },
  {
    id: "the-tally-migration-says-a-refused-job",
    title: "Migration: a new Tally migration job, refused by the server, says the server's sentence",
    async run(env) {
      const { page } = env;
      await page.goto(`${env.base}/migration/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "New Import" }).first().click();
      await page.getByLabel("Job Name").fill("Acme FY 2025-26 masters");
      await page.getByLabel("Source File Name").fill("Master.xml");
      await refusedAt(env, /tally-migration\/jobs$/, page.getByRole("button", { name: /Create Job/ }), { what: "a migration job" });
    },
  },
  {
    id: "the-attendance-sheet-says-a-refused-save",
    title: "Payroll > Attendance: a month's attendance, refused by the server, says the server's sentence",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /payroll\/attendance-board/, reply: (req, body, url) => ok({
        month: url.searchParams.get("month"), practice_client_id: null,
        employees: [{ id: "emp-1", name: "Ravi Kumar", designation: "Accountant", client_id: CLIENT_ID }],
        attendance: [],
      }) });
      await page.goto(`${env.base}/payroll/attendance/`, { waitUntil: "networkidle" });
      const present = page.getByLabel(/Present.* — Ravi Kumar/).first();
      await present.fill("20");
      await present.blur();
      await refusedAt(env, /payroll\/attendance$/, page.getByRole("button", { name: /Save Attendance|Save/ }).first(),
        { what: "a month's attendance" });
    },
  },
  {
    id: "the-platform-page-says-a-refused-action",
    title: "Platform administration: reactivating a suspended firm, refused by the server, says the server's sentence",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /platform\/me$/, reply: () => ok({ is_platform_admin: true }) });
      stub.route({ method: "GET", re: /platform\/stats$/, reply: () => ok({ total_firms: 1, active_firms: 0, suspended_firms: 1, total_users: 2,
        total_clients: 3 }) });
      stub.route({ method: "GET", re: /platform\/firms$/, reply: () => ok([{ id: "firm-9", name: "Kapoor & Co", created_at: "2026-11-01T05:00:00Z",
        users: 2, clients: 3, status: "suspended" }]) });
      stub.route({ method: "GET", re: /platform\/purge-requests/, reply: () => ok({ waiting: [], ended: [] }) });
      await page.goto(`${env.base}/platform/`, { waitUntil: "networkidle" });
      await refusedAt(env, /platform\/firms\/firm-9\/unsuspend$/, page.getByRole("button", { name: /Unsuspend/ }).first(),
        { what: "a firm's reactivation" });
    },
  },
];
