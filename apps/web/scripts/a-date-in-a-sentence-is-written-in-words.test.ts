/**
 * A day a person reads is `07 May 2025` wherever it is drawn, not only where a table prints the field by itself (POST-A-797, 24-12-2026).
 *
 * `a-date-a-table-prints-goes-through-the-one-module` reads one shape: a child that is a bare property path. The walk with every tab open, on a copy of the product
 * with real rows, found the shapes it says it cannot see: a value cast before it is drawn (`{r.transaction_date as string}`), a day held in a variable (`as at {asOf}`),
 * and a day inside a template (`{b.bill_date ? ` · ${b.bill_date}` : ""}`). This reads the code as code, so it follows a cast, a `??`, both arms of a `?:` and the
 * holes of a template to the name at the end of each, and asks whether that name is a day's.
 *
 * It reads NAMES. A day held under a name that does not say so is found by the walk (`plainWords.notInWords`), which reads what was drawn.
 */
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";
import ts from "typescript";

const WEB = join(import.meta.dirname, "..");

const A_DAY = /(^|_)(date|on|from|to|until|day)$|(as_of|as_at|due_date|period_start|period_end|asOf|asAt|asOn|dateFrom|dateTo|periodStart|periodEnd|dueDate)$/;

/** Named like a day and not one, each with what it is. The list only shrinks: a line that is no longer drawn fails the second test. */
const NOT_A_DAY: Record<string, string> = {
  "app/clients/[id]/sales/page.tsx d.sent_to": "the address a mail went to",
  "components/sales/StatementDeliveryLog.tsx d.sent_to": "the address a mail went to",
  "components/invoices/RemindersSent.tsx r.sent_to": "the address a mail went to",
  "components/relationships/EntityLinks.tsx k.from": "how the first of two is connected to the second: Parent",
  "components/documents/TradeDocumentSend.tsx s.sent_to": "the address a mail went to",
  "components/portal/DataRightsTab.tsx view.goes_to": "who a request goes to",
  "components/gst/BulkGstr2bPanel.tsx recent.limited_to": "how many are listed",
  "components/gst/MissingIrnPanel.tsx counts.last_day": "a count of invoices on their last day",
  "app/approvals/page.tsx r.payload.asked_from": "the screen a person asked from",
  "app/calendar/page.tsx day": "the number in a calendar's square",
  "app/gst/page.tsx d.date": "display text already, built by keyDeadlines()",
  "app/mca/page.tsx d.date": "display text already, built by keyDeadlines()",
  "app/payroll/page.tsx c.inputs_due_day": "a day of the month: Day 25",
  "app/payroll/reports/page.tsx r.dueDate": "display text already, its sorting copy is dueDateObj",
  "app/settings/client-reminders/page.tsx r.to": "the address a mail went to",
  "app/signup/continue/page.tsx looked.seen.valid_until": "a sentence the server words",
};

type Drawn = { name: string; text: string };

/** The names at the end of what an expression would draw. A call draws its answer, so it ends the search. */
function drawn(node: ts.Expression | undefined): Drawn[] {
  if (!node) return [];
  if (ts.isAsExpression(node) || ts.isParenthesizedExpression(node) || ts.isNonNullExpression(node)) return drawn(node.expression);
  if (ts.isConditionalExpression(node)) return [...drawn(node.whenTrue), ...drawn(node.whenFalse)];
  if (ts.isTemplateExpression(node)) return node.templateSpans.flatMap((s) => drawn(s.expression));
  if (ts.isBinaryExpression(node)) {
    const op = node.operatorToken.getText();
    if (op === "??" || op === "||" || op === "+") return [...drawn(node.left), ...drawn(node.right)];
    return op === "&&" ? drawn(node.right) : [];
  }
  if (ts.isPropertyAccessExpression(node)) return [{ name: node.name.text, text: node.getText().replace(/[?!]/g, "") }];
  return ts.isIdentifier(node) ? [{ name: node.text, text: node.text }] : [];
}

/** Each day drawn as it is stored among the children of this file's elements. */
export function daysDrawnRaw(file: string, source: string): string[] {
  const tree = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: string[] = [];
  const visit = (node: ts.Node) => {
    if (ts.isJsxExpression(node) && (ts.isJsxElement(node.parent) || ts.isJsxFragment(node.parent))) {
      for (const d of drawn(node.expression)) if (A_DAY.test(d.name)) found.push(d.text);
    }
    ts.forEachChild(node, visit);
  };
  visit(tree);
  return found;
}

function* screens(dir: string): Generator<string> {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const at = join(dir, e.name);
    if (e.isDirectory()) yield* screens(at);
    else if (e.name.endsWith(".tsx")) yield at;
  }
}

const everywhere = ["app", "components"].flatMap((d) => [...screens(join(WEB, d))])
  .flatMap((file) => daysDrawnRaw(file, readFileSync(file, "utf8")).map((text) => `${relative(WEB, file)} ${text}`));

test("no screen draws a day as it is stored, in a cast, a variable or a sentence", () => {
  assert.deepEqual(everywhere.filter((at) => !(at in NOT_A_DAY)), [], "write it with formatDate (lib/dates/format), or say in NOT_A_DAY what it is");
});

test("what is excused is still drawn", () => {
  assert.deepEqual(Object.keys(NOT_A_DAY).filter((at) => !everywhere.includes(at)), []);
});

test("the reader follows a cast, a fallback, a choice and a template, and stops at a call", () => {
  const at = (jsx: string) => daysDrawnRaw("x.tsx", `const x = <p>${jsx}</p>;`);
  assert.deepEqual(at('{(r.transaction_date as string | null) ?? "—"}'), ["r.transaction_date"]);
  assert.deepEqual(at("as at {asOf}"), ["asOf"]);
  assert.deepEqual(at('{b.bill_date ? ` · ${b.bill_date}` : ""}'), ["b.bill_date"]);
  assert.deepEqual(at("{late && r.due_date}"), ["r.due_date"]);
  assert.deepEqual(at('{formatDate(r.due_date)}{r.due_date ? `by ${formatDate(r.due_date)}` : ""}<input value={r.due_date} />{r.amount}'), []);
});
