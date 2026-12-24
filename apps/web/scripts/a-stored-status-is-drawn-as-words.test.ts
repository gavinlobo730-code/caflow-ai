/** A list prints `partially paid`, never `partially_paid` (24-12-2026): a status drawn straight from the row is a stored key, and `statusWords` is what makes it words. */
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { stripComments } from "./stripComments.ts";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const DRAWN_RAW = /(?<![=$\w(])\{(\w+)\.(status|match_status|filing_status)\}/g;

function* screens(dir: string): Generator<string> {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const at = join(dir, e.name);
    if (e.isDirectory()) yield* screens(at);
    else if (e.name.endsWith(".tsx")) yield at;
  }
}

test("no screen draws a stored status as it is stored", () => {
  const raw: string[] = [];
  let asked = 0;
  for (const dir of ["app", "components"]) {
    for (const file of screens(join(WEB, dir))) {
      const code = stripComments(readFileSync(file, "utf8"));
      asked += (code.match(/statusWords\(/g) ?? []).length;
      for (const m of code.matchAll(DRAWN_RAW)) raw.push(`${relative(WEB, file)}:${code.slice(0, m.index).split("\n").length} ${m[0]}`);
    }
  }
  assert.ok(asked > 30, "the scan no longer finds the statuses that are drawn");
  assert.deepEqual(raw, [], `draw it with statusWords (lib/text/statusWords):\n  ${raw.join("\n  ")}`);
});

test("the scan sees one drawn raw, and not one passed on or put in a sentence", () => {
  assert.ok("<span>{r.status}</span>".match(DRAWN_RAW));
  assert.equal("<StatusBadge status={r.status} />".match(DRAWN_RAW), null);
  assert.equal("`cannot send a ${inv.status} invoice`".match(DRAWN_RAW), null);
});
