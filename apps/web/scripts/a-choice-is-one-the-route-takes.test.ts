/**
 * NO SCREEN TELLS THE TYPE CHECKER THAT A CHOICE IS ONE THE ROUTE TAKES (POST-A-033).
 * Run with: node --experimental-strip-types --test scripts/a-choice-is-one-the-route-takes.test.ts
 *
 * `kind: form.kind as Body<"POST …">["kind"]` compiles whatever the drop-down offers, so a word the route has never heard of is refused by the server on the day
 * somebody chooses it, and never before. The list a screen offers is typed as what the route takes (`const KINDS: readonly Body<"…">["kind"][] = […]`), or the
 * served list is, and the choice is read back out of it (`lib/forms/oneOf`). A place that has to say it anyway is named here with its reason.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { globSync, readFileSync } from "node:fs";
import path from "node:path";

const WEB = path.join(import.meta.dirname, "..");
/** file -> how many, and why. */
const SAID_ANYWAY: Record<string, [number, string]> = {
  "app/clients/page.tsx": [2, "what a person typed in a spreadsheet: the server judges each row, and its sentence is shown against the row"],
};
const TOLD = /\bas\s+(?:unknown\s+as\s+)?Body</g;

test("a choice is read out of a list the route's own type holds", () => {
  const found: Record<string, number> = {};
  const files = globSync("{app,components,lib}/**/*.{ts,tsx}", { cwd: WEB }).filter((f) => !/\.test\.tsx?$/.test(f));
  assert.ok(files.length > 800, `only ${files.length} files were read: the finder has gone blind`);
  for (const file of files) {
    const count = [...readFileSync(path.join(WEB, file), "utf8").matchAll(TOLD)].length;
    if (count) found[file] = count;
  }
  assert.deepEqual(found, Object.fromEntries(Object.entries(SAID_ANYWAY).map(([file, [count]]) => [file, count])));
});

test("the finder sees both ways of saying it", () => {
  assert.equal([...'kind: a as Body<"POST /x">["kind"], b as unknown as Body<"POST /y">'.matchAll(TOLD)].length, 2);
  assert.equal([..."const KINDS: readonly Body<\"POST /x\">[\"kind\"][] = [];".matchAll(TOLD)].length, 0);
});
