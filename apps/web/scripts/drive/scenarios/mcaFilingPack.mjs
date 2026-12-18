/**
 * HOW AN ANNUAL MCA FORM IS FILED (POST-A-476). A client's Compliance > MCA > Annual Filings, an AOC-4 for FY 2025-26 not yet filed:
 * "How to file" opens, below the row, the pack the server sends for that form and year (asked by form and year only: the row already
 * shows the due date the AGM gives), with the fee and the penalties, who signs, the numbered steps each with its source, the
 * Registrar's windows and what no text read confirms; pressing it again closes the pack. A filed row offers no pack, and an
 * event-based form (ADT-1 here) offers none either, because the pack covers the annual forms only.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "mca-filing-pack";

const PACK = {
  form: "AOC-4", financial_year: "2025-26",
  what: "Form AOC-4 files the financial statements with the Registrar; consolidated financial statements, if any, go with Form AOC-4 CFS (rule 12(1) of the Companies (Accounts) Rules 2014).",
  period: "Due within thirty days of the date of the annual general meeting (section 137(1)).", due_date: null,
  due_date_basis: "no AGM date is recorded on the company, so no date is given",
  late_fee: "Late: the Registration Offices and Fees Rules 2014 (Table of Fees, I.D) add one hundred rupees for every day of delay beyond the period in section 137(1), on top of the normal fee.",
  penalty: "Apart from the fee, section 137(3) makes the company liable to a penalty of ten thousand rupees.",
  who: "The e-form is authenticated with a digital signature by an authorised signatory. Who must certify AOC-4 is not confirmed by a text read here: confirm it against the form.",
  steps: [
    { text: "Complete the e-form with the figures and documents it asks for.", source: "section 137(1)" },
    { text: "Record the filing here with the date and the reference the portal gives.", source: "this product" },
  ],
  payment: "The fee is paid by credit card, internet banking or at the counter of an authorised bank.",
  registrar: "After filing, the Registrar decides within thirty days.",
  not_confirmed: "The portal's own screens, where its reference number appears and how the fee is paid are not confirmed by any text read here, so they are not given as steps: follow the form's own instructions.",
  notes: ["Whether the financial statements must be filed in XBRL is decided by a Central Government notification of the classes of company (rule 12(2) of the Accounts Rules), which is not read here."],
  ca_review_required: true,
};

const FILINGS = [
  { id: "mf-1", client_id: CLIENT_ID, category: "annual", form_type: "AOC-4", financial_year: "2025-26", due_date: "2026-10-30", status: "not_started" },
  { id: "mf-2", client_id: CLIENT_ID, category: "annual", form_type: "MGT-7", financial_year: "2024-25", due_date: "2025-11-29", status: "filed" },
  { id: "mf-3", client_id: CLIENT_ID, category: "annual", form_type: "ADT-1", financial_year: "2025-26", due_date: "2026-10-15", status: "not_started" },
];

async function atAnnualFilings(env) {
  const { page, stub } = env;
  const asked = [];
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { mca: ["read", "write", "approve"] } }) });
  stub.route({ method: "GET", re: /mca-workspace\/directors\?client_id=/, reply: () => ok([]) });
  stub.route({ method: "GET", re: /mca-workspace\/filings\?client_id=/, reply: () => ok(FILINGS) });
  stub.route({ method: "GET", re: /mca-workspace\/annual-filing-pack\?/, reply: (req) => { asked.push(req.url); return ok(PACK); } });
  stub.setTable("mca_companies", []);
  await page.goto(`${env.base}/clients/${CLIENT_ID}/compliance/mca/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Annual Filings", exact: true }).click();
  await page.getByText("AOC-4", { exact: true }).first().waitFor();
  return asked;
}

export const scenarios = [
  {
    id: "mca-filing-pack-opens-below-its-row-and-closes",
    title: "How to file opens the server's pack for that form and year below the row, and closes it again",
    async run(env) {
      const { page } = env;
      const asked = await atAnnualFilings(env);
      const toggle = page.getByRole("button", { name: "How to file", exact: true });
      assert.equal(await toggle.count(), 1, "only the unfiled AOC-4 offers a pack (not the filed MGT-7, not the ADT-1)");
      await toggle.click();
      const panel = page.getByRole("region", { name: "How to file AOC-4" });
      await until(async () => (await panel.count()) === 1, "the pack panel");
      const text = (await panel.innerText()).replace(/\s+/g, " ");
      assert.match(text, /How to file AOC-4 for FY 2025-26/);
      assert.match(text, /one hundred rupees for every day of delay beyond the period in section 137\(1\)/);
      assert.match(text, /Who must certify AOC-4 is not confirmed/);
      assert.equal(await panel.locator("ol > li").count(), 2);
      assert.match(text, /not confirmed by any text read here/);
      assert.ok(asked.some((u) => /form=AOC-4/.test(u) && /financial_year=2025-26/.test(u)), asked.join(" "));
      assert.equal(await page.getByRole("button", { name: "Hide how to file", exact: true }).getAttribute("aria-expanded"), "true");
      await page.getByRole("button", { name: "Hide how to file", exact: true }).click();
      await until(async () => (await panel.count()) === 0, "the pack to close");
    },
  },
];
