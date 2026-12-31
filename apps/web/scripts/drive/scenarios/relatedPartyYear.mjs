/**
 * Group: the AS 18 related party note is of one financial year (POST-A-984).
 *
 *   1. it opens on the present year, says which day its balances stand at, and another year is asked for once and shown;
 *   2. an answer that comes back after another year was asked for does not take its place.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { until } from "../kit.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "related-party-year";

const NOTE = /relationships\/related-party-report\?/;
const party = (sales, owed) => ({ entity_id: "e1", name: "D. Rao", pan: "AAAPD1234A", role: "Director", ownership_percent: null, standing: "included", reason: "A director.",
  effective_from: null, effective_to: null, dealings: { sales_paise: sales, purchases_paise: 0, receivable_paise: owed, payable_paise: 0 } });
const note = (year, asAt, sales, owed) => ({ client_id: CLIENT_ID, financial_year: year, as_at: asAt, parties: [party(sales, owed)], included_count: 1, undetermined_count: 0,
  disclosure_required: true, section_185_loans: [], entity_relationships: [], gaps: ["A gap."], notes: ["A note."], transfer_pricing: [] });

/** The years the note was asked for, in order. `reply` is given each one. */
function notes(stub, reply) {
  const asked = [];
  stub.route({ method: "GET", re: /relationships\/roles\?/, reply: () => ok([]) });
  stub.route({ method: "GET", re: NOTE, reply: (_req, _raw, url) => {
    const year = url.searchParams.get("financial_year");
    asked.push(year);
    return ok(reply(year, asked.length));
  } });
  return asked;
}
const picker = (page) => page.getByRole("combobox", { name: "Financial year" });
const text = async (page) => (await page.locator("body").innerText()).replace(/\s+/g, " ");
const before = (year) => { const y = Number(year.slice(0, 4)) - 1; return `${y}-${String(y + 1).slice(2)}`; };

export const scenarios = [
  {
    id: "another-year-of-the-note",
    title: "Related Parties: the note says its year and the day its balances stand at, and another year is asked for once",
    async run(env) {
      const { page, stub } = env;
      const asked = notes(stub, (year, n) => (n === 1 ? note(year, "2026-12-31", 4000_00, 6000_00) : note(year, `${Number(year.slice(0, 4)) + 1}-03-31`, 5000_00, 5500_00)));
      await page.goto(env.at("/relationships/"), { waitUntil: "networkidle" });
      await page.getByText("D. Rao").first().waitFor();
      const now = await picker(page).inputValue();
      assert.deepEqual(asked, [now]);
      const said = await text(page);
      assert.ok(said.includes(`Sales and purchases are of FY ${now}. Receivable and payable are as at 31 Dec 2026.`), said.slice(0, 900));
      assert.ok(said.includes("4,000.00") && said.includes("6,000.00"));
      await picker(page).selectOption(before(now));
      await until(async () => (await text(page)).includes("5,500.00"), "the other year's figures");
      assert.deepEqual(asked, [now, before(now)]);
      assert.ok((await text(page)).includes(`are of FY ${before(now)}. Receivable and payable are as at 31 Mar ${now.slice(0, 4)}.`));
      assert.ok(!(await text(page)).includes("4,000.00"), "the first year's sales stayed");
    },
  },
  {
    id: "a-late-answer-of-another-year",
    title: "Related Parties: an answer that arrives after another year was asked for does not take its place",
    async run(env) {
      const { page, stub } = env;
      // The pinned day is in FY 2026-27. The year before it is the slow one, and the route given last is the one asked first.
      notes(stub, (year) => note(year, "2026-10-08", year === "2024-25" ? 3000_00 : 1000_00, 0));
      stub.route({ method: "GET", re: /related-party-report\?.*financial_year=2025-26/, delay: 1500, reply: () => ok(note("2025-26", "2026-03-31", 2000_00, 0)) });
      await page.goto(env.at("/relationships/"), { waitUntil: "networkidle" });
      await page.getByText("D. Rao").first().waitFor();
      await picker(page).selectOption("2025-26");
      await picker(page).selectOption("2024-25");
      await until(async () => (await text(page)).includes("3,000.00"), "the last year asked for");
      await page.waitForTimeout(1900);
      const said = await text(page);
      assert.ok(said.includes("3,000.00") && !said.includes("2,000.00"), "the late answer took the place of the later one");
    },
  },
];
