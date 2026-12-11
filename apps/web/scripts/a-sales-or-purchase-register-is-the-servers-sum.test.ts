// A client's sales register and purchase register (POST-A-681, migration 820) are the server's sums: the screen asks for them,
// shows them, and adds nothing up (CLAUDE.md: zero business logic in the frontend; the reporting rule puts the sum where the rows
// are). Reports lists and draws both.
//
//   node --experimental-strip-types --test scripts/a-sales-or-purchase-register-is-the-servers-sum.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const WEB = join(import.meta.dirname, "..");
const read = (rel: string) => readFileSync(join(WEB, rel), "utf8");

test("the register screen asks the server and adds nothing up", () => {
  const src = read("components/reports/DocumentRegisterReport.tsx");
  assert.match(src, /api\.accounting\.documentRegister\(kind, clientId, fy\)/);
  assert.match(src, /<FigureRow label=\{`FY \$\{register\.financial_year\}`\} f=\{register\.totals\} cols=\{cols\} \/>/, "the year's total is not the server's");
  // Comparing sets each year's own total side by side; no difference is worked out on the screen.
  assert.match(src, /\{formatPaise\(register\.totals\.total_paise\)\}<\/td>\n\s*<td[^>]*>\{formatPaise\(before\.totals\.total_paise\)\}/);
  assert.doesNotMatch(src, /total_paise\s*-\s*|-\s*[a-z.]*total_paise/, "the screen works out a difference itself");
  assert.match(src, /\{register\.covers\}/, "the screen does not say which documents are in it");
  assert.doesNotMatch(src, /\.reduce\(|_paise \+|\+ [a-z.]*_paise/, "the screen adds figures up itself");
  assert.doesNotMatch(src, /method: "(POST|PUT|PATCH|DELETE)"/);
});

test("the browser asks the register route by kind, client and year", () => {
  assert.match(read("lib/api/index.ts"),
    /documentRegister: \(kind: "sales" \| "purchases", clientId: string, fy: string\) => \{\n\s*const q = new URLSearchParams\(\{ client_id: clientId, fy \}\);\n\s*return request<ApiResp<DocumentRegister>>\(`\/api\/accounting\/registers\/\$\{kind\}\?\$\{q\}`\);/);
});

test("Reports lists both registers and draws each from the one screen", () => {
  const dir = read("lib/reports/clientReportDirectory.ts");
  for (const id of ["sales-register", "purchase-register"]) assert.match(dir, new RegExp(`id: "${id}"[^}]*href: "reports\\?report=${id}"`));
  const page = read("app/clients/[id]/reports/page.tsx");
  assert.match(page, /case "sales-register": body = <DocumentRegisterReport clientId=\{clientId\} kind="sales" \{\.\.\.fy\} \/>; break;/);
  assert.match(page, /case "purchase-register": body = <DocumentRegisterReport clientId=\{clientId\} kind="purchases" \{\.\.\.fy\} \/>; break;/);
});
