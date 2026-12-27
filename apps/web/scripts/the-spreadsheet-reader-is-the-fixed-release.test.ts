/**
 * The spreadsheet library is the publisher's fixed release, from the file kept in this repository (POST-A-174).
 *
 * The registry's last version, 0.18.5, has two published weaknesses in reading a file somebody else made (CVE-2023-30533, fixed in 0.19.3, and
 * CVE-2024-22363, fixed in 0.20.2), and `CsvImportModal` reads workbooks people upload. `pnpm add xlsx` would quietly bring that version back.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import * as XLSX from "xlsx";

const ROOT = join(import.meta.dirname, "..");
const read = (p: string) => readFileSync(join(ROOT, p), "utf8");
const FILE = "vendor/xlsx-0.20.3.tgz";

test("what is installed is at least the release that fixed both weaknesses", () => {
  const [major, minor, patch] = XLSX.version.split(".").map(Number);
  assert.ok(major > 0 || minor > 20 || (minor === 20 && patch >= 2), `xlsx ${XLSX.version}`);
});

test("it is asked for by the file kept here, and the lock file holds that file's own hash", () => {
  assert.equal(JSON.parse(read("package.json")).dependencies.xlsx, `file:${FILE}`);
  const hash = createHash("sha512").update(readFileSync(join(ROOT, FILE))).digest("base64");
  assert.ok(read("pnpm-lock.yaml").includes(`  xlsx@file:${FILE}:\n    resolution: {integrity: sha512-${hash},`), "the lock file does not hold the hash of the file");
  assert.doesNotMatch(read("pnpm-lock.yaml"), /xlsx@0\.18/);
});

test("a workbook that names __proto__ as a comment's cell changes nothing outside itself", () => {
  // The weakness of CVE-2023-30533 in one file: a comment whose cell reference is `__proto__`.
  const ws = XLSX.utils.aoa_to_sheet([["a"], ["b"]]);
  XLSX.utils.cell_add_comment(ws.A1, "note", "author");
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "S");
  const zip = XLSX.CFB.read(XLSX.write(wb, { type: "buffer", bookType: "xlsx" }), { type: "buffer" });
  let poisoned = 0;
  zip.FileIndex.forEach((f) => {
    const text = Buffer.from((f.content ?? []) as Uint8Array).toString("utf8");
    if (!text.includes('ref="A1"') || !text.includes("<comment")) return;
    f.content = Buffer.from(text.replace(/<comment ref="A1"/, '<comment ref="__proto__"')) as unknown as typeof f.content;
    poisoned += 1;
  });
  assert.equal(poisoned, 1, "the comment part was not found, so nothing was tried");
  const bytes = XLSX.CFB.write(zip, { type: "buffer", fileType: "zip" }) as Buffer;
  try { XLSX.read(bytes, { type: "buffer" }); } catch { /* refusing the file is as good as reading it safely */ }
  assert.equal(({} as Record<string, unknown>).c, undefined);
  assert.equal(({} as Record<string, unknown>).t, undefined);
});
