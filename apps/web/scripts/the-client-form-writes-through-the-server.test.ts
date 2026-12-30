// THE BROWSER WRITES NO CLIENT AND NO CUSTOMER ITSELF: THE FORM, THE IMPORT AND THE ON/OFF SWITCH GO THROUGH THE SERVER.
//
// WHAT WAS WRONG (POST-A-619, found 4-12-2026, built 12-12-2026, IST). The client form created and edited `clients`
// over PostgREST, the client import inserted each row the same way, and the Sales page switched a customer off and on
// by writing `customers.is_active`. rbac() and the person's own permission grid never ran on any of them; the server
// never checked a client's PAN or GSTIN check digit; and an edit that switched the GST filing frequency left the
// compliance calendar on the old frequency, which the server's edit reconciles. The server's rules for the door are held
// by apps/api/tests/test_the_client_form_writes_through_the_server.py; this holds that the browser uses it.
//
// Run with: node --experimental-strip-types --test scripts/the-client-form-writes-through-the-server.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { stripComments } from "./stripComments.ts";
import { withoutTypes } from "./withoutTypes.ts";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string) => stripComments(withoutTypes(fs.readFileSync(path.join(WEB, rel), "utf8")));

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name === "node_modules" || e.name.startsWith(".") || e.name === "out" || e.name === "scripts") continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.(ts|tsx)$/.test(e.name) && !/\.test\.tsx?$/.test(e.name)) out.push(p);
  }
  return out;
}

test("no screen writes clients or customers over PostgREST", () => {
  const offenders: string[] = [];
  const files = ["app", "components", "lib"].flatMap((d) => walk(path.join(WEB, d)));
  assert.ok(files.length > 300, "the scan stopped seeing the app");
  for (const file of files) {
    const src = stripComments(withoutTypes(fs.readFileSync(file, "utf8")));
    for (const m of src.matchAll(/\.from\(\s*"(clients|customers)"\s*\)/g)) {
      const at = m.index ?? 0;
      const end = src.indexOf(";", at);
      const chain = src.slice(at, end === -1 ? at + 600 : Math.min(end, at + 1500));
      if (/\.(insert|update|upsert|delete)\(/.test(chain)) offenders.push(`${path.relative(WEB, file)} writes ${m[1]}`);
    }
  }
  assert.deepEqual(offenders, [], "a client or a customer is written through the server, never by the browser");
});

test("the client form's create and edit, and the client import, call the server's client doors", () => {
  const data = read("lib/data/clients.ts");
  const create = data.slice(data.indexOf("export async function createClient"), data.indexOf("export async function updateClient"));
  const update = data.slice(data.indexOf("export async function updateClient"), data.indexOf("export async function getClient("));
  assert.match(create, /api\.clients\.create\(input\)/);
  assert.match(update, /api\.clients\.update\(id, input\)/);
  const page = read("app/clients/page.tsx");
  const importer = page.slice(page.indexOf("async function handleClientImport"), page.indexOf("return { imported, errors };"));
  assert.match(importer, /api\.clients\.create\(/, "each imported row is created by the server");
  assert.match(importer, /catch \(e\)/, "a row the server refuses is reported and the others still go");
});

test("the customer on/off switch calls the server's customer edit", () => {
  const sales = read("components/sales/SalesCustomers.tsx");
  assert.equal((sales.match(/api\.customers\.setActive\(/g) ?? []).length, 2, "both the switch off and the switch on");
  const client = read("lib/api/index.ts");
  assert.match(client, /setActive: \(customerId: string, active: boolean\) =>[\s\S]{0,200}method: "PATCH", body: JSON\.stringify\(\{ is_active: active \}\)/);
});
