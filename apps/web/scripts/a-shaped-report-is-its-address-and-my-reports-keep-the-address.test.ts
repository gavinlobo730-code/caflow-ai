// "Shape this report" and "My reports" (POST-A-707, named by the owner on 11-12-2026, IST). A shaped report is its ADDRESS:
// the shape (columns, grouping, the year before beside it) is read from the address and written back to it, so a shaped
// report can be linked, opened in a new tab and saved. A saved report keeps that address under a name, in this browser like the
// stars, and never a figure or a year: opening it asks the server for the report again on the year being looked at.
//
//   node --experimental-strip-types --test scripts/a-shaped-report-is-its-address-and-my-reports-keep-the-address.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const WEB = join(import.meta.dirname, "..");
const read = (rel: string) => readFileSync(join(WEB, rel), "utf8");

test("the register reads its shape from the address and writes it back there", () => {
  const src = read("components/reports/DocumentRegisterReport.tsx");
  assert.match(src, /const shape = readRegisterShape\(params\);/);
  assert.match(src, /router\.replace\(`\?\$\{writeRegisterShape\(new URLSearchParams\(params\.toString\(\)\), next\)\.toString\(\)\}`, \{ scroll: false \}\)/);
  assert.match(src, /aria-label="Shape this report"/, "the panel is not named");
  assert.match(src, /const before = useRegister\(kind, clientId, shape\.compare \? previousYear : null\);/, "the year before is not the server's register");
});

test("every report's heading can save it under My reports, and what is saved is its shape", () => {
  const frame = read("components/reports/ReportsFrame.tsx");
  assert.match(frame, /actions=\{<>\{actions\}<SaveUnderMyReports report=\{id\} shape=\{shape\} \/><\/>\}/);
  assert.match(frame, /const shape = shapeQuery\(useSearchParams\(\) \?\? new URLSearchParams\(\)\);/);
  assert.match(frame, /saveMyReport\(\{ id, name: name\.trim\(\), report, query: shape \}\);/);
  assert.match(frame, /Kept in this browser, for you\. It opens on the year you are looking at\./, "the save does not say where it is kept");
  assert.match(frame, /\{ id: "my-reports", label: "My reports", icon: Bookmark,/);
  assert.match(frame, /window\.localStorage\.setItem\(myKey, JSON\.stringify\(next\)\)/);
  assert.match(frame, /Both are kept in this browser, for you, and apply to every client\./, "the home does not say where saved reports are kept");
});

test("a saved report never keeps a year or a figure", () => {
  const lib = read("lib/reports/myReports.ts");
  assert.match(lib, /if \(k !== "report" && k !== "fy" && k !== "view"\) q\.append\(k, v\);/);
  assert.doesNotMatch(lib, /_paise/);
});
