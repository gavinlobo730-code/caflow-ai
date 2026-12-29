/**
 * AN XBRL PACKAGE SHOWS THE BOOKS' FIGURES FOR BOTH YEARS, ASKS WHAT THE BOOKS DO NOT SAY, AND MAKES A FILE ONLY AFTER THE CHECK (POST-C-170).
 * A client's Year End > XBRL: New Package opens the package the server made; an amount that cannot be read is named and nothing is sent; what is
 * stated is sent once in paise, a blank box as not stated; the check's findings are said; and the file downloads under the server's name.
 */
import assert from "node:assert/strict";
import { sameTickDouble } from "../kit.mjs";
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

const BUSINESSES = [{ value: "nbfc", label: "non-banking financial company" }, { value: "banking", label: "company in the business of banking" }];
/** What the server answers about the class, for the answers it holds: over five crore of capital, everything else as said. */
const classed = (answers, year = "2025-26") => ({
  must_file: answers.business === "none" ? true : answers.business ? false : null,
  words: answers.business === "none" ? "Yes. It files Form AOC-4 XBRL and not Form AOC-4, by limb (ii) of the rule."
    : answers.business ? "No. It is a company in the business of banking, which the rule exempts." : "It is in the class that files in XBRL, by limb (ii) of the rule, unless its business is one the rule exempts.",
  needed: answers.business ? [] : ["say whether its business is banking"], taxonomy: { annexure: "Annexure II", words: "It uses MCA's Commercial and Industrial taxonomy.", made_here: true },
  limbs: [{ key: "listed", limb: "(i)", words: "It is listed.", holds: answers.listed_or_subsidiary, paise: null, from_books: false },
    { key: "capital", limb: "(ii)", words: "Its paid-up capital is ₹5,00,00,000 or more.", holds: true, paise: 6000000000, from_books: true },
    { key: "turnover", limb: "(iii)", words: "Its turnover is ₹1,00,00,00,000 or more.", holds: null, paise: null, from_books: true }],
  rule: "rule 3 of the XBRL Rules", not_checked: "A later change was not looked for.", follows_ind_as: false, answers, answered_for: year, businesses: BUSINESSES, capital_from: "books", capital_differs: null });
const NOTHING = { listed_or_subsidiary: null, business: null, ind_as_by_choice: null };

export const scenarios = [{
  id: "whether-the-company-files-in-xbrl-is-said-and-what-is-not-known-is-asked",
  title: "Year End > XBRL: the class is said with its figures, an answer left at Not said is sent as nothing said, and two clicks in one tick keep it once",
  async run(env) {
    const { page, stub } = env;
    let answers = NOTHING;
    stub.route({ method: "GET", re: /api\/xbrl\/packages(\?|$)/, reply: () => ok([]) });
    stub.route({ method: "GET", re: /api\/xbrl\/filing-class\?/, reply: () => ok(classed(answers)) });
    stub.route({ method: "PUT", re: /api\/xbrl\/filing-class$/, delay: 300, reply: (_req, body) => {
      const said = JSON.parse(body);
      answers = { listed_or_subsidiary: said.listed_or_subsidiary, business: said.business, ind_as_by_choice: said.ind_as_by_choice };
      return ok(classed(answers));
    } });
    await page.goto(env.at("/year-end/xbrl/"), { waitUntil: "networkidle" });
    const panel = page.getByRole("region", { name: "Whether this company files in XBRL" });
    await panel.getByText("To settle it, say whether its business is banking.").waitFor();
    assert.match(await panel.getByRole("row", { name: /paid-up capital/ }).innerText(), /6,00,00,000\.00[\s\S]*Yes/);
    assert.match(await panel.getByRole("row", { name: /turnover/ }).innerText(), /Not in the books[\s\S]*Not known/);
    await panel.getByLabel("Its business is one the rule exempts").selectOption("none");
    await sameTickDouble(panel.getByRole("button", { name: /^Keep these answers/ }));
    await panel.getByText("Yes. It files Form AOC-4 XBRL and not Form AOC-4", { exact: false }).waitFor();
    const sent = stub.writesTo(/filing-class$/, "PUT");
    assert.equal(sent.length, 1, "it was kept more than once");
    assert.deepEqual(JSON.parse(sent[0].body), { client_id: CLIENT_ID, financial_year: "2025-26", listed_or_subsidiary: null, business: "none", ind_as_by_choice: null });
  },
}, {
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
    await page.getByRole("button", { name: /^FY 2025-26/ }).click();
    await page.getByText("MCA's XBRL Validation Tool and pre-scrutiny have not been run on this package", { exact: false }).waitFor();
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Make and download the file" }).click()]);
    assert.equal(download.suggestedFilename(), "U28110MH2020PTC123456-2025-26.xml");
    assert.equal(stub.writesTo(/generate-xml$/, "POST").length, 1);
  },
}];
