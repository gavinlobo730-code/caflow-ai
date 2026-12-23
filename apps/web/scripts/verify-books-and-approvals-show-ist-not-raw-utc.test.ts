/**
 * The Verify Books run-history chips and the Approvals "Posted At" column
 * rendered raw UTC timestamps with `String(x).slice(0, 16).replace("T", " ")`
 * and no timezone label (apex-accounting-reports-18) — silently showing the
 * wrong calendar DATE for anything in the 00:00-05:30 IST window.
 *
 * THE RULE
 *
 *   Neither `j.posted_at` nor `r.started_at` is ever formatted with the raw
 *   slice-and-replace; both go through `formatIstLabelled`.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// Verify Books moved out of the client Accounting page into its own file, unchanged, and opens in Reports (11-12-2026, IST); the
// Approvals queue stays on the Accounting page. Both are read.
const FILES = [join(import.meta.dirname, "..", "app/clients/[id]/accounting/page.tsx"), join(import.meta.dirname, "..", "components/accounting/books/VerifyBooks.tsx")];

function code(src: string): string {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .split("\n")
    .map((l) => l.replace(/\/\/.*$/, ""))
    .join("\n");
}

test("no raw slice(0, 16).replace(\"T\", \" \") timestamp formatting remains", () => {
  const src = code(FILES.map((f) => readFileSync(f, "utf8")).join("\n"));
  assert.doesNotMatch(
    src, /\.slice\(0,\s*16\)\.replace\(\s*"T"\s*,\s*" "\s*\)/,
    "a raw UTC timestamp slice with no timezone conversion or label reintroduces " +
    "apex-accounting-reports-18: it silently shows the wrong calendar date from " +
    "18:30 to 24:00 UTC (00:00-05:30 IST).",
  );
});

test("the Approvals Posted At column uses formatIstLabelled", () => {
  const src = code(FILES.map((f) => readFileSync(f, "utf8")).join("\n"));
  assert.match(src, /formatIstLabelled\(j\.posted_at\)/);
});

test("the Verify Books run-history chip uses formatIstLabelled", () => {
  const src = code(FILES.map((f) => readFileSync(f, "utf8")).join("\n"));
  assert.match(src, /formatIstLabelled\(r\.started_at\)/);
});

test("formatIstLabelled is imported from the shared helper", () => {
  const src = code(FILES.map((f) => readFileSync(f, "utf8")).join("\n"));
  assert.match(src, /import \{ formatIstLabelled \} from "@\/lib\/dates\/formatIst"/);
});

// THE SAME DEFECT WITH THE CLOCK (POST-A-780, 23-12-2026). The audit log printed `created_at.slice(11, 16)` under an Indian date: the UTC time of
// day, five and a half hours behind, on the one screen kept as evidence of when a thing was done. The rule is over every screen: a stored stamp's
// time of day is shown through `lib/dates/format` (or `formatIst`), and never cut out of the text.
function sources(dir: string): string[] {
  return readdirSync(join(import.meta.dirname, "..", dir), { withFileTypes: true }).flatMap((e) => {
    const rel = `${dir}/${e.name}`;
    return e.isDirectory() ? sources(rel) : /\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [rel] : [];
  });
}

const CUT_CLOCK = /\.(?:slice|substring|substr)\(\s*11\s*[,)]|\.split\(\s*["']T["']\s*\)\s*\[1\]|\.(?:slice|substring)\(\s*0\s*,\s*1[69]\s*\)\s*\.replace\(\s*["']T["']/;

test("no screen cuts the time of day out of a stored stamp", () => {
  const files = ["app", "components", "lib"].flatMap(sources);
  assert.ok(files.length > 500, "the scan found almost nothing, so it is not reading the tree");
  const cut = files.filter((f) => CUT_CLOCK.test(code(readFileSync(join(import.meta.dirname, "..", f), "utf8"))));
  assert.deepEqual(cut, [], "a stored stamp is UTC: show it with formatTime, formatDateTime or formatIstLabelled");
  assert.ok(CUT_CLOCK.test('row.created_at.slice(11, 16)') && CUT_CLOCK.test('x.slice(0, 16).replace("T", " ")'), "the rule no longer sees what it is for");
});
