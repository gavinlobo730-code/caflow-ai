/**
 * A LATE GSTR-3B SHOWS EACH RATE AND ITS DAYS, THE RELIEFS, AND TAKES THE CASH THAT STAYED IN THE LEDGER, DRIVEN IN A BROWSER (POST-A-763, POST-A-599).
 *
 * On a client's GST > GSTR-3B > Compute from Books, against a stubbed server, in Chromium:
 *
 *   1. a return of April 2021 filed in July 2021: the interest at each rate with its days, and the notes on the late fee, each word for word;
 *   2. the four cash-ledger boxes appear only once a filing date is typed, say what they are, and what is typed in them is sent in paise, by head;
 *   3. a box that cannot be read stops the request, naming the box, and nothing is sent.
 *
 * The three blocks are the server's (tests/test_a_late_gst_return_of_2017_to_2021_gets_what_the_notifications_gave_up.py builds them again and compares).
 * No scenario reads the clock, so none has a zone.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import { ok } from "../stub.mjs";

export const group = "late-gst-return";

const GSTIN_OF_THE_CLIENT = "27AAACA1234A1ZK";
// Each is the whole block as the server sends it, on one line so the server's test can read it back.
const APRIL_2021 = {"available": true, "due_date": "2021-05-20", "filed_on": "2021-07-20", "days_late": 61, "interest_by_head": [{"head": "igst", "section": "50(1)", "base_paise": 0, "rate_bps": 1800, "days": 61, "interest_paise": 0, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax. Notification 13/2017-Central Tax as amended by 08/2021 and 18/2021 charged less for part of this delay, and the days are split by the rate each bears.", "caveats": ["The due date used is the rule's own. Whether another notification moved the GSTR-3B date of this month is not read here; a later date would lower the interest."], "steps": [{"from": "2021-05-21", "to": "2021-06-04", "days": 15, "rate_bps": 0}, {"from": "2021-06-05", "to": "2021-07-04", "days": 30, "rate_bps": 900}, {"from": "2021-07-05", "to": "2021-07-20", "days": 16, "rate_bps": 1800}], "gap": null}, {"head": "cgst", "section": "50(1)", "base_paise": 10000000, "rate_bps": 1800, "days": 61, "interest_paise": 152877, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax. Notification 13/2017-Central Tax as amended by 08/2021 and 18/2021 charged less for part of this delay, and the days are split by the rate each bears.", "caveats": ["The due date used is the rule's own. Whether another notification moved the GSTR-3B date of this month is not read here; a later date would lower the interest."], "steps": [{"from": "2021-05-21", "to": "2021-06-04", "days": 15, "rate_bps": 0}, {"from": "2021-06-05", "to": "2021-07-04", "days": 30, "rate_bps": 900}, {"from": "2021-07-05", "to": "2021-07-20", "days": 16, "rate_bps": 1800}], "gap": null}, {"head": "sgst", "section": "50(1)", "base_paise": 10000000, "rate_bps": 1800, "days": 61, "interest_paise": 152877, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax. Notification 13/2017-Central Tax as amended by 08/2021 and 18/2021 charged less for part of this delay, and the days are split by the rate each bears.", "caveats": ["The due date used is the rule's own. Whether another notification moved the GSTR-3B date of this month is not read here; a later date would lower the interest."], "steps": [{"from": "2021-05-21", "to": "2021-06-04", "days": 15, "rate_bps": 0}, {"from": "2021-06-05", "to": "2021-07-04", "days": 30, "rate_bps": 900}, {"from": "2021-07-05", "to": "2021-07-20", "days": 16, "rate_bps": 1800}], "gap": null}, {"head": "cess", "section": "50(1)", "base_paise": 0, "rate_bps": 1800, "days": 61, "interest_paise": 0, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax. Notification 13/2017-Central Tax as amended by 08/2021 and 18/2021 charged less for part of this delay, and the days are split by the rate each bears.", "caveats": ["The due date used is the rule's own. Whether another notification moved the GSTR-3B date of this month is not read here; a later date would lower the interest."], "steps": [{"from": "2021-05-21", "to": "2021-06-04", "days": 15, "rate_bps": 0}, {"from": "2021-06-05", "to": "2021-07-04", "days": 30, "rate_bps": 900}, {"from": "2021-07-05", "to": "2021-07-20", "days": 16, "rate_bps": 1800}], "gap": null}], "interest_total_paise": 305754, "interest_gap": null, "late_fee": {"return_type": "gstr3b", "financial_year": "2021-22", "days": 61, "is_nil_return": false, "fee_paise": 80000, "capped": true, "cap_paise": 100000, "caveats": ["Figures from Notification 76/2018-Central Tax (31-12-2018), read off the notification. It waives the §47 fee for GSTR-3B above ₹25 a day central tax, and above ₹10 a day where the central tax payable in the return is nil. It notifies no cap, so §47(1)'s own applies. The portal computes the fee itself at filing — check this against it before paying."], "source": "Notification 76/2018-Central Tax (31-12-2018), read off the notification. It waives the §47 fee for GSTR-3B above ₹25 a day central tax, and above ₹10 a day where the central tax payable in the return is nil. It notifies no cap, so §47(1)'s own applies.", "reliefs": ["Notification 76/2018-Central Tax as amended by 09/2021 and 19/2021: no late fee for the first 45 days from the due date.", "Notification 76/2018-Central Tax as amended by 19/2021 and 33/2021: for July 2017 to April 2021 filed from 1 June to 30 November 2021 the central tax fee is at most ₹500, and ₹250 where no central tax is payable."]}, "caveats": ["The due date used is the rule's own. Whether another notification moved the GSTR-3B date of this month is not read here; a later date would lower the interest.", "The interest is on this period's own supplies. The portal charges a supply of an EARLIER period declared in this return on its whole tax and not only the cash part, from the day that period's tax was due (Rule 88B(2); the portal's own FAQs on Form GSTR-3B). No such supply is in a return built from the books, because each document is in the period of its own date."]};
const JUNE_2025 = {"available": true, "due_date": "2025-07-20", "filed_on": "2025-07-30", "days_late": 10, "interest_by_head": [{"head": "igst", "section": "50(1)", "base_paise": 0, "rate_bps": 1800, "days": 10, "interest_paise": 0, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax.", "caveats": [], "steps": [], "gap": null}, {"head": "cgst", "section": "50(1)", "base_paise": 10000000, "rate_bps": 1800, "days": 10, "interest_paise": 49316, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax.", "caveats": [], "steps": [], "gap": null}, {"head": "sgst", "section": "50(1)", "base_paise": 10000000, "rate_bps": 1800, "days": 10, "interest_paise": 49316, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax.", "caveats": [], "steps": [], "gap": null}, {"head": "cess", "section": "50(1)", "base_paise": 0, "rate_bps": 1800, "days": 10, "interest_paise": 0, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax.", "caveats": [], "steps": [], "gap": null}], "interest_total_paise": 98632, "interest_gap": null, "late_fee": {"return_type": "gstr3b", "financial_year": "2025-26", "days": 10, "is_nil_return": false, "fee_paise": 50000, "capped": false, "cap_paise": 500000, "caveats": ["Figures from Notification 19/2021-Central Tax (01-06-2021), 43rd GST Council, read off the notification. It amends Notification 76/2018 and applies from the tax period June 2021 or the quarter ending June 2021. The portal computes the fee itself at filing — check this against it before paying."], "source": "Notification 19/2021-Central Tax (01-06-2021), 43rd GST Council, read off the notification. It amends Notification 76/2018 and applies from the tax period June 2021 or the quarter ending June 2021.", "reliefs": []}, "caveats": ["Money that was in the electronic cash ledger on the due date and stayed there until the return was filed bears no interest (the proviso to Rule 88B(1)). That ledger is on the portal and is not read here, so none is allowed for: enter it to take it out of the charge.", "The interest is on this period's own supplies. The portal charges a supply of an EARLIER period declared in this return on its whole tax and not only the cash part, from the day that period's tax was due (Rule 88B(2); the portal's own FAQs on Form GSTR-3B). No such supply is in a return built from the books, because each document is in the period of its own date."]};
const JUNE_2025_WITH_CASH = {"available": true, "due_date": "2025-07-20", "filed_on": "2025-07-30", "days_late": 10, "interest_by_head": [{"head": "igst", "section": "50(1)", "base_paise": 0, "rate_bps": 1800, "days": 10, "interest_paise": 0, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax.", "caveats": [], "steps": [], "gap": null}, {"head": "cgst", "section": "50(1)", "base_paise": 6000000, "rate_bps": 1800, "days": 10, "interest_paise": 29590, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax. ₹40,000 is left out: it was in the electronic cash ledger from the due date until the return was filed (the proviso to Rule 88B(1), Notification 12/2024-Central Tax).", "caveats": [], "steps": [], "gap": null}, {"head": "sgst", "section": "50(1)", "base_paise": 10000000, "rate_bps": 1800, "days": 10, "interest_paise": 49316, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax.", "caveats": [], "steps": [], "gap": null}, {"head": "cess", "section": "50(1)", "base_paise": 0, "rate_bps": 1800, "days": 10, "interest_paise": 0, "basis": "Section 50(1) with Rule 88B(1): where the supplies are declared in a return furnished after the due date, interest runs only on the portion of tax paid by debiting the electronic CASH ledger — not on the gross output tax. 18% per annum, notified by Notification 13/2017-Central Tax.", "caveats": [], "steps": [], "gap": null}], "interest_total_paise": 78906, "interest_gap": null, "late_fee": {"return_type": "gstr3b", "financial_year": "2025-26", "days": 10, "is_nil_return": false, "fee_paise": 50000, "capped": false, "cap_paise": 500000, "caveats": ["Figures from Notification 19/2021-Central Tax (01-06-2021), 43rd GST Council, read off the notification. It amends Notification 76/2018 and applies from the tax period June 2021 or the quarter ending June 2021. The portal computes the fee itself at filing — check this against it before paying."], "source": "Notification 19/2021-Central Tax (01-06-2021), 43rd GST Council, read off the notification. It amends Notification 76/2018 and applies from the tax period June 2021 or the quarter ending June 2021.", "reliefs": []}, "caveats": ["The interest is on this period's own supplies. The portal charges a supply of an EARLIER period declared in this return on its whole tax and not only the cash part, from the day that period's tax was due (Rule 88B(2); the portal's own FAQs on Form GSTR-3B). No such supply is in a return built from the books, because each document is in the period of its own date."]};
// Each block's total interest as the screen writes it (the server's test holds these to the blocks too).
const TOTAL_SHOWN = {"APRIL_2021": "₹3,057.54", "JUNE_2025": "₹986.32", "JUNE_2025_WITH_CASH": "₹789.06"};

// The route's whole answer, as the builder writes it: the screen reads every key the route says it answers.
const GST_ANSWERS = JSON.parse(fs.readFileSync(new URL("../gst-answers.json", import.meta.url), "utf8"));
const RESULT = {
  ...GST_ANSWERS.gstr3b_from_books,
  payload: {}, tax_liability_paise: 20000000, itc_claimed_paise: 0, net_tax_paise: 20000000, rcm_cash_paise: 0, cash_payable_paise: 20000000,
  validation_errors: [], validation_warnings: [], working: { ...GST_ANSWERS.gstr3b_from_books.working, net_payable: { igst_paise: 0, cgst_paise: 10000000, sgst_paise: 10000000 } },
  reconciliation: { ...GST_ANSWERS.gstr3b_from_books.reconciliation, reconciled: true },
};

/** The client's GST tab with the GSTR-3B compute dialog open; `answer(body)` gives the late-filing block for a request, and every body is kept. */
async function openCompute(env, answer) {
  const { page, stub } = env;
  const sent = [];
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { gst: ["read", "write", "approve", "compute"] } }) });
  stub.route({ method: "GET", re: /api\/gst-workspace\/returns\?/, reply: () => ok({ gstr1: [], gstr3b: [] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({
    registration_types: [{ value: "regular", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false, other_return_form: null }],
    composition_categories: [], filing_frequencies: ["monthly", "quarterly"] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([
    { id: null, gstin: GSTIN_OF_THE_CLIENT, state_code: "27", registration_type: "regular", filing_frequency: "monthly", is_primary: true, trade_name: null,
      effective_from: null, effective_to: null, label: "Maharashtra (primary)", files_gstr1_and_3b: true, files_cmp08: false, files_gstr8: false, files_gstr4_annual: false }]) });
  stub.route({ method: "POST", re: /api\/gst\/gstr3b\/from-books$/, reply: (_req, raw) => {
    const body = JSON.parse(raw);
    sent.push(body);
    return ok({ ...RESULT, period: body.period, gstin: GSTIN_OF_THE_CLIENT, late_filing: answer(body) });
  } });
  await page.goto(env.at("/compliance/gst/"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "GSTR-3B", exact: true }).click();
  await page.getByRole("button", { name: "Compute from Books", exact: true }).first().click();
  return sent;
}

async function compute(page, period, filedOn) {
  await page.getByLabel("GSTR-3B return period to compute (MMYYYY)", { exact: true }).fill(period);
  const box = page.getByLabel("Date filed", { exact: true });
  await box.fill(filedOn);
  await box.press("Tab");
}

const pressCompute = (page) => page.getByRole("button", { name: "Compute", exact: true }).click();

export const scenarios = [
  {
    id: "a-return-of-2021-filed-late-shows-each-rate-its-days-and-the-fee-notes",
    title: "A client's GST > GSTR-3B > Compute from Books: April 2021 filed on 20 July 2021 — the interest at each day's rate and every note on the late fee, word for word",
    async run(env) {
      const { page } = env;
      await openCompute(env, () => APRIL_2021);
      await compute(page, "042021", "20/07/2021");
      await pressCompute(page);
      await page.getByText("interest at the rate of each day on the cash payable").waitFor({ timeout: 4000 });
      assert.ok(await page.getByText(TOTAL_SHOWN.APRIL_2021, { exact: true }).count() >= 1, "the total interest is not the server's");
      const shown = (await page.locator("main").innerText()).replace(/\s+/g, " ");
      for (const relief of APRIL_2021.late_fee.reliefs) assert.ok(shown.includes(relief), `a relief is missing: ${relief}`);
      for (const c of APRIL_2021.caveats) assert.ok(shown.includes(c), `a caveat is missing: ${c}`);
    },
  },
  {
    id: "the-cash-that-stayed-in-the-ledger-is-asked-for-once-a-date-is-typed-and-sent-in-paise",
    title: "A client's GST > GSTR-3B > Compute from Books: the four cash-ledger boxes come with the filing date, 40,000 of central tax is sent as paise and the interest falls",
    async run(env) {
      const { page } = env;
      const sent = await openCompute(env, (body) => (body.cash_in_ledger ? JUNE_2025_WITH_CASH : JUNE_2025));
      assert.equal(await page.getByLabel("CGST ₹", { exact: true }).count(), 0, "the boxes are asked for before there is a filing date");
      await compute(page, "062025", "30/07/2025");
      await pressCompute(page);
      await page.getByText(TOTAL_SHOWN.JUNE_2025, { exact: true }).first().waitFor({ timeout: 4000 });
      assert.equal(sent[0].cash_in_ledger, undefined, "blank boxes were sent as nil: not given is not the same as none");
      await page.getByLabel("CGST ₹", { exact: true }).fill("40,000");
      await pressCompute(page);
      await page.getByText(TOTAL_SHOWN.JUNE_2025_WITH_CASH, { exact: true }).first().waitFor({ timeout: 4000 });
      assert.deepEqual(sent[1].cash_in_ledger, { igst: 0, cgst: 4000000, sgst: 0, cess: 0 });
    },
  },
  {
    id: "a-cash-box-that-cannot-be-read-stops-the-request-by-name",
    title: "A client's GST > GSTR-3B > Compute from Books: 12abc in the SGST cash box is refused by name and nothing is sent",
    async run(env) {
      const { page } = env;
      const sent = await openCompute(env, () => JUNE_2025);
      await compute(page, "062025", "30/07/2025");
      await page.getByLabel("SGST / UTGST ₹", { exact: true }).fill("12abc");
      await pressCompute(page);
      await page.getByRole("alert").getByText("SGST / UTGST in the cash ledger cannot be read.").waitFor({ timeout: 4000 });
      assert.equal(sent.length, 0, "a request was sent with a box that cannot be read");
    },
  },
];
