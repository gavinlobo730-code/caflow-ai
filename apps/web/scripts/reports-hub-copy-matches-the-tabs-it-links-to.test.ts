// The client Reports hub is a DIRECTORY (its own module comment says so) —
// every card is a promise about what the screen behind it shows. Two of those
// promises had drifted from the screen: the "Chart of Accounts" card promised
// a balance column the Accounts tab has never rendered, and the "Journal"
// card's description never named the separate Day Book tab where auto-posted
// entries actually live.
//
// Run with:
//   node --experimental-strip-types --test scripts/reports-hub-copy-matches-the-tabs-it-links-to.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.resolve(import.meta.dirname, "..");
// The hub's cards are listed in one module since POST-A-680; the page draws them.
const HUB = fs.readFileSync(path.join(WEB, "lib/reports/clientReportDirectory.ts"), "utf8");
const ACCOUNTING = fs.readFileSync(path.join(WEB, "app/clients/[id]/accounting/page.tsx"), "utf8");

test("the Accounts tab really does render no balance column, which is the premise of the next test", () => {
  // ChartOfAccounts's own column list — Code, Account, Type, Subtype, Scope.
  // If a balance column is ever added there, the hub's card is allowed to
  // promise one again, and this is the test that would need updating first.
  const start = ACCOUNTING.indexOf("function ChartOfAccounts(");
  const end = ACCOUNTING.indexOf("\nfunction ", start + 1);
  const body = ACCOUNTING.slice(start, end);
  assert.ok(!/header:\s*"Balance"/i.test(body),
    "the Accounts tab grew a Balance column — the hub's card can name it now");
});

test("the Chart of Accounts is not a report, so Reports lists no card promising its balances", () => {
  // Since 11-12-2026 (IST) a report opens in Reports; the chart of accounts is where accounts are added and edited, a
  // master and not a report, so it stays the Accounts tab of Accounting and Reports lists no card for it. The balances
  // are the Trial Balance's.
  assert.doesNotMatch(HUB, /\{ id: "coa",/, "Reports lists the chart of accounts again; if it does, it must not promise a balance");
  assert.match(HUB, /\{ id: "tb", title: "Trial Balance"/, "the Trial Balance, which carries the balances, is not listed");
});

test("the Journal card names the Day Book tab, where auto-posted entries actually are", () => {
  const journal = HUB.match(/\{ id: "journal",[\s\S]*?\},/)?.[0] ?? "";
  assert.ok(journal.length > 0, "the journal card entry moved or was renamed");
  assert.match(journal, /Day Book/,
    "the Journal card's description does not say where auto-posted entries appear");
});

test("the Day Book the Journal card points a CA to is a report that opens in Reports", () => {
  // The Day Book left the Accounting page for Reports on 11-12-2026 (IST).
  assert.match(HUB, /\{ id: "day-book", title: "Day Book"[\s\S]{0,200}href: "reports\?report=day-book"/,
    "the Day Book this card references is not listed under that id");
  const REPORTS = fs.readFileSync(path.join(WEB, "app/clients/[id]/reports/page.tsx"), "utf8");
  assert.match(REPORTS, /case "day-book": body = <JournalList[^>]*mode="day_book"/, "Reports does not draw the Day Book");
});
