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

test("a write the batch found ungated asks what its route asks, and the TDS screen offers no demo filing at all", () => {
  const recon = read("components/tax/Form26ASRecon.tsx");
  assert.match(recon, /const mayCompute = usePermissions\(\)\.can\("income_tax", "compute"\);/);
  assert.match(recon, /\{mayCompute && <div className="flex gap-3">/, "Upload and Run Reconciliation are drawn without their gate");
  const tds = read("components/tds/TdsWorkspace.tsx");
  // The TDS walk-through was retired on 16-12-2026 (POST-A-476): no software can file a TDS statement, so no view offers one, read only or not.
  assert.doesNotMatch(tds, /FilingDemoWizard|demoFlows|fetchFilingDemoCapabilities/, "the TDS screen still offers a filing walk-through");
  assert.match(tds, /const permissionsRead = permissionsResolved && !readOnly;/, "a read-only view would say a button is held back");
});

test("Reports draws the AIS review, section 32 and the bridge read only, linked to the client's Tax, and the 43B(h) working", () => {
  const page = read("app/clients/[id]/reports/page.tsx");
  for (const [id, inner] of [
    ["ais", "<AisReview clientId={clientId} />"],
    ["section-32", "<Section32Depreciation clientId={clientId} />"],
    ["book-to-tax", "<BookToTaxBridge clientId={clientId} />"],
  ]) {
    const at = page.indexOf(`case "${id}":`);
    assert.ok(at > 0, `Reports draws no "${id}"`);
    const body = page.slice(at, page.indexOf("break;", at));
    assert.match(body, /<ReadOnlyHere /, `${id} is not drawn read only`);
    assert.ok(body.includes(inner), `${id} does not draw ${inner}`);
    assert.ok(body.includes(`/clients/\${clientId}/tax?tool=${id}`), `${id} does not link to the client's Tax`);
  }
  // It writes nothing: its one box is the bank rate the working is computed at, and nothing is kept.
  assert.match(page, /case "msme-43bh": body = <Msme43bh clientId=\{clientId\} \{\.\.\.fy\} \/>; break;/);
});

test("every write on the three moved screens asks income_tax compute, the permission its route asks", () => {
  for (const [file, writes] of [
    ["components/tax/AisReview.tsx", [
      /\{mayCompute && \(\n\s*<div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">/,  // the upload
      /\{!mayCompute \? \([\s\S]{0,300}?<input aria-label=\{`Books figure/,
      /\{mayCompute && \(\n\s*<div>\n\s*<Button variant="plain" size="none"\n\s*onClick=\{\(\) => \{ setBooks/,      // mark and explain
      /\{!mayCompute \? \([\s\S]{0,300}?<input aria-label=\{`Why the difference/,
      /\{mayCompute && line\.source === "manual" && \(/,                                                           // remove a line
      /\{mayCompute && \(\n\s*<div className="px-5 py-4 border-t border-ps-border">/,                               // add a line
    ]],
    ["components/tax/Section32Depreciation.tsx", [
      /actions=\{mayCompute \? addBlock : undefined\}/,
      /\{fixedClientId && mayCompute && <div className="ml-auto">\{addBlock\}<\/div>\}/,
      /\{mayCompute && \(\n\s*<div className="flex gap-2 flex-shrink-0">/,                                         // 32(1)(iia)
      /\{!mayCompute \? \([\s\S]{0,700}?<select/,                                                                    // the row
      /\{showAdd && mayCompute && \(/,
    ]],
    ["components/tax/BookToTaxBridge.tsx", [/\{clientId && mayCompute && \(\n\s*<Card>/]],
  ] as const) {
    const src = read(file);
    assert.match(src, /const mayCompute = usePermissions\(\)\.can\("income_tax", "compute"\);/, `${file} asks no permission`);
    for (const write of writes) assert.match(src, write, `${file}: a write is drawn without its gate (${write.source.slice(0, 60)})`);
  }
});

test("a client's Tax draws every firm tool for that client, and its list and landing page link to them there", () => {
  const dir = read("lib/tax/clientTaxDirectory.ts");
  const drawn = dir.match(/TOOLS_DRAWN_IN_CLIENT_TAX: readonly string\[\] = \[([^\]]*)\]/);
  assert.ok(drawn, "no list of the tools a client's Tax draws");
  const ids = [...drawn![1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
  const firmTools = [...dir.slice(dir.indexOf("export const FIRM_TOOLS"), dir.indexOf("];", dir.indexOf("export const FIRM_TOOLS"))).matchAll(/id: "([a-z0-9-]+)"/g)].map((m) => m[1]);
  assert.deepEqual([...ids].sort(), [...firmTools].sort(), "a firm tool is not drawn in the client's Tax");
  const landing = read("app/clients/[id]/tax/page.tsx");
  for (const id of ids) assert.match(landing, new RegExp(`"?${id}"?: dynamic\\(`), `the client's Tax cannot draw ${id}`);
  assert.match(landing, /href=\{firmToolHref\(clientId, tool\)\}/);
  const frame = read("components/tax/TaxFrame.tsx");
  assert.match(frame, /href: firmToolHref\(clientId, firm\), elsewhere: inHere \? null : "Income Tax"/);
  assert.match(frame, /taxToolAt\(usePathname\(\) \?\? "", useSearchParams\(\)\)/, "the list would not mark a drawn tool as open");
});

test("Reports draws the payroll reports from the Payroll screen's own code, the two with writes read only", () => {
  const page = read("app/clients/[id]/reports/page.tsx");
  // The salary register and the statutory summary are the Payroll screen's own tabs, which only read and download.
  assert.match(page, /import\("@\/components\/payroll\/PayrollWorkspace"\)\.then\(\(m\) => m\.ReportsTab\)/);
  assert.match(page, /import\("@\/components\/payroll\/PayrollWorkspace"\)\.then\(\(m\) => m\.StatutoryTab\)/);
  assert.match(page, /case "salary-register": body = <PayrollSalaryRegister clientId=\{clientId\} \/>; break;/);
  assert.match(page, /case "payroll-statutory": body = <PayrollStatutory clientId=\{clientId\} \/>; break;/);
  assert.match(page, /case "payroll-review": body = <MonthlyReviewReport clientId=\{clientId\} \/>; break;/);
  for (const [id, inner, href] of [
    ["bonus-register", "<BonusRegister clientId={clientId} />", "payroll?tab=bonus"],
    ["payroll-outputs", "<PayrollOutputs clientId={clientId} />", "payroll?tab=outputs"],
  ]) {
    const at = page.indexOf(`case "${id}":`);
    assert.ok(at > 0, `Reports draws no "${id}"`);
    const body = page.slice(at, page.indexOf("break;", at));
    assert.match(body, /<ReadOnlyHere /, `${id} is not drawn read only`);
    assert.ok(body.includes(inner), `${id} does not draw ${inner}`);
    assert.ok(body.includes(`/clients/\${clientId}/${href}`), `${id} does not link to where it is worked`);
  }
  assert.match(read("app/clients/[id]/payroll/page.tsx"), /export \{ default \} from "@\/components\/payroll\/PayrollWorkspace";/);
  for (const tab of ["StatutoryTab", "OutputsTab", "ReportsTab"]) assert.match(read("components/payroll/PayrollWorkspace.tsx"), new RegExp(`\nexport function ${tab}\\(`));
});

test("the bonus declaration and the salary TDS certificates offer each write to whoever its route lets do it", () => {
  const bonus = read("components/payroll/BonusRegister.tsx");
  assert.match(bonus, /const mayRecord = usePermissions\(\)\.can\("payroll", "write"\);/);
  assert.match(bonus, /\{mayRecord && \(\n\s*<button onClick=\{\(\) => setEditing/);
  assert.match(bonus, /\{editing && mayRecord && \(/);
  const certs = read("components/payroll/SalaryTdsCertificatesPanel.tsx");
  assert.match(certs, /const mayWrite = can\("payroll", "write"\);/);
  assert.match(certs, /const mayShow = can\("payroll", "finalize"\);/);
  assert.match(certs, /\{mayWrite && \(\n\s*<Button type="button" size="sm" variant="outline" disabled=\{busy\}\n\s*onClick=\{\(\) => fileInput/);
  assert.match(certs, /\{mayShow && \(\n\s*<Button type="button" size="sm" disabled=\{busy \|\| showable\.length === 0\}/);
  assert.match(certs, /\{r\.status === "held" && mayWrite \? \(\n\s*<select/);
  assert.match(certs, /\{r\.status === "shown" && mayShow && \(/);
  assert.match(certs, /\{r\.status === "held" && mayWrite && \(/);
});

test("Reports draws the stock register, the fixed-asset reports and the year-end list, those with writes read only", () => {
  const page = read("app/clients/[id]/reports/page.tsx");
  assert.match(page, /case "stock": body = <StockPositionReport clientId=\{clientId\} \/>; break;/);
  assert.match(page, /case "asset-movement":[\s\S]{0,400}?<AssetMovementReports clientId=\{clientId\} financialYear=\{financialYear\} \/>/);
  for (const [id, inner, href] of [
    ["asset-register", "<AssetRegister clientId={clientId} />", "fixed-assets?tab=register"],
    ["depreciation", "<AssetDepreciation clientId={clientId} />", "fixed-assets?tab=depreciation"],
    ["asset-verification", "<AssetVerification clientId={clientId} />", "fixed-assets?tab=verification"],
    ["year-end", "<YearEndEngagements />", "year-end"],
  ]) {
    const at = page.indexOf(`case "${id}":`);
    assert.ok(at > 0, `Reports draws no "${id}"`);
    const body = page.slice(at, page.indexOf("break;", at));
    assert.match(body, /<ReadOnlyHere /, `${id} is not drawn read only`);
    assert.ok(body.includes(inner), `${id} does not draw ${inner}`);
    assert.ok(body.includes(`/clients/\${clientId}/${href}`), `${id} does not link to where it is worked`);
  }
  // The stock register is the server's position as at a date, and only reads.
  const stock = read("components/inventory/StockPositionReport.tsx");
  assert.match(stock, /api\.inventory\.stockSummary\(params\)/);
  assert.doesNotMatch(stock, /method: "(POST|PUT|PATCH|DELETE)"/);
  assert.match(stock, /formatPaise\(position\.total_value_paise\)/, "the total must be the server's");
  // A new engagement asks what its route asks.
  const ye = read("components/year-end/YearEndEngagements.tsx");
  assert.match(ye, /const mayCreate = usePermissions\(\)\.can\("year_end", "write"\);/);
  assert.match(ye, /\{mayCreate && \(\n\s*<button\n\s*onClick=\{\(\) => setShowCreate\(true\)\}/);
  assert.match(ye, /\{showCreate && mayCreate && \(/);
});

test("the ledger of an account, the related party transactions and the s.185 loans open inside Reports, reading only", () => {
  const page = read("app/clients/[id]/reports/page.tsx");
  assert.match(page, /case "ledger": body = <AccountLedger clientId=\{clientId\} financialYear=\{financialYear\} \/>; break;/);
  assert.match(page, /<LedgerDrillDown inline accounts=\{accounts\}/, "the ledger is not drawn in the page");
  // Drawn in the page it reads only: the account's Edit belongs to the modal.
  const ledger = read("components/accounting/books/LedgerDrillDown.tsx");
  assert.match(ledger, /if \(inline\) return <div className="space-y-3">\{body\}<\/div>;/);
  const modalAt = ledger.indexOf("<Modal title=");
  assert.ok(modalAt > ledger.indexOf("if (inline) return"), "the Edit button would be drawn in the page");
  assert.ok(ledger.indexOf("setEditing(true)") > modalAt, "Edit is offered outside the modal");
  for (const [id, part] of [["related-parties", "transactions"], ["section-185", "section-185"]]) {
    const at = page.indexOf(`case "${id}":`);
    assert.ok(at > 0, `Reports draws no "${id}"`);
    const body = page.slice(at, page.indexOf("break;", at));
    assert.match(body, /<ReadOnlyHere /, `${id} is not drawn read only`);
    assert.ok(body.includes(`<RelatedPartyReport clientId={clientId} part="${part}" />`));
    assert.ok(body.includes("/clients/${clientId}/relationships"), `${id} does not link to Related Parties`);
  }
  // One card, drawn by the page and by Reports: the page passes its Link Entity, Reports passes none.
  assert.match(read("app/clients/[id]/relationships/page.tsx"),
    /<RelatedPartyDisclosureCard note=\{note\} onLinkEntity=\{\(\) => setAddRoleModal\(true\)\} \/>/);
  const card = read("components/related-parties/RelatedPartyDisclosure.tsx");
  assert.match(card, /onLinkEntity \? \(/, "the Link Entity action is drawn without the page's say-so");
  assert.doesNotMatch(card, /method: "(POST|PUT|PATCH|DELETE)"/);
});

test("profit and loss by cost centre is drawn read only, its writes gated, and the e-way bill register only reads", () => {
  const page = read("app/clients/[id]/reports/page.tsx");
  const at = page.indexOf('case "cost-centres":');
  assert.ok(at > 0, "Reports draws no cost-centre report");
  const body = page.slice(at, page.indexOf("break;", at));
  assert.match(body, /<ReadOnlyHere /);
  assert.ok(body.includes("<CostCentresReport clientId={clientId} financialYear={financialYear} />"));
  assert.ok(body.includes("/clients/${clientId}/accounting?tab=cost-centres"));
  const centres = read("components/accounting/CostCentresTab.tsx");
  assert.match(centres, /const mayWrite = usePermissions\(\)\.can\("accounting", "write"\);/);
  assert.match(centres, /\{mayWrite && \(\n\s*<button\n\s*onClick=\{\(\) => setAdding/, "New cost centre is drawn without its gate");
  assert.match(centres, /\{adding && mayWrite && \(/);
  assert.match(centres, /\{mayWrite && \(\n\s*<Button variant="plain" size="none" spinner=\{false\}\n\s*onClick=\{\(\) => retire\(c\)\}/, "Retire is drawn without its gate");
  assert.match(page, /case "eway-bills": body = <EwayBillRegister clientId=\{clientId\} \/>; break;/);
  const eway = read("components/gst/EwayBillRegister.tsx");
  assert.match(eway, /api\.ewayBill\.records\(clientId, limit\)/);
  assert.match(eway, /<ListWindowNotice hasMore=\{win\.has_more\}/, "a register that stops at a number must say it stopped");
  assert.doesNotMatch(eway, /method: "(POST|PUT|PATCH|DELETE)"/);
});
