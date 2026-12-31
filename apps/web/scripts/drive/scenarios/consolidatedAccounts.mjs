/**
 * A CLIENT'S CONSOLIDATED ACCOUNTS (POST-B-191), driven against a stand-in server whose answers are the server's own (`../group-answers.json`, written by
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
      await column.waitFor();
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
        sold_paise: 1000000, bought_paise: 900000, owed_to_the_seller_paise: 0, owed_by_the_buyer_paise: 0 }] }) });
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
