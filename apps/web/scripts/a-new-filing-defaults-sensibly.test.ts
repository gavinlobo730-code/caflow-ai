// The New Filing modal on app/clients/[id]/tax/filing/page.tsx.
//
// Run with:
//   node --experimental-strip-types --test scripts/a-new-filing-defaults-sensibly.test.ts
//
// WHAT IT STARTS ON:
//
// (1) NO FORM AND NO KIND OF RETURN. `form` was "ITR-6" for every client, then
//     a form resolved from the entity type (ITR-3 for every individual, ITR-2
//     for every HUF), which is a guess at what the client's income holds
//     (POST-A-998). Both boxes ask now, and the server refuses a form the year's
//     own rule shuts the client out of.
//
// (2) `fy` DEFAULTED TO FY_OPTIONS[0], the CURRENTLY RUNNING year —
//     `financialYearChoicesAround` sorts descending, so [0] is a year not
//     yet over and [1] is the one that just closed on 31 March, which is
//     the one a CA opening this screen to file a return is actually about
//     to file for.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.join(import.meta.dirname, "..");
const PAGE = "app/clients/[id]/tax/filing/page.tsx";

function code(rel: string): string {
  return fs.readFileSync(path.join(ROOT, rel), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

test("the default financial year is the one that just closed, not the one still running", () => {
  const src = code(PAGE);
  assert.match(src, /useState\(FY_OPTIONS\[1\] \?\? FY_OPTIONS\[0\]\)/,
    "fy must default to FY_OPTIONS[1] (the closed year), falling back to [0] only if the list is too short");
  // NEGATIVE CONTROL: the old default.
  assert.doesNotMatch(src, /useState\(FY_OPTIONS\[0\]\)/,
    "the currently-running year must no longer be the default");
});

test("a new filing starts on no form and no kind of return, and asks for both", () => {
  const src = code(PAGE);
  // It started on ITR-3 for every individual and ITR-2 for every HUF (POST-A-998): which of them a person files turns on their income, and the product had not asked.
  assert.match(src, /const \[form, setForm\] = useState\(""\)/);
  assert.match(src, /const \[kind, setKind\] = useState\(""\)/);
  assert.match(src, /if \(!form\) \{ setCreateError\(/);
  assert.match(src, /if \(!kind\) \{ setCreateError\(/);
});
