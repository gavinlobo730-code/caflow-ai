/**
 * TrialBalance, FXReports, ProfitAndLoss, BalanceSheet and CashFlow each
 * called `useLedgerSpan(clientId)` on their own (apex-accounting-reports-12)
 * — five separate GET /api/accounting/ledger-span requests for the SAME
 * client — and because each is a sibling tab that unmounts when another is
 * shown, switching back to a report tab re-fetched the span every time
 * instead of once per client for the whole page.
 *
 * THE RULE
 *
 *   `useLedgerSpan(clientId)` is called exactly ONCE on this page, in the
 *   top-level AccountingPage component, and its result is threaded down as
 *   a `ledgerSpan` prop to TrialBalance, FXReports, ProfitAndLoss,
 *   BalanceSheet and CashFlow.
 *
 * FXReports moved to the client's Reports page with the rest of the Accounting tab's Reports part (POST-A-680). The
 * same rule holds there: that page's foreign-currency view calls the hook once and passes the span down.
 *
 * On 11-12-2026 (IST) every report moved to Reports (the owner's decision that a report opens there only): the Trial
 * Balance, the P&L, the Balance Sheet and the Cash Flow left the Accounting page for components/accounting/books/, and
 * the Reports page draws them. The rule moved with them: the Reports page reads the span once and hands it to each, and
 * the Accounting page, which draws no report now, reads none.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const FILE = join(import.meta.dirname, "..", "app/clients/[id]/accounting/page.tsx");
const REPORTS_PAGE = join(import.meta.dirname, "..", "app/clients/[id]/reports/page.tsx");
const FX_FILE = join(import.meta.dirname, "..", "components/reports/ClientFxReports.tsx");

function code(src: string): string {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .split("\n")
    .map((l) => l.replace(/\/\/.*$/, ""))
    .join("\n");
}

test("the Accounting page draws no report, so it reads no ledger span of its own", () => {
  const src = code(readFileSync(FILE, "utf8"));
  assert.equal((src.match(/useLedgerSpan\(/g) ?? []).length, 0, "the Accounting page calls useLedgerSpan");
});

test("useLedgerSpan(clientId) is called exactly once on the Reports page", () => {
  const src = code(readFileSync(REPORTS_PAGE, "utf8"));
  const calls = src.match(/useLedgerSpan\(clientId\)/g) ?? [];
  assert.equal(
    calls.length, 1,
    `expected exactly one useLedgerSpan(clientId) call (found ${calls.length}) — ` +
    "TrialBalance, FXReports, ProfitAndLoss, BalanceSheet and CashFlow must " +
    "each receive it as a `ledgerSpan` prop from the page instead of calling " +
    "the hook themselves, or switching between report tabs re-fetches the " +
    "client's ledger span on every visit.",
  );
});

const COMPONENTS = ["TrialBalance", "ProfitAndLoss", "BalanceSheet", "CashFlow"];

test("the Reports page's foreign-currency view reads the span once and hands it to FXReports", () => {
  const page = code(readFileSync(REPORTS_PAGE, "utf8"));
  assert.equal((page.match(/useLedgerSpan\(clientId\)/g) ?? []).length, 1, "one useLedgerSpan(clientId) call on the Reports page");
  const jsx = page.match(/<FXReports\b[^>]*>/g) ?? [];
  assert.equal(jsx.length, 1, "the Reports page renders FXReports once");
  assert.match(jsx[0], /ledgerSpan=\{ledgerSpan\}/);
  const fx = code(readFileSync(FX_FILE, "utf8"));
  const sig = fx.match(/function FXReports\(\{[^}]*\}:\s*\{[^}]*\}\)\s*\{/);
  assert.ok(sig, "FXReports' signature");
  assert.match(sig![0], /ledgerSpan/, "FXReports takes ledgerSpan as a prop");
  assert.doesNotMatch(fx, /useLedgerSpan\(/, "FXReports does not call the hook itself");
});

for (const name of COMPONENTS) {
  test(`${name} takes ledgerSpan as a prop rather than calling the hook itself`, () => {
    const src = code(readFileSync(join(import.meta.dirname, "..", `components/accounting/books/${name}.tsx`), "utf8"));
    assert.doesNotMatch(src, /useLedgerSpan\(/, `${name} does not call the hook itself`);
    const sigMatch = src.match(new RegExp(`function ${name}\\(\\{[^}]*\\}:\\s*\\{[^}]*\\}\\)\\s*\\{`));
    assert.ok(sigMatch, `expected to find ${name}'s function signature`);
    assert.match(
      sigMatch![0], /ledgerSpan/,
      `${name}'s props must include ledgerSpan`,
    );
  });

  test(`${name} is passed a ledgerSpan prop where it is rendered`, () => {
    const src = code(readFileSync(REPORTS_PAGE, "utf8"));
    const jsxMatches = src.match(new RegExp(`<${name}\\b[^>]*>`, "g")) ?? [];
    assert.ok(jsxMatches.length > 0, `expected to find <${name}> in the JSX`);
    for (const jsx of jsxMatches) {
      assert.match(jsx, /ledgerSpan=\{ledgerSpan\}/, `${jsx} must pass ledgerSpan={ledgerSpan}`);
    }
  });
}
