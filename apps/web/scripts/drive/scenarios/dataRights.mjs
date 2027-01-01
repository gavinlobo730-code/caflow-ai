/**
 * WHAT A FIRM PUBLISHES ABOUT A PERSON'S DATA RIGHTS, AND A REQUEST MADE ON A PORTAL (POST-B-261; DPDP Rules 2025, rules 9 and 14),
 * driven in a browser against a stubbed server.
 *
 *   1. Settings > Data protection: with nothing published the page says so; a grievance period over ninety days is refused in words
 *      before anything is sent; a period of thirty is sent once, with the firm's own words, and the page says it is published.
 *   2. The client portal's Your data: the firm's words are shown, and a grievance is sent once, for the company being looked at, with
 *      what the person typed; the page says when it was sent and the day the firm is to answer by.
 *   3. The employee portal's Your data: the server's sentence that nothing is published is shown, with who receives a request, and a
 *      correction is sent once, to the employee's own address on the server, naming nobody (POST-A-760).
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "data-rights";

const NOTES = {
  in_force_from: "2027-05-13", in_force: false, max_grievance_days: 90,
  in_force_note: "Rules 9 and 14 of the DPDP Rules 2025 apply from 13 May 2027 (rule 1(4)).",
  periods_note: "The Rules set a period for a grievance only.",
  employee_portal_note: "A request made on the employee portal is recorded here against the employer.",
  rule_9_note: "Rule 9 asks that every response mention the contact.",
};
const PUBLISHED = {
  published: true, in_force: false, in_force_from: "2027-05-13",
  request_means: "Write to privacy@mehta.example, or send a request below.", identifying_particulars: "The email you sign in with.",
  questions_contact: "R. Mehta, Partner, privacy@mehta.example", grievance_days: 30,
  sentence: "Your firm answers a grievance within 30 days of receiving it.",
};

/** Open a part of a portal page: through the drawer on a phone, where the side menu is folded behind its button. */
async function openPart(page, name) {
  const drawer = page.locator("[data-portal-menu-button]");
  if (await drawer.isVisible()) await drawer.click();
  await page.locator("#portal-menu, nav").getByRole("button", { name, exact: true }).first().click();
}

export const scenarios = [
  {
    id: "data-rights-the-firm-publishes-its-notice-and-ninety-days-is-the-limit",
    title: "Settings > Data protection: nothing published is said; a period over ninety days is refused in words; thirty is sent once and published",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      stub.route({ method: "GET", re: /api\/data-protection\/notice$/, reply: () => ok({ notice: null, ...NOTES }) });
      stub.route({ method: "PUT", re: /api\/data-protection\/notice$/, reply: (_req, raw) => {
        const body = JSON.parse(raw);
        sent.push(body);
        return ok({ notice: { firm_id: "f-1", updated_at: null, ...body }, ...NOTES });
      } });
      stub.route({ method: "GET", re: /api\/data-protection\/requests\?/, reply: () => ok({ rows: [], total: 0, returned: 0, offset: 0, limit: 50 }) });
      stub.route({ method: "GET", re: /api\/data-protection\/breaches\?/, reply: () => ok({ rows: [], total: 0, returned: 0, offset: 0, limit: 50 }) });
      await page.goto(`${env.base}/settings/data-protection/`, { waitUntil: "networkidle" });
      await page.getByText("Nothing is published yet").waitFor();
      assert.match(await page.locator("body").innerText(), /Rules 9 and 14 of the DPDP Rules 2025 apply from 13 May 2027/);
      await page.getByLabel(/How a person makes a request/).fill("Write to privacy@mehta.example.");
      await page.getByLabel(/Who answers questions about the processing/).fill("R. Mehta, privacy@mehta.example");
      const days = page.getByLabel(/Days within which a grievance is answered/);
      await days.fill("91");
      await page.getByRole("button", { name: "Publish on the portals" }).click();
      await page.getByText("a whole number of days from 1 to 90").waitFor();
      assert.equal(sent.length, 0, "a period over ninety days was sent");
      await days.fill("30");
      await page.getByRole("button", { name: "Publish on the portals" }).click();
      await page.getByText("Published. The client and employee portals show it.").waitFor();
      assert.equal(sent.length, 1, "the notice was sent more than once, or not at all");
      assert.deepEqual(sent[0], { request_means: "Write to privacy@mehta.example.", identifying_particulars: null,
                                  questions_contact: "R. Mehta, privacy@mehta.example", grievance_days: 30 });
    },
  },
  {
    id: "data-rights-a-client-sends-a-grievance-for-the-company-it-is-looking-at",
    title: "Client portal > Your data: the firm's words are shown; a grievance is sent once for this company and the answer-by day is said",
    async run(env) {
      const { page, stub } = env;
      const posts = [];
      stub.route({ method: "GET", re: /api\/portal\/memberships$/, reply: () => ok({ memberships: [{ client_id: CLIENT_ID, name: "Acme Traders" }] }) });
      stub.route({ method: "GET", re: /api\/portal\/dashboard$/, reply: () => ok({ client_id: CLIENT_ID, contact: { email: null, name: "Meena" },
        sections: [{ key: "data", label: "Your data", available: true, note: null }] }) });
      stub.route({ method: "GET", re: /api\/portal\/dues$/, reply: () => ok({ dues: [], total_outstanding_paise: 0, overdue_paise: 0, overdue_count: 0, available: true }) });
      stub.route({ method: "GET", re: /api\/portal\/data-rights$/, reply: () => ok(PUBLISHED) });
      stub.route({ method: "POST", re: /api\/portal\/data-rights\/requests$/, reply: (req, raw) => {
        posts.push({ body: JSON.parse(raw), client: req.headers["x-portal-client-id"] });
        return ok({ id: "q-1", kind: "grievance", received_on: "2027-06-01", respond_by: "2027-07-01", status: "open" });
      } });
      await page.goto(`${env.base}/portal/dashboard/`, { waitUntil: "networkidle" });
      await openPart(page, "Your data");
      await page.getByText("Write to privacy@mehta.example, or send a request below.").waitFor();
      const text = await page.locator("body").innerText();
      assert.match(text, /R\. Mehta, Partner, privacy@mehta\.example/);
      assert.match(text, /Your firm answers a grievance within 30 days of receiving it\./);
      await page.getByLabel("What you are asking for").selectOption("grievance");
      await page.getByLabel("Tell your firm what it is about").fill("My address on the ledger is wrong.");
      await page.getByRole("button", { name: "Send the request" }).click();
      await until(async () => /Your request was sent on 01 Jun 2027\. Your firm is to answer it by 01 Jul 2027\./.test(
        (await page.locator("body").innerText()).replace(/\s+/g, " ")), "the confirmation with the answer-by day");
      assert.equal(posts.length, 1, "the request was sent more than once, or not at all");
      assert.deepEqual(posts[0], { body: { kind: "grievance", about: "My address on the ledger is wrong." }, client: CLIENT_ID });
    },
  },
  {
    id: "data-rights-an-employee-sends-a-request-about-their-own-data",
    title: "Employee portal > Your data: the unpublished sentence and who receives a request are shown; a correction is sent once, naming nobody",
    async run(env) {
      const { page, stub } = env;
      const posts = [];
      stub.route({ method: "GET", re: /api\/portal\/employee\/access$/, reply: () => ok({ enabled: true }) });
      stub.route({ method: "GET", re: /api\/portal\/employee\/me$/, reply: () => ok({ employee: { id: "e-1", name: "Asha Rao", designation: "Accountant",
        department: null, pan: null, bank_account_no: null, bank_name: null, bank_ifsc: null } }) });
      stub.route({ method: "GET", re: /api\/portal\/employee\/payslips$/, reply: () => ok({ payslips: [], runs: [] }) });
      stub.route({ method: "GET", re: /api\/portal\/employee\/data-rights$/, reply: () => ok({ published: false, in_force: false, in_force_from: "2027-05-13",
        sentence: "Your firm has not yet published how to ask about your data. You can still send a request below, and it reaches the firm's register.",
        goes_to: "Your request goes to the firm that runs your employer's payroll. It answers you at the email address you sign in with." }) });
      stub.route({ method: "POST", re: /api\/portal\/employee\/data-rights\/requests$/, reply: (_req, raw) => {
        posts.push(JSON.parse(raw));
        return ok({ id: "q-2", kind: "correction", received_on: "2027-06-01", respond_by: null, status: "open" });
      } });
      await page.goto(`${env.base}/portal/employee/`, { waitUntil: "networkidle" });
      await openPart(page, "Your data");
      await page.getByText("Your firm has not yet published how to ask about your data.").waitFor();
      await page.getByText("Your request goes to the firm that runs your employer's payroll.").waitFor();
      const send = page.getByRole("button", { name: "Send the request" });
      await send.click();
      await page.getByText("Choose what you are asking for.").waitFor();
      await page.getByLabel("What you are asking for").selectOption("correction");
      await send.click();
      await page.getByText("Tell your firm what you are asking for.").waitFor();
      assert.equal(posts.length, 0, "an empty request was sent");
      await page.getByLabel("Tell your firm what it is about").fill("My date of joining is wrong.");
      await send.click();
      await until(async () => /Your request was sent on 01 Jun 2027\./.test((await page.locator("body").innerText()).replace(/\s+/g, " ")),
        "the confirmation that the request was sent");
      assert.deepEqual(posts, [{ kind: "correction", about: "My date of joining is wrong." }], "the request named somebody, or was sent twice");
    },
  },
];
