/**
 * AN XBRL PACKAGE SHOWS THE BOOKS' FIGURES FOR BOTH YEARS, ASKS WHAT THE BOOKS DO NOT SAY, AND MAKES A FILE ONLY AFTER THE CHECK (POST-C-170).
 * A client's Year End > XBRL: New Package opens the package the server made; an amount that cannot be read is named and nothing is sent; what is
 * stated is sent once in paise, a blank box as not stated; the check's findings are said; and the file downloads under the server's name.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "xbrl-package";

const line = (code, name, label, statement, is_total, current_paise, previous_paise) => ({ code, name: `in-gaap:${name}`, label, statement, is_total, current_paise, previous_paise });
const years = (current, previous) => [
  { when: "current", financial_year: "2025-26", part_of_paise: 10000000100, paise: current },
  { when: "previous", financial_year: "2024-25", part_of_paise: 5000000050, paise: previous }];
const NOTICE = "The names are those of MCA's Commercial and Industrial taxonomy, 2016. No file made here has been run through MCA's XBRL Validation Tool yet; run that tool before the file is used.";
const PACKAGE = {
  id: "x1", client_id: CLIENT_ID, financial_year: "2025-26", taxonomy_version: "CI_2016", taxonomy_title: "MCA's Commercial and Industrial taxonomy, 2016",
  taxonomy_notice: NOTICE, status: "draft", created_at: "2026-10-01T00:00:00Z", reviewed_at: null, previous_year: "2024-25",
  lines: [line("share_capital", "ShareCapital", "Share capital", "balance_sheet", false, 100000000, 100000000),
    line("assets", "Assets", "Total assets", "balance_sheet", true, 950000000, 610000000),
    line("revenue_from_operations", "RevenueFromOperations", "Total revenue from operations", "profit_loss", true, 10000000100, 5000000050)],
  questions: [{ key: "revenue_products", label: "Sale of products", what: "How much of the revenue from operations is the sale of products.", years: years(null, null) }],
  company: {}, validation_errors: [], missing_tags: [], not_carried: "It is not the whole filing.", may_make_file: false,
};
const ROW = { id: "x1", client_id: CLIENT_ID, financial_year: "2025-26", taxonomy_version: "CI_2016", status: "draft", created_at: "2026-10-01T00:00:00Z",
  reviewed_at: null, taxonomy_notice: NOTICE };

export const scenarios = [{
  id: "a-package-is-made-stated-checked-and-downloaded",
  title: "Year End > XBRL: the figures of both years, what is asked, the check and the file",
  async run(env) {
    const { page, stub } = env;
    let rows = [];
    let state = PACKAGE;
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { year_end: ["read", "write", "approve"] } }) });
    stub.route({ method: "GET", re: /api\/xbrl\/packages(\?|$)/, reply: () => ok(rows) });
    stub.route({ method: "POST", re: /api\/xbrl\/packages$/, reply: () => { rows = [ROW]; return ok(PACKAGE); } });
    stub.route({ method: "PUT", re: /api\/xbrl\/packages\/x1\/data$/, reply: () => {
      state = { ...PACKAGE, questions: [{ ...PACKAGE.questions[0], years: years(8000000000, null) }] }; return ok(state); } });
    stub.route({ method: "POST", re: /api\/xbrl\/packages\/x1\/validate$/, reply: () => {
      state = { ...state, status: "validation_failed", missing_tags: ["Sale of products for FY 2024-25 is not stated."] }; return ok(state); } });
    await page.goto(env.at("/year-end/xbrl/"), { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "New Package" }).first().click();
    await page.getByRole("button", { name: "Create", exact: true }).click();
    await page.getByText("in-gaap:RevenueFromOperations").waitFor();
    await page.getByText(NOTICE).first().waitFor();
    assert.match(await page.getByRole("row", { name: /Total assets/ }).innerText(), /95,00,000\.00[\s\S]*61,00,000\.00/);

    await page.locator("#xbrl-revenue_products-current").fill("8 crore");
    await page.getByRole("button", { name: "Save what you stated", exact: true }).click();
    await page.getByRole("alert").filter({ hasText: "Sale of products, FY 2025-26" }).waitFor();
    assert.equal(stub.writesTo(/\/data$/, "PUT").length, 0, "an amount that cannot be read was sent");
    await page.locator("#xbrl-revenue_products-current").fill("8,00,00,000");
    assert.equal(await page.getByRole("button", { name: /^Run .* check$/ }).isDisabled(), true, "the check runs over what is not saved");
    await page.getByRole("button", { name: "Save what you stated", exact: true }).click();
    await page.waitForTimeout(300);
    const sent = stub.writesTo(/\/data$/, "PUT");
    assert.equal(sent.length, 1);
    assert.deepEqual(JSON.parse(sent[0].body), { answers: { revenue_products: { current: 8000000000, previous: null } } });

    await page.getByRole("button", { name: /^Run .* check$/ }).click();
    await page.getByText("Sale of products for FY 2024-25 is not stated.").waitFor();
    assert.equal(await page.getByRole("button", { name: "Make and download the file" }).count(), 0, "a file is offered before the check passes");
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.equal(wide, 0, "the page scrolls sideways");
  },
}, {
  id: "a-checked-package-downloads-its-file-once",
  title: "Year End > XBRL: a package that passed the check downloads the server's file and says MCA's tool has not been run",
  async run(env) {
    const { page, stub } = env;
    const passed = { ...PACKAGE, status: "validated", may_make_file: true, questions: [] };
    stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { year_end: ["read", "write", "approve"] } }) });
    stub.route({ method: "GET", re: /api\/xbrl\/packages(\?|$)/, reply: () => ok([{ ...ROW, status: "validated" }]) });
    stub.route({ method: "GET", re: /api\/xbrl\/packages\/x1$/, reply: () => ok(passed) });
    stub.route({ method: "POST", re: /api\/xbrl\/packages\/x1\/generate-xml$/, reply: () => ok({ xbrl_xml: "<xbrl/>", file_name: "U28110MH2020PTC123456-2025-26.xml" }) });
    await page.goto(env.at("/year-end/xbrl/"), { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /FY 2025-26/ }).click();
    await page.getByText("MCA's XBRL Validation Tool and pre-scrutiny have not been run on this package", { exact: false }).waitFor();
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Make and download the file" }).click()]);
    assert.equal(download.suggestedFilename(), "U28110MH2020PTC123456-2025-26.xml");
    assert.equal(stub.writesTo(/generate-xml$/, "POST").length, 1);
  },
}];
