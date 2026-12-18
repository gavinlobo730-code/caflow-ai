/**
 * GST RETURNS NEAR THE THREE-YEAR LIMIT (POST-B-095; CGST Act ss.37(5), 39(11), 44(2)), driven in a browser against a stubbed server.
 *
 *   1. Deadlines: the server's list is shown with each client, the return, its due date and last day (both last days where an
 *      extension is recorded), and the server's sentence; the heading says how many cannot be furnished on the portal any more, and
 *      the words "time-barred" appear nowhere.
 *   2. Deadlines: a list that cannot be read says so, and that this is not the same as no return being near the limit.
 *   3. A client's Compliance page asks for that client alone and draws no Client column.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "gst-filing-bar";

const BAR = /compliance\/obligations\/gst-filing-bar(\?|$)/;
const REPORT = {
  within_days: 90,
  source: "Sections 37(5), 39(11) and 44(2) of the CGST Act, inserted by the Finance Act 2023: a return cannot be furnished after three years from its due date.",
  extension_note: "An extension of the due date is recorded.",
  rows: [
    { obligation_id: "o-1", client_id: CLIENT_ID, client_name: "Acme Traders", obligation_type: "GSTR1", return_name: "GSTR-1",
      period_label: "GSTR-1 October 2023", period_start: "2023-10-01", due_date: "2023-11-11", last_day: "2026-11-11",
      last_day_if_extended: null, state: "past", days_left: -37, provision: "section 37(5) of the CGST Act",
      sentence: "Cannot be furnished on the portal: three years from its due date ran to 11-11-2026 (section 37(5) of the CGST Act)." },
    { obligation_id: "o-2", client_id: CLIENT_ID, client_name: "Acme Traders", obligation_type: "GSTR9", return_name: "GSTR-9",
      period_label: "GSTR-9 FY 2022-23", period_start: "2022-04-01", due_date: "2023-12-31", last_day: "2026-12-31",
      last_day_if_extended: "2027-02-10", state: "within_reach", days_left: 54, provision: "section 44(2) of the CGST Act",
      sentence: "Can be furnished on the portal until 10-02-2027, three years from its due date (section 44(2) of the CGST Act); after that it cannot." },
  ],
};

function quietDeadlines(stub) {
  stub.route({ method: "GET", re: /compliance\/obligations(\?|$)/, reply: () => ok({ obligations: [], total: 0 }) });
}

export const scenarios = [
  {
    id: "gst-filing-bar-deadlines-lists-the-servers-rows-and-counts-the-past-ones",
    title: "Deadlines: the server's near-the-limit list, with both last days for an extension, and the count of those past it",
    async run(env) {
      const { page, stub } = env;
      quietDeadlines(stub);
      const asked = [];
      stub.route({ method: "GET", re: BAR, reply: (_req, _raw, url) => { asked.push(url.search); return ok(REPORT); } });
      await page.goto(`${env.base}/deadlines/`, { waitUntil: "networkidle" });
      const panel = page.locator('[data-gst-filing-bar="ready"]');
      await panel.waitFor();
      const text = (await panel.innerText()).replace(/\s+/g, " ");
      assert.match(text, /GST returns near the three-year limit/);
      assert.match(text, /1 cannot be furnished on the portal any more\./);
      assert.match(text, /Listed when the last day is within 90 days or has passed\./);
      assert.match(text, /Acme Traders/);
      assert.match(text, /Cannot be furnished on the portal: three years from its due date ran to 11-11-2026/);
      assert.match(text, /31 Dec 2026 \(or 10 Feb 2027\)/);
      assert.match(text, /An extension of the due date is recorded\./);
      assert.doesNotMatch(text, /time-barred/i);
      assert.equal(asked[0], "", "Deadlines asked for one client rather than the caller's own");
    },
  },
  {
    id: "gst-filing-bar-an-unread-list-is-not-an-empty-one",
    title: "Deadlines: a list that cannot be read says so, and that it is not the same as nothing near the limit",
    async run(env) {
      const { page, stub } = env;
      quietDeadlines(stub);
      stub.route({ method: "GET", re: BAR, status: () => 500, reply: () => ({ detail: "The calendar could not be read just now." }) });
      await page.goto(`${env.base}/deadlines/`, { waitUntil: "networkidle" });
      const unread = page.locator('[data-gst-filing-bar="unread"]');
      await unread.waitFor();
      assert.match(await unread.innerText(), /not the same as no return being near the limit/);
    },
  },
  {
    id: "gst-filing-bar-a-clients-compliance-page-asks-for-that-client",
    title: "A client's Compliance page asks for that client alone and draws no Client column",
    async run(env) {
      const { page, stub } = env;
      const asked = [];
      stub.route({ method: "GET", re: BAR, reply: (_req, _raw, url) => { asked.push(url.searchParams.get("client_id")); return ok(REPORT); } });
      await page.goto(env.at("/compliance/"), { waitUntil: "networkidle" });
      const panel = page.locator('[data-gst-filing-bar="ready"]');
      await panel.waitFor();
      assert.ok(asked.includes(CLIENT_ID), `the page did not ask for its own client: ${JSON.stringify(asked)}`);
      assert.equal(await panel.getByRole("columnheader", { name: "Client" }).count(), 0, "a Client column on one client's page");
    },
  },
];
