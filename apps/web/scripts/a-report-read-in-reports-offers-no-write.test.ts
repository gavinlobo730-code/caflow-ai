// A screen drawn inside Reports to be read offers no write (the owner's rule of 11-12-2026, IST: every report opens inside
// Reports to be read, and is approved, filed or worked in its own section). The switch is one: AuthContext's ReadOnlyView,
// under which usePermissions().can answers no to every action but "read", so a screen's writes are hidden by the gates they
// already have. This holds the switch, the wrapper Reports draws a working screen in, and the gates the batch added where a
// write had none (the 26AS upload and reconciliation, each asking `income_tax` `compute` as its route does).
//
//   node --experimental-strip-types --test scripts/a-report-read-in-reports-offers-no-write.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const WEB = join(import.meta.dirname, "..");
const read = (rel: string) => readFileSync(join(WEB, rel), "utf8");

test("under ReadOnlyView a permission check answers no to every action but read", () => {
  const auth = read("lib/auth/AuthContext.tsx");
  assert.match(auth, /export const ReadOnlyView = createContext\(false\);/);
  assert.match(auth, /const readOnly = useContext\(ReadOnlyView\);/);
  assert.match(auth, /action === "read" && can\(resource, action\)/);
  assert.match(auth, /can: readOnly \? readOnlyCan : can/);
});

test("Reports draws TDS, the 26AS reconciliation and the saved computations read only, each with a link to where it is worked", () => {
  const page = read("app/clients/[id]/reports/page.tsx");
  for (const [id, inner, href] of [
    ["tds-workspace", "<TdsWorkspace embedded />", "compliance/tds"],
    ["26as", "<Form26ASRecon embedded />", "tax/26as"],
    ["computation", "<SavedComputations clientId={clientId} />", "tax/computation"],
  ]) {
    const at = page.indexOf(`case "${id}":`);
    assert.ok(at > 0, `Reports draws no "${id}"`);
    const body = page.slice(at, page.indexOf("break;", at));
    assert.match(body, /<ReadOnlyHere /, `${id} is not drawn read only`);
    assert.ok(body.includes(inner), `${id} does not draw ${inner}`);
    assert.ok(body.includes(`/clients/\${clientId}/${href}`), `${id} does not link to where it is worked`);
  }
  assert.match(read("components/reports/ReadOnlyHere.tsx"), /<ReadOnlyView\.Provider value=\{true\}>\{children\}<\/ReadOnlyView\.Provider>/);
});

test("a write the batch found ungated asks what its route asks, and a read-only TDS offers no demo filing", () => {
  const recon = read("components/tax/Form26ASRecon.tsx");
  assert.match(recon, /const mayCompute = usePermissions\(\)\.can\("income_tax", "compute"\);/);
  assert.match(recon, /\{mayCompute && <div className="flex gap-3">/, "Upload and Run Reconciliation are drawn without their gate");
  const tds = read("components/tds/TdsWorkspace.tsx");
  assert.match(tds, /r\.status === "ca_approved" && demoFlows\.includes\("tds"\) && !readOnly &&/);
  assert.match(tds, /const permissionsRead = permissionsResolved && !readOnly;/, "a read-only view would say a button is held back");
});
