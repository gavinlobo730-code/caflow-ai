/**
 * A CLIENT'S CONSOLIDATED ACCOUNTS (POST-B-191, POST-A-982), driven against a stand-in server whose answers are the server's own (`../group-answers.json`, written by
 * apps/api/tests/test_a_groups_statements_come_from_the_books.py).
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { CLIENT_ID } from "../fixtures.mjs";
import { ok } from "../stub.mjs";
import { expectWrites, sameTickDouble } from "../kit.mjs";

/** A day is handed up when its box is left, as a person's press of Save leaves it. */
const typeTheDay = async (box, day) => { await box.fill(day); await box.press("Tab"); };

export const group = "consolidated-accounts";

const ANSWERS = JSON.parse(readFileSync(new URL("../group-answers.json", import.meta.url), "utf8"));
const MEMBERS = /\/api\/consolidation\/members\?/;
const YEAR = /\/api\/consolidation\/statements\?/;
const ADD = /\/api\/consolidation\/members$/;
const STATE = /\/api\/consolidation\/members\/[^/]+\/year$/;
const ADJUST = /\/api\/consolidation\/adjustments$/;
const BETWEEN = /\/api\/consolidation\/between\?/;

/** The tab, told what the server holds; `held.is` is which of the two answers it gives next. */
async function open(env, is, where = "accounting/?tab=consolidated") {
  const { page, stub } = env;
  const held = { is };
  stub.route({ method: "GET", re: MEMBERS, reply: () => ok(ANSWERS[held.is].group) });
  stub.route({ method: "GET", re: YEAR, reply: (req) => ok({ ...ANSWERS[held.is].year, financial_year: new URL(req.url, "http://x").searchParams.get("financial_year") }) });
  stub.route({ method: "POST", re: ADD, delay: 300, reply: () => ok({ id: "new" }) });
  stub.route({ method: "PUT", re: STATE, delay: 300, reply: () => { held.is = "ready"; return ok({ id: "stated" }); } });
  stub.route({ method: "POST", re: ADJUST, delay: 300, reply: () => ok({ id: "taken-out" }) });
  await page.goto(`${env.base}/clients/${CLIENT_ID}/${where}`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "Consolidated accounts", exact: true, level: 2 }).waitFor({ timeout: 15000 });
  return held;
}

export const scenarios = [
  {
    id: "a-group-with-a-company-missing-shows-what-is-missing-and-no-statements",
    title: "While one company's year is not stated there are no statements and no file, and the company is named; stating its year in its own currency brings them",
    async run(env) {
      const { page, stub } = env;
      await open(env, "waiting");
      await page.getByText("What is needed before the group can be added up").waitFor();
      assert.equal(await page.getByLabel("Consolidated statements").count(), 0);
      assert.equal(await page.getByRole("button", { name: /PDF/ }).count(), 0, "a file is offered of a group that cannot be added up");
      await page.getByRole("button", { name: "State Mehta Austin's year" }).click();
      const form = page.locator("fieldset");
      stub.forgetWrites();
      await form.getByLabel("Share capital in USD", { exact: true }).fill("one thousand");
      await form.getByRole("button", { name: "Save" }).click();
      await form.getByText(/Share capital/).first().waitFor();
      assert.equal(stub.writesTo(STATE, "PUT").length, 0, "an amount that cannot be read was sent");
      await form.getByLabel("Share capital in USD", { exact: true }).fill("1,000.50");
      await form.getByLabel(/^Closing rate/).fill("85");
      await form.getByLabel(/^Average rate of the year/).fill("84");
      await typeTheDay(form.getByRole("textbox", { name: "Date of its balance sheet" }), "31-12-2025");
      await sameTickDouble(form.getByRole("button", { name: "Save" }));
      await expectWrites(stub, STATE, 1, "the year, once on a double press", "PUT");
      const sent = JSON.parse(stub.writesTo(STATE, "PUT")[0].body);
      assert.equal(sent.statement.balance_sheet["Share capital"], 100050, "dollars and cents are sent in cents");
      assert.deepEqual([sent.closing_rate, sent.statement_to], ["85", "2025-12-31"]);
      await page.getByLabel("Consolidated statements").waitFor();
    },
  },
  {
    id: "a-groups-statements-have-a-column-for-each-company-and-say-what-is-not-in-them",
    title: "The statements show the group with a column for each company, which can be put away, and say under them what they leave out",
    async run(env) {
      const { page } = env;
      await open(env, "ready");
      const statements = page.getByLabel("Consolidated statements");
      await statements.waitFor();
      for (const line of ANSWERS.ready.year.not_in_it) await statements.getByText(line).waitFor();
      await statements.getByText("₹2,26,800.00").first().waitFor();
      const column = statements.getByRole("columnheader", { name: "Mehta Austin" });
      await column.first().waitFor();
      if (process.env.KEEP_PICTURE) await page.screenshot({ path: `${process.env.KEEP_PICTURE}/group-ready.png`, fullPage: false });
      await statements.getByLabel("Show each company's column").uncheck();
      assert.equal(await column.count(), 0, "a company's column is still drawn");
      await page.getByRole("button", { name: /PDF/ }).first().waitFor();
    },
  },
  {
    id: "a-company-is-added-once-with-its-rate-and-what-is-between-two-is-found-and-offered",
    title: "A company abroad is asked how it works and its rate; a double press adds it once; what is between two companies is shown from both books and offered as an adjustment",
    async run(env) {
      const { page, stub } = env;
      await open(env, "ready");
      await page.getByRole("button", { name: "Add a company or a branch" }).click();
      const form = page.locator("fieldset");
      await form.getByRole("textbox", { name: /^Name/ }).fill("Mehta Leeds");
      await form.getByLabel("Currency of its books").selectOption("USD");
      await form.getByLabel("How it works").selectOption("non_integral");
      await form.getByLabel(/^Held, per cent/).fill("60");
      await typeTheDay(form.getByRole("textbox", { name: "From" }), "1-4-2025");
      await typeTheDay(form.getByRole("textbox", { name: "Until" }), "31-31-2025");
      await form.getByLabel("Rate on the day control began").fill("80.25");
      await form.getByLabel(/^What it stands at, in rupees/).fill("48,00,000");
      await form.getByLabel("Share capital in USD").fill("100000");
      stub.forgetWrites();
      const save = form.getByRole("button", { name: "Save", exact: true });
      await save.click();
      await form.getByText(/^Until: /).waitFor();
      assert.equal(stub.writesTo(ADD, "POST").length, 0, "a day that is not a date was dropped and the rest was sent");
      await typeTheDay(form.getByRole("textbox", { name: "Until" }), "31-3-2026");
      await sameTickDouble(save);
      await expectWrites(stub, ADD, 1, "one company on a double press", "POST");
      const sent = JSON.parse(stub.writesTo(ADD, "POST")[0].body);
      assert.deepEqual([sent.name, sent.holding_bps, sent.control_from, sent.control_to, sent.rate_at_control, sent.investment_paise, sent.capital_at_control], ["Mehta Leeds", 6000, "2025-04-01", "2026-03-31", "80.25", 480000000, 10000000]);
      stub.route({ method: "GET", re: BETWEEN, reply: (req) => ok({ financial_year: new URL(req.url, "http://x").searchParams.get("financial_year"), notes: [], pairs: [{ seller: "Mehta", buyer: "Sharda", seller_has_it: true, buyer_has_it: true,
        sold_paise: 1000000, bought_paise: 900000, owed_to_the_seller_paise: 0, owed_by_the_buyer_paise: 0, sold_in_the_group_paise: 1000000, owed_in_the_group_paise: 0, jointly_controlled: [] }] }) });
      await page.getByRole("button", { name: "Find what is between them" }).click();
      await page.getByText("₹10,000.00 in Mehta's books, ₹9,000.00 in Sharda's").waitFor();
      await page.getByRole("button", { name: "Take out what Mehta sold to Sharda" }).click();
      const adjustment = page.locator("fieldset").filter({ hasText: "Add an adjustment" });
      assert.equal(await adjustment.getByLabel(/^Amount, in rupees/).inputValue(), "10000.00");
      if (process.env.KEEP_PICTURE) await page.screenshot({ path: `${process.env.KEEP_PICTURE}/group-form.png`, fullPage: false });
      await sameTickDouble(adjustment.getByRole("button", { name: "Save", exact: true }));
      await expectWrites(stub, ADJUST, 1, "one adjustment on a double press", "POST");
      assert.equal(JSON.parse(stub.writesTo(ADJUST, "POST")[0].body).amount_paise, 1000000);
    },
  },
  {
    id: "an-associate-is-asked-what-an-associate-has-and-its-shares-bought-later-are-sent-as-steps",
    title: "An associate is not asked about outside owners' losses; shares bought and sold on other days are sent with their days, and a day taken off is not",
    async run(env) {
      const { page, stub } = env;
      await open(env, "ready");
      await page.getByRole("button", { name: "Add a company or a branch" }).click();
      const form = page.locator("fieldset");
      const theirs = form.getByText(/The outside owners must make good/);
      await theirs.waitFor();
      await form.getByLabel("What it is", { exact: true }).selectOption("associate");
      assert.equal(await theirs.count(), 0, "an associate has no outside owners in the group");
      await form.getByText("What it had on the day it became an associate").waitFor();
      await form.getByRole("textbox", { name: /^Name/ }).fill("Pune Castings");
      await form.getByLabel(/^Held, per cent/).fill("25");
      await typeTheDay(form.getByRole("textbox", { name: "From" }), "1-4-2025");
      const add = form.getByRole("button", { name: "Add a day" });
      await add.click(); await add.click(); await add.click();
      const step = (n) => form.getByRole("group", { name: `Step ${n}` });
      await typeTheDay(step(1).getByRole("textbox", { name: "Day of step 1" }), "31-2-2026");
      await step(1).getByRole("button", { name: "Take step 1 off" }).click();
      for (const [n, day, what, percent, worth, earned] of [[1, "1-10-2025", "bought", "5.5", "5,60,000", "60000"], [2, "1-1-2026", "sold", "3", "", ""]]) {
        await typeTheDay(step(n).getByRole("textbox", { name: `Day of step ${n}` }), day);
        await step(n).getByLabel("What", { exact: true }).selectOption(what);
        await step(n).getByLabel(/^Per cent of the company/).fill(percent);
        await step(n).getByLabel(/^Its net assets that day/).fill(worth);
        await step(n).getByLabel(/^Its profit of that year by then/).fill(earned);
      }
      if (process.env.KEEP_PICTURE) await page.screenshot({ path: `${process.env.KEEP_PICTURE}/group-steps.png`, fullPage: false });
      stub.forgetWrites();
      await sameTickDouble(form.getByRole("button", { name: "Save", exact: true }));
      await expectWrites(stub, ADD, 1, "one associate on a double press", "POST");
      const sent = JSON.parse(stub.writesTo(ADD, "POST")[0].body);
      assert.deepEqual([sent.kind, sent.minority_bears_losses, sent.holding_changes], ["associate", false, [
        { changed_on: "2025-10-01", bps: 550, equity: 56000000, profit_before: 6000000 }, { changed_on: "2026-01-01", bps: -300, equity: null, profit_before: null }]]);
    },
  },
  {
    id: "a-groups-cash-flow-statement-is-beside-the-other-two-or-says-what-it-waits-for",
    title: "The cash flow statement has no column for an associate; without one company's price there is none, the other two stand, and stating the price brings it",
    async run(env) {
      const { page, stub } = env;
      await open(env, "ready");
      const cash = page.getByLabel("Cash flow statement", { exact: true });
      await cash.getByText("Companies bought in the year, less the cash they had").waitFor();
      await cash.getByRole("columnheader", { name: "Mehta Austin" }).waitFor();
      assert.equal(await cash.getByRole("columnheader", { name: "Pune Castings" }).count(), 0, "an associate has a column of cash");
      await page.getByLabel("The group", { exact: true }).getByText("₹56,000.00").waitFor();
      await page.getByText("Investments in associates, by the equity method").first().waitFor();
      if (process.env.KEEP_PICTURE) await cash.screenshot({ path: `${process.env.KEEP_PICTURE}/group-cash.png` });

      const [, sharda] = ANSWERS.ready.year.members;
      const waits = { member_id: sharda.id, name: sharda.name, words: "State what was paid for it and how much of that was in cash (AS 3, paragraphs 37 and 38)." };
      let stated = false;
      stub.route({ method: "GET", re: YEAR, reply: (req) => ok({ ...ANSWERS.ready.year, financial_year: new URL(req.url, "http://x").searchParams.get("financial_year"),
        ...(stated ? {} : { cash_flow: null, cash_flow_notes: [], cash_flow_problems: [waits] }) }) });
      stub.route({ method: "PUT", re: STATE, delay: 300, reply: () => { stated = true; return ok({ id: "stated" }); } });
      await page.reload({ waitUntil: "networkidle" });
      await page.getByText("What is needed before there can be a cash flow statement").waitFor();
      assert.equal(await cash.count(), 0);
      await page.getByLabel("Consolidated statements").getByText("Total assets").waitFor();
      await page.getByRole("button", { name: `State ${sharda.name}'s year` }).click();
      const form = page.locator("fieldset");
      await form.getByLabel(/^What was paid for it, in rupees/).fill("3,00,000");
      await form.getByLabel(/^The part of it in cash, in rupees/).fill("0");
      assert.equal(await form.getByText("Its cash flows").count(), 0, "a company whose books are kept here is asked for its cash");
      stub.forgetWrites();
      await sameTickDouble(form.getByRole("button", { name: "Save", exact: true }));
      await expectWrites(stub, STATE, 1, "the price, once on a double press", "PUT");
      const sent = JSON.parse(stub.writesTo(STATE, "PUT")[0].body);
      assert.deepEqual([sent.consideration_paise, sent.consideration_cash_paise, sent.cash_flow], [30000000, 0, null]);
      await cash.waitFor();
    },
  },
  {
    id: "cash-one-company-paid-another-is-between-two-lines-of-the-cash-flow-statement",
    title: "An adjustment of cash offers the cash flow statement's lines and not the balance sheet's, and a line chosen from the other does not stay",
    async run(env) {
      const { page, stub } = env;
      await open(env, "ready");
      await page.getByRole("button", { name: "Add an adjustment" }).click();
      const form = page.locator("fieldset").filter({ hasText: "Add an adjustment" });
      await form.getByLabel(/^Debit/).selectOption("Revenue from operations");
      await form.getByLabel("What it is", { exact: true }).selectOption("cash");
      const into = form.getByLabel(/^The line it came in on/);
      assert.equal(await into.inputValue(), "", "a line of the profit and loss stayed chosen for cash");
      assert.equal(await into.locator("option", { hasText: "Revenue from operations" }).count(), 0);
      await into.selectOption("Interest and dividends received");
      await form.getByLabel(/^The line it went out on/).selectOption("Dividends and other sums paid to owners");
      await form.getByLabel(/^Amount, in rupees/).fill("20,000");
      await form.getByLabel(/^In words/).fill("Dividend Sharda paid");
      stub.forgetWrites();
      await sameTickDouble(form.getByRole("button", { name: "Save", exact: true }));
      await expectWrites(stub, ADJUST, 1, "one adjustment on a double press", "POST");
      const sent = JSON.parse(stub.writesTo(ADJUST, "POST")[0].body);
      assert.deepEqual([sent.kind, sent.debit, sent.credit, sent.amount_paise, sent.shared_by], ["cash", "Interest and dividends received", "Dividends and other sums paid to owners", 2000000, null]);
    },
  },
  {
    id: "the-report-of-a-group-offers-no-form",
    title: "In Reports the same statements are read and nothing is changed from there",
    async run(env) {
      const { page } = env;
      await open(env, "ready", "reports/?report=consolidated");
      await page.getByLabel("Consolidated statements").waitFor();
      for (const name of ["Add a company or a branch", "Add an adjustment"]) assert.equal(await page.getByRole("button", { name }).count(), 0, `the report offers "${name}"`);
    },
  },
];
