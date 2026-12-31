/**
 * THE RETURN OF A NON-RESIDENT TAXABLE PERSON, FORM GSTR-5 (POST-A-966), driven in a browser against a stubbed server. GST > Registrations.
 *
 *   1. it opens on the month that has just ended, among the months of the registration only, and says what the month comes to and what pays it;
 *   2. its tables are opened to be keyed and downloaded, and what the form has no table for is said beside them;
 *   3. the filing needs its number and day, is recorded once for two clicks, and a refusal to take it off is the server's sentence;
 *   4. a month that has not ended is not offered as filed, except where the registration has;
 *   5. a person who may only read sees the return and cannot record it;
 *   6. a month that could not be read says so and is read again, and an earlier month's documents and late costs are said;
 *   7. on a phone the page is no wider than the phone.
 */
import assert from "node:assert/strict";
import { BUSY, VISITOR, atTheReturn, month } from "../gstr5.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { expectWrites, sameTickDouble } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "non-resident-return";

export const scenarios = [
  {
    id: "the-month-that-has-ended-opens-and-says-what-it-comes-to",
    title: "the month that has just ended opens, among the registration's own months, with what it owes and what pays it",
    async run(env) {
      const { panel, reads } = await atTheReturn(env, (p) => month(p, p === "092026" ? BUSY : { not_recorded_before: ["September 2026"] }));
      assert.deepEqual(reads, ["092026"]);
      assert.deepEqual(await panel.getByLabel("Month").locator("option").allInnerTexts(), ["October 2026", "September 2026", "August 2026"], "a month outside the registration is offered");
      await panel.getByText("September 2026 comes to ₹1,69,200.00 of tax. Credit on imports pays ₹1,59,840.00 and ₹9,360.00 is paid in cash. It is due by 13 Oct 2026.").waitFor();
      const paid = panel.getByRole("table").filter({ hasText: "From integrated tax credit" });
      assert.deepEqual(await paid.getByRole("row").allInnerTexts().then((rows) => rows.slice(1).map((r) => r.replace(/\s+/g, " ").trim())),
        ["Integrated tax ₹1,62,000.00 ₹1,59,840.00 ₹0.00 ₹2,160.00", "Central tax ₹3,600.00 ₹0.00 ₹0.00 ₹3,600.00", "State or UT tax ₹3,600.00 ₹0.00 ₹0.00 ₹3,600.00"], "a head with no tax is listed");
      await panel.getByLabel("Month").selectOption("102026");
      await panel.getByText("Nothing was sold or imported in October 2026. A return with nothing in it is still owed. It is due by 13 Nov 2026.").waitFor();
      await panel.getByText(/Not recorded as filed: September 2026\./).waitFor();
      assert.equal(await panel.getByRole("button", { name: "Show the tables" }).count(), 0);
    },
  },
  {
    id: "its-tables-are-opened-downloaded-and-what-has-none-is-said",
    title: "the tables are opened to be keyed and downloaded, and what the form has no table for is said",
    async run(env) {
      const { page, stub } = env;
      const { panel } = await atTheReturn(env, (p) => month(p, { ...BUSY, no_table_for: [{ what: "Export", number: "S-6", dated: "2026-09-15", taxable_paise: 5_00_000_00, why: "The form has no table for an export." }],
        to_put_right: ["Bill of entry 12: the portal takes a number of seven digits."] }));
      await panel.getByText("Export S-6, 15 Sep 2026, ₹5,00,000.00. The form has no table for an export.").waitFor();
      await panel.getByText("Bill of entry 12: the portal takes a number of seven digits.").waitFor();
      await panel.getByRole("button", { name: "Show the tables" }).click();
      for (const title of ["Table 3. Goods imported", "Table 5. Sales to registered persons", "Table 7A. Other sales to consumers in the State", "Table 8B. Credit and debit notes", "Table 10A. Tax on what was sold"])
        await panel.getByText(title).waitFor();
      assert.equal(await panel.getByText(/^Table (6|7B|8A|8C|9A|9B|10C)\./).count(), 0, "an empty table is drawn");
      await panel.getByText("Of S-1, 15 Sep 2026").waitFor();
      stub.route({ method: "GET", re: /\/api\/gstr5\/csv\?client_id=/, reply: () => ({ status: 200, headers: { "content-type": "text/csv" }, body: "Table,Number\r\n3,7654321\r\n" }) });
      const [file] = await Promise.all([page.waitForEvent("download"), panel.getByRole("button", { name: "Download the tables (CSV)" }).click()]);
      assert.equal(file.suggestedFilename(), `gstr-5-${VISITOR}-092026.csv`);
      await panel.getByRole("button", { name: "Hide the tables" }).click();
      assert.equal(await panel.getByText("Table 3. Goods imported").count(), 0);
    },
  },
  {
    id: "the-filing-needs-its-number-and-day-and-is-recorded-once",
    title: "the filing needs its number and its day, two clicks record it once, and a refusal to take it off is the server's",
    async run(env) {
      const { page, stub } = env;
      let filed = null;
      const { panel } = await atTheReturn(env, (p) => month(p, { ...BUSY, filed }));
      const record = panel.getByRole("button", { name: "Record as filed" });
      await record.click();
      await panel.getByText("Enter the acknowledgement number (ARN) the portal gave.").waitFor();
      await panel.getByLabel("ARN", { exact: true }).fill("aa270926000001x");
      await record.click();
      await panel.getByText("Enter the day it was filed on the portal.").waitFor();
      await typeAndLeave(panel.getByLabel("Filed on"), "07/10/2026");
      stub.route({ method: "POST", re: /\/api\/gstr5\/filed$/, reply: () => { filed = { filed_on: "2026-10-07", arn: "AA270926000001X" }; return ok({ month: "September 2026", ...filed,
        obligation: { closed: false, message: "Its deadline is not on the calendar." } }); }, delay: 150 });
      await sameTickDouble(record);
      await panel.getByText("The GSTR-5 of September 2026 is recorded as filed. Its deadline is not on the calendar.").waitFor();
      await panel.getByText(/recorded as filed on 07 Oct 2026, ARN AA270926000001X\./).waitFor();
      await expectWrites(stub, /\/api\/gstr5\/filed$/, 1, "the filing", "POST");
      assert.deepEqual(JSON.parse(stub.writesTo(/\/api\/gstr5\/filed$/, "POST")[0].body), { client_id: CLIENT_ID, gstin: VISITOR, period: "092026", arn: "AA270926000001X", filed_on: "2026-10-07" });
      stub.route({ method: "POST", re: /\/api\/gstr5\/filed\/take-back$/, ...refuse("A later month of this registration is recorded as filed. Take that one back first.", 409) });
      await panel.getByRole("button", { name: "It was recorded by mistake" }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Take it off" }).click();
      await panel.getByText("A later month of this registration is recorded as filed. Take that one back first.").waitFor();
      stub.route({ method: "POST", re: /\/api\/gstr5\/filed\/take-back$/, reply: () => { filed = null; return ok({ month: "September 2026" }); } });
      await panel.getByRole("button", { name: "It was recorded by mistake" }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Take it off" }).click();
      await panel.getByText("The GSTR-5 of September 2026 is no longer recorded as filed.").waitFor();
      await record.waitFor();
    },
  },
  {
    id: "a-running-month-is-not-filed-unless-the-registration-has-ended",
    title: "a month still running cannot be recorded as filed, and the last one of a registration that has ended can",
    async run(env) {
      const { panel } = await atTheReturn(env, (p) => month(p, BUSY));
      await panel.getByLabel("Month").selectOption("102026");
      await panel.getByText("October 2026 has not ended, so its return cannot be filed yet.").waitFor();
      const ended = await atTheReturn(env, (p) => month(p, { ...BUSY, registered_to: "2026-10-02", due_on: "2026-10-09" }), { effective_to: "2026-10-02" });
      await ended.panel.getByLabel("Month").selectOption("102026");
      await ended.panel.getByText(/It is due by 09 Oct 2026\./).waitFor();
      await ended.panel.getByRole("button", { name: "Record as filed" }).waitFor();
    },
  },
  {
    id: "a-reader-sees-the-return-and-cannot-record-it",
    title: "a person who may read GST and not approve it sees the return and is not offered the filing",
    async run(env) {
      env.stub.signInAs("Executive");
      const { panel } = await atTheReturn(env, (p) => month(p, BUSY));
      await panel.getByText("Recording the filing needs permission to approve GST returns.").waitFor();
      assert.equal(await panel.getByRole("button", { name: "Record as filed" }).count(), 0);
    },
  },
  {
    id: "a-month-that-was-not-read-says-so-and-an-earlier-one-is-said",
    title: "a month that could not be read says so and is read again, and what an earlier month left out and lateness cost are said",
    async run(env) {
      const { stub } = env;
      const { panel } = await atTheReturn(env, (p) => month(p, BUSY));
      stub.route({ method: "GET", re: /\/api\/gstr5\?client_id=.*period=082026/, ...refuse("The books could not be read. Try again in a minute.", 503) });
      await panel.getByLabel("Month").selectOption("082026");
      await panel.getByText(/The books could not be read\. Try again in a minute\./).waitFor();
      assert.equal(await panel.getByText(/comes to/).count(), 0, "another month's figures stay on the screen");
      const late = { days: 9, on: "2026-09-22", interest: [{ head: "igst_paise", name: "Integrated tax", paise: 1_00_00 }, { head: "cgst_paise", name: "Central tax", paise: 50_00 }], fee_paise: 450_00, said: ["The fee is ₹50 a day."] };
      stub.route({ method: "GET", re: /\/api\/gstr5\?client_id=.*period=082026/, reply: () => ok(month("082026", { ...BUSY, late, opening_credit: { igst_paise: 500_00, cess_paise: 0, month_name: "July 2026" }, credit_left: { igst_paise: 200_00, cess_paise: 0 },
        carry_forward: [{ month: "July 2026", number: "S-0", why: "It was entered after the return was filed." }] })) });
      await panel.getByRole("button", { name: "Try again" }).click();
      await panel.getByText("If filed on 22 Sep 2026 it is 9 days late: interest ₹150.00, late fee ₹450.00. The fee is ₹50 a day.").waitFor();
      await panel.getByText("₹500.00 of credit was left by the return for July 2026.").waitFor();
      await panel.getByText("₹200.00 of credit is left for the next month.").waitFor();
      await panel.getByText("S-0, July 2026. It was entered after the return was filed.").waitFor();
    },
  },
  {
    id: "on-a-phone-the-return-is-as-wide-as-the-phone",
    title: "on a phone the tables scroll in their own boxes and the page is not pushed sideways",
    async run(env) {
      const { page } = env;
      await page.setViewportSize({ width: 390, height: 844 });
      const { panel } = await atTheReturn(env, (p) => month(p, BUSY));
      await panel.getByRole("button", { name: "Show the tables" }).click();
      await panel.getByText("Table 3. Goods imported").waitFor();
      const [held, shown] = await page.evaluate(() => { const main = document.querySelector("main"); return [main.scrollWidth, main.clientWidth]; });
      assert.ok(held <= shown, `the page is ${held} pixels wide on a phone that shows ${shown}`);
    },
  },
];
