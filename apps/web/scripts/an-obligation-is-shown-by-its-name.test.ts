// node --experimental-strip-types --test scripts/an-obligation-is-shown-by-its-name.test.ts
//
// POST-A-687: the client's compliance calendar and the Upcoming list on its overview drew the stored key ("GSTR3B",
// "TDS_SALARY_DEPOSIT") where a CA expects a name. Both now name each obligation from the server's one list
// (GET /api/compliance/obligation-names, domain/compliance_names.py). This holds that neither draws the key as text again.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const SCREENS = ["app/clients/[id]/compliance/page.tsx", "app/clients/[id]/overview/page.tsx"];

for (const file of SCREENS) {
  test(`${file} names each obligation from the server's list`, () => {
    const src = readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
    assert.match(src, /getObligationNames\(/, "the screen does not read the server's list of names");
    // the key drawn as a JSX child or interpolated into shown text
    assert.doesNotMatch(src, /\{\s*\w+\??\.compliance_type\s*\}/, "an obligation's key is drawn as text");
    assert.doesNotMatch(src, /`\$\{\s*\w+\??\.compliance_type[^}]*\}/, "an obligation's key is put into a sentence");
  });
}
