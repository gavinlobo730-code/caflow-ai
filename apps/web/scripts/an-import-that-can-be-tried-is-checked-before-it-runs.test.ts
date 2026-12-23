/**
 * An import whose endpoint can judge a file without writing it is asked before the CA presses Import (POST-B-300).
 *
 * The three endpoints took `dry_run` from the start and no screen sent it, so what the server would refuse, and what was already on the
 * books, was learned only from the report afterwards. The rule is over the endpoints, not a list of screens: a door the client offers
 * `dry_run` on for a spreadsheet of rows it takes PART of must be asked by the screen that sends it. The two payroll imports are apart on
 * purpose: they refuse the whole file on one bad row and write nothing, so pressing Import is itself the check.
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.join(import.meta.dirname, "..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");
const SCREENS: Record<string, string> = {
  "components/accounting/VoucherImport.tsx": "dry_run: true",
  "components/accounting/OpeningBalancesTab.tsx": "dry_run: true",
  "components/fixed-assets/OpeningRegisterImport.tsx": "dry_run: dryRun",
};

test("each import that takes part of a file asks the server before it writes", () => {
  for (const [file, says] of Object.entries(SCREENS)) {
    const src = read(file);
    assert.ok(src.includes(says), `${file} does not ask without writing`);
    assert.match(src, /<CsvImportModal[\s\S]*?onCheck=\{[\s\S]*?onImport=\{/, `${file} does not hand the dialog its check`);
  }
});

test("the dialog asks when the preview opens, holds Import while it waits, and an unanswered check does not stop the import", () => {
  const src = read("components/CsvImportModal.tsx");
  assert.match(src, /if \(step === "preview"\) void askTheServer\(rows\);/);
  assert.match(src, /disabled=\{asked\.asking\}/);
  assert.match(src, /const willAdd = counts \? counts\.new \+ counts\.unanswered : validCount;/);
  assert.match(src, /You can still import: the server judges every row again/);
  assert.match(src, /if \(!verdict\) return <span className="text-state-ready">✓ OK<\/span>;/, "the plain OK is only for an import nobody could ask about");
});
