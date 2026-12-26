/**
 * No screen writes "AY " or "Assessment Year " in front of a year it was handed (POST-A-870).
 *
 * The Income-tax Act 2025 has a tax year and no assessment year, so the stored label "2027-28" is read as "tax year 2026-27". One
 * function words it (`lib/income-tax/assessmentYear`), and a screen that writes its own prefix brings the old name back for the
 * years that no longer have one.
 */
import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const WEB = join(import.meta.dirname, "..");
const OWN_PREFIX = /(?:\bAY|\bA\.Y\.|[Aa]ssessment [Yy]ear)\s+\$?\{/;

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (name === "node_modules" || name.startsWith(".")) return [];
    if (statSync(path).isDirectory()) return files(path);
    return /\.tsx?$/.test(name) && !/\.test\.ts$/.test(name) ? [path] : [];
  });
}

const withoutComments = (s: string) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

test("the rule sees the spellings it forbids", () => {
  for (const bad of ["<p>AY {f.assessment_year}</p>", "`filed for AY ${ay}`", "Assessment Year {ay}"]) assert.match(bad, OWN_PREFIX);
  assert.doesNotMatch("{returnYearText(ay)}", OWN_PREFIX);
});

test("no screen puts its own prefix on a return's year", () => {
  const all = ["app", "components", "lib"].flatMap((d) => files(join(WEB, d)));
  assert.ok(all.length > 500);
  const found = all.filter((p) => relative(WEB, p) !== "lib/income-tax/assessmentYear.ts" && OWN_PREFIX.test(withoutComments(readFileSync(p, "utf8"))));
  assert.deepEqual(found.map((p) => relative(WEB, p)), []);
});
