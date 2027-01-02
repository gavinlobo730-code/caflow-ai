// THE MONEY EDITORS ARE DRIVEN IN A BROWSER, NIGHTLY, AND NOTHING WAITS ON IT (PRE-A-015).
//   node --experimental-strip-types --test scripts/the-money-editors-are-driven-in-a-browser.test.ts
//
// ─────────────────────────────────────────────────────────────────────────────
// WHY THIS FILE EXISTS
// ─────────────────────────────────────────────────────────────────────────────
// Every guard for the money editors (the repeat-click guard, the row keyboard, the unsent drafts, the typed
// dates) is a SOURCE guard, and CLAUDE.md says at each of them that nothing was clicked because there is no
// browser. `scripts/driveMoneyEditors.mjs` is the browser: it serves the smoke build, signs in, and drives the
// editors a CA posts money through, and the first time it ran it found eight places where two clicks in one tick
// sent two requests (the Issue of an invoice and of each kind of note, the Receive of a bill, the Delete Draft of
// an invoice and of a bill) and a reversal reason the screen collected and threw away. All eight had passed
// every source guard.
//
// This file needs no Chromium and cannot tell whether the drive PASSES. What it holds is that the drive can
// neither be quietly removed nor quietly stop looking at what it was written to look at:
//
//   1. it is wired into the nightly workflow, after the walk and on the same build, runs even when the walk
//      failed, leaves its report whatever happened, and is not a trigger of its own, a required check, or a
//      reason for Playwright to join the package;
//   2. `pnpm test` can never pick it up (node's runner takes any `*.test.*`, `test-*` file or `test` directory);
//   3. its scenarios are discovered, not listed, every module has the shape the runner needs, and the six groups
//      the finding names are all present;
//   4. it signs in as the SAME person the walk does (the four identity objects), so the two cannot drift;
//   5. the date scenarios run under three browser contexts that straddle UTC, with the clock pinned;
//   6. every date field it drives is a real `DateInput` in the editor it says, and an editor it drives cannot
//      gain a date field the drive does not know about without this failing;
//   7. it fails a scenario on everything the walk fails a route on, and on any native dialog.
//
// NEGATIVE CONTROLS (measured, in the commit message): remove the workflow step; give the step a plain
// `if: success()`; add a push trigger; add `@playwright/test` to package.json; name a scenario file
// `test-x.mjs`; change one value of the drive's FAKE_USER; add a DateInput to the journal editor. Each fails
// one test here.
import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import ts from "typescript";
import * as fixtures from "./drive/fixtures.mjs";
import { TZ_MATRIX } from "./drive/kit.mjs";

const WEB = join(import.meta.dirname, "..");
const REPO = join(WEB, "..", "..");
const read = (p: string) => readFileSync(p, "utf8");
const DRIVE = join(WEB, "scripts", "driveMoneyEditors.mjs");
const DRIVE_DIR = join(WEB, "scripts", "drive");
const SCENARIO_DIR = join(DRIVE_DIR, "scenarios");
const WORKFLOW = join(REPO, ".github", "workflows", "smoke-walk.yml");

function allFiles(dir: string, out: string[] = []): string[] {
  for (const e of readdirSync(dir)) {
    const p = join(dir, e);
    if (statSync(p).isDirectory()) allFiles(p, out);
    else out.push(p);
  }
  return out;
}

/** The workflow's steps as { name, body }, split on `- name:` at the steps' own indentation. */
function steps(): Array<{ name: string; body: string }> {
  const text = read(WORKFLOW);
  const at = text.indexOf("    steps:");
  assert.ok(at > 0, "the workflow no longer has a steps list");
  const parts = text.slice(at).split(/\n(?=      - (?:name|uses):)/).slice(1);
  return parts.map((body) => ({ name: (/name:\s*(.+)/.exec(body)?.[1] ?? "").trim(), body }));
}
const stepNamed = (re: RegExp) => {
  const found = steps().filter((s) => re.test(s.name));
  assert.equal(found.length, 1, `expected exactly one workflow step matching ${re}, found ${found.length}`);
  return found[0];
};

// ═════════════════════════════════════════════════════════════════════════════
// 1. THE WORKFLOW
// ═════════════════════════════════════════════════════════════════════════════

test("the nightly workflow drives the money editors after the walk, on the same build, even when the walk failed", () => {
  const all = steps();
  const build = stepNamed(/Build the static export/);
  const walk = stepNamed(/Walk every screen/);
  const drive = stepNamed(/Drive the money editors/);
  const at = (step: { name: string }) => all.findIndex((s) => s.name === step.name);
  assert.ok(at(build) >= 0 && at(build) < at(walk) && at(walk) < at(drive),
    "the drive needs the export the build makes and runs after the walk");
  assert.match(drive.body, /node scripts\/driveMoneyEditors\.mjs/, "the step does not run the drive");
  assert.match(drive.body, /--report \.smoke\/drive-report\.json/, "the drive's verdict is not written to a file");
  // A broken walk must not hide the drive: `if: always()` alone would run it on a build that failed, so the
  // build's own outcome is asked as well.
  assert.match(drive.body, /\n\s+if:\s*always\(\)\s*&&\s*steps\.build\.outcome\s*==\s*'success'/,
    "the drive must run `if: always() && steps.build.outcome == 'success'`: a failed walk must not skip it, a failed build must");
  assert.match(build.body, /\n\s+id:\s*build\b/, "the build step needs `id: build` for the drive's condition to mean something");
  assert.doesNotMatch(drive.body, /continue-on-error/, "a drive that cannot fail the run is a drive nobody reads");
});

test("the drive's report is kept whatever happened, for as long as the walk's", () => {
  const keep = stepNamed(/drive report|money-editor/i);
  assert.match(keep.body, /uses:\s*actions\/upload-artifact@[0-9a-f]{40} # v\d+/);
  assert.match(keep.body, /\n\s+if:\s*always\(\)/, "the report must be uploaded `if: always()`, or the run that fails leaves none");
  assert.match(keep.body, /path:\s*apps\/web\/\.smoke\/drive-report\.json/);
  assert.match(keep.body, /retention-days:\s*\d+/);
  const walkKeep = stepNamed(/^Keep the report$/);
  assert.equal(/retention-days:\s*(\d+)/.exec(keep.body)?.[1], /retention-days:\s*(\d+)/.exec(walkKeep.body)?.[1],
    "the two reports are read side by side and should live for the same time");
});

test("the drive is not a trigger, a required check or a reason for Playwright to be a dependency", () => {
  const text = read(WORKFLOW);
  const on = text.slice(text.indexOf("\non:"), text.indexOf("\njobs:"));
  assert.doesNotMatch(on, /^\s+push:/m, "a push trigger makes the nightly a check somebody waits on");
  assert.doesNotMatch(on, /^\s*paths(-ignore)?:/m);
  const pkg = JSON.parse(read(join(WEB, "package.json")));
  const deps = { ...pkg.dependencies, ...pkg.devDependencies };
  for (const name of ["@playwright/test", "playwright", "playwright-core", "@axe-core/playwright"]) {
    assert.equal(name in deps, false, `${name} is the walk's job's dependency, never the product's`);
  }
  assert.equal("drive" in pkg.scripts || "test:drive" in pkg.scripts, false,
    "a package script for the drive would put a browser run next to `pnpm test`");
});

// ═════════════════════════════════════════════════════════════════════════════
// 2. `pnpm test` NEVER RUNS IT
// ═════════════════════════════════════════════════════════════════════════════

test("nothing under scripts/drive can be picked up by node's test runner", () => {
  // `node --test` with no arguments takes every `*.test.*`, `*-test.*`, `*_test.*` and `test-*` file and
  // every file under a directory called `test`. The drive needs a browser; run by `pnpm test` it would fail
  // every pull request for want of one.
  const files = [DRIVE, ...allFiles(DRIVE_DIR)];
  assert.ok(files.length >= 8, `only ${files.length} drive files found`);
  for (const f of files) {
    const rel = relative(WEB, f);
    const base = f.split("/").pop() as string;
    assert.doesNotMatch(base, /\.test\.|[-_]test\.|^test[-.]/, `${rel} would be run by \`pnpm test\``);
    assert.equal(rel.split("/").includes("test"), false, `${rel} sits under a directory called test`);
  }
});

// ═════════════════════════════════════════════════════════════════════════════
// 3. THE SCENARIOS
// ═════════════════════════════════════════════════════════════════════════════

const GROUPS_THE_FINDING_NAMES = ["double-dispatch", "keyboard", "drafts", "dates", "delete-and-prompt", "escape"];

test("scenarios are discovered from their directory, so a file cannot be written and forgotten", () => {
  const src = read(DRIVE);
  assert.match(src, /readdirSync\(SCENARIO_DIR\)/, "the runner no longer discovers scenario modules from the directory");
  assert.match(src, /SCENARIO_DIR = path\.join\(__dirname, "drive", "scenarios"\)/);
});

test("every scenario module has the shape the runner needs, ids are unique and the six groups are all present", () => {
  const files = readdirSync(SCENARIO_DIR).filter((f) => f.endsWith(".mjs"));
  assert.ok(files.length >= 6, `only ${files.length} scenario files`);
  const groups = new Map<string, number>();
  const ids = new Set<string>();
  for (const f of files) {
    const text = read(join(SCENARIO_DIR, f));
    const g = /export const group = "([a-z-]+)";/.exec(text);
    assert.ok(g, `${f} must export \`group\` as a plain string`);
    assert.match(text, /export const scenarios = /, `${f} must export \`scenarios\``);
    groups.set(g![1], (groups.get(g![1]) ?? 0) + 1);
    // Scenario ids are the string after `id:` (a literal) or built from a table; the table-built ones are
    // checked by the runner at load (a duplicate id would overwrite in the report) — here only literals.
    for (const m of text.matchAll(/^\s+id: "([a-z0-9-]+)",\s*$/gm)) {
      const key: string = `${g![1]}/${m[1]}`;
      assert.equal(ids.has(key), false, `scenario id ${key} appears twice`);
      ids.add(key);
    }
  }
  for (const want of GROUPS_THE_FINDING_NAMES) assert.ok(groups.has(want), `the drive has no \`${want}\` scenarios`);
  assert.ok(ids.size >= 20, `only ${ids.size} literal scenario ids: the drive has been hollowed out`);
});

test("the double-dispatch group presses twice inside ONE tick, and counts writes on the stub, not on the button", () => {
  const src = read(join(SCENARIO_DIR, "doubleDispatch.mjs"));
  assert.match(src, /sameTickDouble\(/);
  assert.match(src, /expectWrites\(/);
  const kit = read(join(DRIVE_DIR, "kit.mjs"));
  // The two clicks are dispatched inside a single page.evaluate. Playwright's own dblclick() waits for the page
  // between the events and so tests a slower person than the one who posted eleven journals.
  assert.match(kit, /\.evaluate\(\(el\) => \{ el\.click\(\); el\.click\(\); \}/, "the double press is no longer one tick");
  assert.doesNotMatch(src, /\.dblclick\(/, "dblclick() waits between the events: it is not the defect");
  // Every controls the finding names is driven.
  for (const control of ["Post Entry", "Save & Issue", "Record Payment", "Issue", "Receive", "Delete"]) {
    assert.ok(src.includes(control), `the double-dispatch group no longer drives ${control}`);
  }
});

test("the stub keeps a log of every write and a quiet check that starts counting when it is asked", () => {
  const stub = read(join(DRIVE_DIR, "stub.mjs"));
  assert.match(stub, /writes\.push\(\{[^}]*via: "api"/, "the stub no longer records API writes");
  assert.match(stub, /writes\.push\(\{[^}]*via: "postgrest"/, "the stub no longer records PostgREST writes");
  // "Exactly one" is only a claim if the first write has had time to arrive: `quiet` counts from the CALL.
  const quiet = /async quiet\([^)]*\)\s*\{([\s\S]*?)\n    \},/.exec(stub);
  assert.ok(quiet, "the stub has no `quiet`");
  assert.match(quiet![1], /touch\(\);/, "quiet() must restart its clock when it is called, or it counts zero writes before the first arrives");
});

// ═════════════════════════════════════════════════════════════════════════════
// 4. THE SAME PERSON THE WALK SIGNS IN AS
// ═════════════════════════════════════════════════════════════════════════════

function walkIdentity(): Record<string, unknown> {
  const text = read(join(WEB, "scripts", "smoke-walk.mjs"));
  const sf = ts.createSourceFile("smoke-walk.mjs", text, ts.ScriptTarget.Latest, true, ts.ScriptKind.JS);
  const wanted = ["FAKE_USER", "FAKE_SESSION", "FAKE_USERS_ROW", "FAKE_FIRM_ROW"];
  const decls: string[] = [];
  for (const stmt of sf.statements) {
    if (!ts.isVariableStatement(stmt)) continue;
    for (const d of stmt.declarationList.declarations) {
      if (ts.isIdentifier(d.name) && wanted.includes(d.name.text)) decls.push(stmt.getText(sf));
    }
  }
  assert.equal(decls.length, wanted.length, "the walk no longer declares its four identity objects at the top level");
  return new Function(`${decls.join("\n")}\nreturn { ${wanted.join(", ")} };`)() as Record<string, unknown>;
}

test("the drive signs in as exactly the person, user row and firm the walk does", () => {
  const walk = walkIdentity();
  for (const name of ["FAKE_USER", "FAKE_SESSION", "FAKE_USERS_ROW", "FAKE_FIRM_ROW"]) {
    assert.deepEqual((fixtures as Record<string, unknown>)[name], walk[name],
      `${name} differs from smoke-walk.mjs: the two would sign in as different people, and a guard chain the walk ` +
      "satisfies (a users row with a firm, a firms.name) could send the drive to the onboarding wizard");
  }
});

// ═════════════════════════════════════════════════════════════════════════════
// 5. THE DATE SCENARIOS' CONTEXTS AND CLOCK
// ═════════════════════════════════════════════════════════════════════════════

/** Minutes east of UTC on a given instant, from the zone's own rules. */
function offsetMinutes(timeZone: string, at: Date): number {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  }).formatToParts(at);
  const get = (t: string) => Number(parts.find((p) => p.type === t)!.value);
  const asUtc = Date.UTC(get("year"), get("month") - 1, get("day"), get("hour"), get("minute"));
  return Math.round((asUtc - Math.floor(at.getTime() / 60000) * 60000) / 60000);
}

test("the date scenarios run under three contexts that straddle UTC, at a clock where today is one day in all three", () => {
  assert.equal(TZ_MATRIX.length, 3);
  const at = new Date(fixtures.NOW);
  const offsets = TZ_MATRIX.map((c) => offsetMinutes(c.timezoneId, at));
  assert.ok(offsets.some((o) => o < 0), `no context is west of UTC at the pinned clock: ${offsets}`);
  assert.ok(offsets.some((o) => o >= 12 * 60), `no context is far east of UTC (UTC+12 or more) at the pinned clock: ${offsets}`);
  assert.equal(new Set(TZ_MATRIX.map((c) => c.locale)).size, 3, "the three contexts should differ in locale too");
  // The point of the pinned instant: the browser's "today" is the same calendar day in every zone, so a
  // difference between the contexts is a defect in a field and never a day the clock happened to fall on.
  const days = TZ_MATRIX.map((c) => new Intl.DateTimeFormat("en-CA", { timeZone: c.timezoneId }).format(at));
  assert.equal(new Set(days).size, 1, `today differs between the contexts: ${days.join(", ")}`);
  const dates = read(join(SCENARIO_DIR, "dates.mjs"));
  assert.match(dates, /contexts: TZ_MATRIX/, "the date scenarios do not run under the matrix");
  // FY 2026-27 at the pinned clock, so that `15/1` has one answer: January of the NEXT year.
  assert.match(fixtures.NOW, /^2026-(0[4-9]|1[0-2])-/, "the pinned clock should be inside April-December so 15/1 is next January");
  assert.match(dates, /15\/01\/2027/, "the short-form claim (15/1 is 15 January of the next year) is no longer asserted");
});

test("the runner pins the clock for every scenario, applies out/_headers and picks pages as Cloudflare would", () => {
  const src = read(DRIVE);
  assert.match(src, /context\.clock\.setFixedTime\(new Date\(NOW\)\)/, "scenarios no longer run at a pinned clock");
  assert.match(src, /parseHeadersFile\(/, "out/_headers is not applied");
  assert.match(src, /securitypolicyviolation/, "a policy violation no longer fails a scenario");
  assert.match(src, /out\/_headers does not exist/, "a build without out/_headers is no longer refused");
  assert.match(src, /await servedFrom\(OUT\)/, "the export is no longer served through the Pages Functions' own rule");
  assert.match(read(join(WEB, "scripts", "servedFile.mjs")), /pageFor\(pathname, KNOWN_ROUTE_SHAPES\)/, "the rule the export is served by is no longer the Pages Functions'");
  assert.doesNotMatch(src, /_redirects"/, "the drive reads the retired redirect file again");
});

// ═════════════════════════════════════════════════════════════════════════════
// 6. THE DATE FIELDS IT DRIVES ARE REAL, AND NONE IS ADDED UNSEEN
// ═════════════════════════════════════════════════════════════════════════════

/** The DateInput elements of a file, each as its `id` or its `aria-label`. */
function dateInputsOf(rel: string): string[] {
  const text = read(join(WEB, rel));
  const out: string[] = [];
  // An arrow function in an attribute (`onChange={iso => ...}`) holds a `>` that does not end the tag, so `=>` is skipped over:
  // stopping at it cut the attributes short and read `aria-label="Purchase date"` as an unnamed field.
  for (const m of text.matchAll(/<DateInput\b((?:=>|[^>])*?)(?:\/>|>)/g)) {
    const attrs = m[1];
    const id = /\bid="([^"]+)"/.exec(attrs)?.[1];
    // A label built per row (`Instalment ${n} paid on`) is read as written; the scenario types into row 1.
    const label = /\baria-label="([^"]+)"/.exec(attrs)?.[1] ?? /\baria-label=\{`([^`]+)`\}/.exec(attrs)?.[1];
    out.push(id ? `#${id}` : label ? `[${label}]` : "(unnamed)");
  }
  return out;
}

/** What the date scenarios drive, per editor file: the fields by id or aria-label. */
const DRIVEN: Record<string, string[]> = {
  "components/settings/LabourWelfareFundAmounts.tsx": ["#lwf-from", "#lwf-notified"],
  "components/settings/RecordedRates.tsx": ["#recorded-rate-from", "#recorded-rate-until"],
  "components/payroll/LabourWelfareFundCard.tsx": ["[Since (blank if from the start), ${state.name}]"],
  "components/journal/JournalEditor.tsx": ["#je-date"],
  "components/invoices/InvoiceEditor.tsx": ["#inv-date", "#inv-due-date", "#inv-sb-date"],
  "components/purchases/PurchaseBillEditor.tsx": ["#bill-date", "#bill-due-date", "#bill-15ca-date"],
  "components/invoices/InvoiceViewDrawer.tsx": ["[Payment date]", "[Credit note date]", "[Debit note date]"],
  "components/purchases/PurchaseBillViewDrawer.tsx": ["[Payment date]", "[Debit note date]", "[Credit note date]"],
  "components/tax/AdvanceTaxTracker.tsx": ["[Instalment ${n} paid on]", "#sa-deposit-date", "#at-furnished-on"],
  // The second slice (4-11-2026).
  "components/compliance/MarkFiledModal.tsx": ["#mark-filed-date"],
  "components/deadlines/RecordFiled.tsx": ["#desk-filed-on"],
  "components/fixed-assets/FixedAssetsWorkspace.tsx": ["[Purchase date]"],
  "components/fixed-assets/DisposalTab.tsx": ["[Disposal date]"],
  "app/accounting/retainer/page.tsx": ["#retainer-next"],
  "components/payroll/DisburseModal.tsx": ["#disburse-date"],
  "components/accounting/OpeningBalancesTab.tsx": ["#opening-doc-date", "#opening-doc-due"],
  "components/purchases/BillOfEntryForm.tsx": ["#boe-date", "#boe-returned-on", "#boe-due-on"],
  "components/fixed-assets/ValueChangeDrawer.tsx": ["#value-change-on", "#value-change-rest-by"],
  "components/purchases/BillOfEntryRecord.tsx": ["#boe-duty-paid-on", "#boe-refund-applied-on", "#boe-refund-basis-date", "#boe-refund-decided-on", "#boe-refund-received-on"],
  "components/fixed-assets/CwipTab.tsx": ["[Started on]", "[Approved completion date]", "[Now expected to complete on]", "[Incurred on]"],
  "components/fixed-assets/CapitaliseProject.tsx": ["[Ready for use on]"],
  "components/purchases/PurchaseCycleTab.tsx": ["#po-date", "#po-expected", "#grn-received"],
  "components/purchases/GoodsReceiptPanel.tsx": ["#grn-objection"],
  "components/purchases/GoodsNotBilled.tsx": ["#gnb-as-at"],
  "components/sales/SalesCycleTab.tsx": ["#sc-date", "#sc-valid-until", "#sc-expected-delivery", "[Date the goods came back, challan ${c.document_no}]"],
  "components/sales/SalesReceipts.tsx": ["#receipt-date"],
  // The Statements and Recurring tabs left the page for files of their own (POST-A-133); their boxes are driven as before.
  "components/sales/SalesStatements.tsx": ["#statement-from", "#statement-to"],
  "components/sales/RecurringInvoices.tsx": ["#rec-inv-start", "#rec-inv-end"],
  // The third slice (4-11-2026).
  "components/sales/SalesCreditNoteEditor.tsx": ["#sales-cn-date"],
  "components/sales/SalesDebitNoteEditor.tsx": ["#sales-dn-date"],
  "components/purchases/DebitNoteEditor.tsx": ["#purchase-dn-date"],
  "components/purchases/PurchaseCreditNoteEditor.tsx": ["#purchase-cn-date"],
  "components/accounting/LoanSchedule.tsx": ["[Next instalment due]"],
  "components/accounting/LoansAndDeposits.tsx": ["[Disbursement date]", "[Loan maturity date]", "[Fixed deposit start date]", "[Fixed deposit maturity date]"],
  "components/MainGstRegistrationFields.tsx": ["#client-gst-registration-date", "#client-gst-registration-end-date"],
  "components/gst/IffFurnishedRecord.tsx": ["[Furnished on]"],
  "components/gst/Gstr1aPanel.tsx": ["[Filed on]"], "components/gst/Gstr5Panel.tsx": ["[Filed on]"],
  "components/gst/Gstr6Issue.tsx": ["[Date of the documents]"], "components/gst/Gstr6HandOver.tsx": ["[Date of the document]"], "components/gst/Gstr6PutRight.tsx": ["[Date of the correction]"],
  "components/gst/Gstr6Return.tsx": ["[Filed on]"], "components/gst/IsdReceived.tsx": ["[Date on it]"],
  "components/gst/Gstr7Bills.tsx": ["[Deducted on]"], "components/gst/Gstr7Document.tsx": ["[Document date]", "[${verb} on]"], "components/gst/Gstr7Return.tsx": ["[Filed on]"],
  "components/gst/TaxCustomersDeducted.tsx": ["#gst-taken-on", "#gst-taken-accepted-new", "[Day ${row.voucher_no} was accepted]"],
  "components/purchases/BookedOnField.tsx": ["#bill-booked-on"],
  "components/purchases/TdsRateFields.tsx": ["#pb-tds-rate-day"],
  "app/practice/profitability/page.tsx": ["#profitability-from", "#profitability-to"],
  "app/clients/[id]/inventory/page.tsx": ["#stock-adjust-date", "#writedown-date", "#stock-as-at", "[Stock ledger from]", "[Stock ledger to]"],
  // The fourth slice (4-11-2026).
  "components/payroll/AddEmployeeModal.tsx": ["#employee-joining-date", "#date-of-birth", "#pf-actual-from", "#fixed-term-end", "#esi-disability-relief-from"],
  // Two files the first slices drove by rows but never listed here, so a date box added to either would have gone unseen (found by an independent read of the eighth slice).
  "app/tds/page.tsx": ["#tds-payment-date", "#tds-challan-date"],
  "components/invoices/ComplianceForms.tsx": ["[Acknowledgement date]", "[Transport date]", "[EWB date]", "[Valid upto]"],
  // The fifth slice (4-11-2026): the capital-gains screen's calculator, register dialog and reinvestment claim.
  // The sixth slice (4-11-2026): an employee's drawer.
  "components/payroll/leaveShared.tsx": ["#leave-first-day", "#leave-last-day"],
  "components/payroll/claimShared.tsx": ["#claim-spent-on"],
  "components/payroll/ClientClaimsTab.tsx": ["#flexible-choose-by"],
  "components/payroll/LeaveRulesCard.tsx": ["#leave-holiday-on"],
  "components/payroll/PaidAfterLeaving.tsx": ["#after-leaving-paid-on", "#after-leaving-left-on"],
  "components/payroll/EmployeeDrawer.tsx": ["#drawer-joining-date", "#drawer-last-working-day", "#settlement-payment-date", "#drawer-revision-effective-from", "#drawer-loan-started-on"],
  // The seventh slice (4-11-2026): single-purpose panels.
  "components/currency/FxRatesPanel.tsx": ["#fx-date"],
  "components/sales/OverdueInterestPanel.tsx": ["#overdue-as-at"],
  "components/inventory/CostFormulaPanel.tsx": ["#cost-formula-from"],
  // POST-B-217: the date a production run's goods were made.
  "components/inventory/ProductionRunsPanel.tsx": ["[Date made]"],
  "components/payroll/ApplyStructureModal.tsx": ["#apply-structure-effective-from"],
  // 23-12-2026: the bonus screen's dismissal and the PF months declared as run elsewhere (POST-A-666, POST-B-165).
  "components/payroll/BonusRegister.tsx": ["#bonus-dismissed-on"],
  "components/payroll/OtherEmployerSalary.tsx": ["#oe-furnished", "#oe-from", "#oe-to"],
  "components/payroll/EpfoFilingOrder.tsx": ["#declared-on"],
  "components/fixed-assets/AmortisationReclassification.tsx": ["[Reclassify as at]"],
  // The ninth slice (5-11-2026): the payroll File tab, the tax worksheets, the ITR and GST trackers and a GST registration.
  "components/payroll/StatutoryHandoff.tsx": ["[Date of the payment or filing]"],
  "components/tax/UnforeseenIncomePanel.tsx": ["[Date the income arose]"],
  "components/tax/HousePropertyWorksheet.tsx": ["[Loan taken on]", "[House completed on]", "[Completion certificate obtained on]"],
  "components/tax/RetirementBenefitLines.tsx": ["[Retired on]"],
  "components/tax/ForeignTaxCreditWorksheet.tsx": ["[Paid or deducted on]", "[Dispute settled on]"],
  "components/tax/ForeignAssetsWorksheet.tsx": ["[${f.label}]"],
  "components/gst/Itc04Panel.tsx": ["#itc04-came-back-on", "#itc04-challan-date", "#itc04-invoice-date"],
  "components/team/Appraisals.tsx": ["#appraisal-increment-from"],
  "components/team/ClientTerm.tsx": ["#assignment-last-day"],
  "components/clients/AskForClient.tsx": ["#ask-client-until"],
  "components/approvals/GiveClient.tsx": ["#give-client-until"],
  "components/team/TeamDialogs.tsx": ["#team-client-until"],
  "components/gst/Rule42Panel.tsx": ["#rule42-paid-on"],
  // POST-A-600: GSTR-9C Table 17, the day the 9C was furnished (the late fee runs to it where it came after the GSTR-9).
  "components/gst/Gstr9cWorking.tsx": ["#gstr9c-furnished-on"],
  "app/income-tax/page.tsx": ["#itr-batch-filed-date", "#itr-add-due-date", "#itr-filed-modal-date"],
  "app/gst/page.tsx": ["#gst-add-filing-due-date", "#gst-add-filing-filed-on", "#gst-batch-filed-date", "#gst-filed-modal-date"],
  // The tenth slice (5-11-2026): the bank screens and the post-dated cheques panel.
  "components/tax/TaxAuditTracker.tsx": ["#tax-audit-date", "#tax-audit-filing-date"],
  "app/clients/[id]/tax/filing/page.tsx": ["#itr-ack-filing-date", "#itr-original-filing-date"],
  "components/tax/ItrVerificationPanel.tsx": ["#itr-verified-on"],
  "components/tax/PapersReceivedDialog.tsx": ["#papers-in-hand-on"],
  "components/tax/ItNoticesTracker.tsx": ["#notice-date-received", "#notice-response-due"],
  "components/compliance/EditNoticeReadingModal.tsx": ["#notice-issued", "#notice-due"],
  "components/tds/TdsWorkspace.tsx": ["[Valid from]", "[Valid to]", "#tds-client-challan-date"],
  "components/tds/DeclarationsTab.tsx": ["#ndd-received", "#ndd-copy"],
  "components/banking/AccountsPanel.tsx": ["#bank-opening-date"],
  "components/banking/ReconcileTab.tsx": ["#recon-start", "#recon-end"],
  "components/banking/PostDatedChequesPanel.tsx": ["#cheque-presented-on", "#cheque-date"],
  "components/gst/RegistrationsTab.tsx": ["#gst-reg-registered-from", "[Date ${r.gstin} was cancelled or surrendered]"],
  "components/tax/CapitalGains.tsx": ["#cg-calc-purchase-date", "#cg-calc-sale-date", "#cg-reg-purchase-date", "#cg-reg-sale-date", "[Acquisition date]", "[CGAS deposit date]"],
  // The eleventh slice (5-11-2026): the two recurring templates, the trial-balance import and a payment to a vendor.
  "components/purchases/RecurringBills.tsx": ["#rec-bill-start", "#rec-bill-end"],
  "components/accounting/RecurringJournals.tsx": ["#rj-start", "#rj-end"],
  "components/accounting/TrialBalanceImport.tsx": ["#tb-opening-date"],
  "components/purchases/PurchasePayments.tsx": ["#vendor-payment-date"],
  "components/allocation/ApplyForeignAdvanceModal.tsx": ["#advance-applied-on"],
  "components/documents/CreditsHeldPanel.tsx": ["#refund-date"],
  // One box draws every day a kind asks for (`lib/tds/ownStatements`); the scenario types into the payment's, the agreement's and the registration's.
  "components/tds/OwnStatementDialog.tsx": ["[${box.label}]", "#own-deducted"],
  "components/tds/OwnStatementFiledDialog.tsx": ["#own-filed-on", "#own-paid-on"],
  "components/year-end/GratuityProvision.tsx": ["#gratuity-valued-on"],
  "components/llp/PartnerDialog.tsx": ["#llp-partner-appointed", "#llp-partner-ceased", "#llp-partner-changed"],
  "components/llp/Form11Panel.tsx": ["[Compounding ${i + 1}, date]"],
  "components/purchases/PurchaseVendors.tsx": ["#no-pe-on", "#pan-inoperative-from", "#gst-registration-ended-on", "#vendor-opening-date"],
  "components/customers/CustomerFormModal.tsx": ["#customer-opening-date"],
  "components/purchases/RcmDocumentPanel.tsx": ["#rcm-document-date"],
  // The twelfth slice (5-11-2026): the filing prompts that record a return as filed and lock its period, the loan-claim date and a year-end adjustment.
  "app/gst/gstr1/page.tsx": ["#gstr1-filed-date"],
  "app/gst/gstr3b/page.tsx": ["#gstr3b-filed-date"],
  "components/gst/GstWorkspace.tsx": ["#gst-mark-filed-date", "#gstr3b-compute-filed-on"],
  "app/tds/returns/page.tsx": ["#tds-filing-date"],
  "app/clients/[id]/tax/computation/page.tsx": ["#computation-loan-sanctioned-on"],
  "app/clients/[id]/year-end/[engagementId]/adjustments/_page.tsx": ["[Adjustment date]"],
  // The thirteenth slice (5-11-2026): the MCA filings, on the tracker and on a client's page.
  "app/mca/page.tsx": ["#mca-due-date", "#mca-filed-on", "#mca-batch-filed-date", "#mca-filed-modal-date"],
  "app/clients/[id]/compliance/mca/page.tsx": ["#mca-confirm-filing-date", "#mca-company-incorporated", "#mca-new-filing-due-date", "#mca-director-appointment", "#mca-company-agm", "#mca-company-incorporated-fix", "#mca-director-kyc-due", "#mca-director-kyc-due-fix"],
  // The fourteenth slice (5-11-2026): the client TDS tab's New Challan form (its date was plain text), and the MCA tab's company, filing and director forms above.
  // The fifteenth slice (6-11-2026): the statutory values screen, the engagement letter form and the stock transfer and lot forms.
  "app/settings/statutory-values/page.tsx": ["#sv-effective-from", "#sv-notified-on"],
  "app/engagements/page.tsx": ["[Start date]", "[Expiry date]"],
  "components/inventory/LocationsAndBatches.tsx": ["[Date the stock moved]", "[Manufactured (optional)]", "[Expires (optional)]"],
  // The eighteenth slice (6-11-2026): the two catalogue boxes that date an opening stock, which the count of what was left found beside the eight it named.
  "components/catalogue/ProductServiceFormModal.tsx": ["[Opening balance as of]"],
  "components/catalogue/ProductServiceManagerPanel.tsx": ["#catalogue-import-opening-date"],
  // The nineteenth slice (16-11-2026): the one date box of the POST-A-386 list that records a fact taken on a government portal.
  "components/gst/ExpiringEwayBills.tsx": ["[New valid upto]"],
  // A window or a filter that chooses what a screen reads and writes nothing: the claims are the ones of a form with the read standing where Save does.
  "app/settings/audit-log/page.tsx": ["[Audit log from date]", "[Audit log to date]"],
  "app/settings/data-protection/page.tsx": ["[Received on]", "[Answer by]", "[Closed on]"],
  // The twentieth slice (17-11-2026, POST-A-386 closed): every other window and filter, a row of WINDOWS each, and the practice's own records, a row of EDITORS each.
  "components/accounting/books/LedgerDrillDown.tsx": ["[Ledger from]", "[Ledger to]"],
  "components/banking/WorthALookTab.tsx": ["#wal-from", "#wal-to"],
  "components/purchases/VendorStatementsTab.tsx": ["#vs-start", "#vs-end"],
  "components/banking/BankBook.tsx": ["[Bank book from]", "[Bank book to]"],
  "components/banking/FindMatchModal.tsx": ["[Dated from]", "[Dated to]"],
  "components/PeriodPicker.tsx": ["[From date]", "[To date]"],
  "components/ui/data-table.tsx": ["[${def.label} from]", "[${def.label} to]"],
  "app/clients/[id]/reports/ageing/page.tsx": ["#ageing-as-at"],
  "app/portal/dashboard/page.tsx": ["[Statement from]", "[Statement to]"],
  "app/time/page.tsx": ["[Hours from]", "[Hours to]", "[Export from]", "[Export to]"],
  "app/reports/page.tsx": ["[Report from]", "[Report to]"],
  "app/settings/dsc-tracker/page.tsx": ["[New expiry date]", "[New issue date]", "[Issue date]", "[Expiry date]"],
  "app/pipeline/page.tsx": ["[Last contact date]", "[Next follow-up date]"],
  "app/tasks/page.tsx": ["[Due date]"],
  "components/TaskFormModal.tsx": ["[Due date]"],
  "app/tasks/templates/page.tsx": ["[Due date]"],
  "app/clients/documents/page.tsx": ["[Expiry date (optional)]"],
  "app/health/[client_id]/HealthDetailClient.tsx": ["[Expires at (optional)]"],
  "app/clients/[id]/health/page.tsx": ["[Expires at (optional)]"],
  "app/clients/[id]/lifecycle/page.tsx": ["[Renewal date]"],
  "app/client-portal/page.tsx": ["[Needed by]"],
  // The NRV review sheet (POST-A-111, 16-11-2026) came after the count POST-A-386 was written from; the rule below found it.
  "components/inventory/NrvReviewPanel.tsx": ["#nrv-review-date"],
};

/** Files whose date box is driven by a scenario of its own group and not by `dates.mjs`, each with the scenario file and the text that names the box there. */
const DRIVEN_ELSEWHERE: Record<string, { scenario: string; names: string }> = {
  // The first due date of a recurring task (POST-B-334), typed as a day and sent as the ISO day.
  "app/tasks/recurring/page.tsx": { scenario: "practiceRecords.mjs", names: "First due date" },
  "components/ai/DraftCard.tsx": { scenario: "aiDraft.mjs", names: "#draft-invoice-date" },
  // POST-A-207: the day a client is asked to answer by, and a day the client answers with.
  "components/client-portal/QuestionsTab.tsx": { scenario: "clientQuestions.mjs", names: "#questions-due" },
  "components/portal/MyQuestionsTab.tsx": { scenario: "clientQuestions.mjs", names: "[data-question=on] input" },
  // The days control of a company of the group began and ended, and the day its own balance sheet is drawn up to (POST-B-191).
  "components/accounting/consolidation/GroupMemberForm.tsx": { scenario: "consolidatedAccounts.mjs", names: 'name: "Until"' },
  // A day shares of it were bought or sold (POST-A-982).
  "components/accounting/consolidation/GroupSteps.tsx": { scenario: "consolidatedAccounts.mjs", names: "Day of step 1" },
  "components/accounting/consolidation/GroupMemberYear.tsx": { scenario: "consolidatedAccounts.mjs", names: "Date of its balance sheet" },
  "components/banking/ChequeReturnedModal.tsx": { scenario: "bankingRecords.mjs", names: "#cheque-returned-on" },
  "components/banking/ForeignEntryModal.tsx": { scenario: "bankingRecords.mjs", names: "#foreign-entry-date" },
  "components/fixed-assets/AssetMovements.tsx": { scenario: "assetMovements.mjs", names: "#asset-moved-on-" },
  "components/fixed-assets/AssetGstUse.tsx": { scenario: "assetGstUse.mjs", names: "#asset-gst-use-on-" },
  "components/fixed-assets/VerificationTab.tsx": { scenario: "assetVerification.mjs", names: "#count-verified-on" },
  // The acknowledgement date of the IRN of a self-invoice (POST-A-711) or a note (POST-A-067), typed and sent as the ISO day.
  "components/gst/IrnRecordSection.tsx": { scenario: "selfInvoiceIrn.mjs", names: "#irn-ack-date" },
  // The day of the transport document a vehicle change is made on (POST-B-116), typed and sent as the ISO day.
  "components/gst/EwayPortalFile.tsx": { scenario: "ewayPortalFiles.mjs", names: "Transport document date" },
  "components/gst/ItcReversalDialog.tsx": { scenario: "creditReversalEntry.mjs", names: "Entry date" },
  "components/inventory/TransferSupplies.tsx": { scenario: "transferInvoice.mjs", names: "Invoice date" },
  "components/relationships/EntityLinks.tsx": { scenario: "givenAScreen.mjs", names: "Connected since" },
  "components/sales/AdvanceVoucherPanel.tsx": { scenario: "advanceVouchers.mjs", names: "Date of issue" },
  "components/tds/EarlierInTheYearPanel.tsx": { scenario: "tdsEarlierInTheYear.mjs", names: "#earlier-up-to" },
  "components/tax/RegimeElectionPanel.tsx": { scenario: "incomeTaxRecords.mjs", names: "Form 10-IEA filed on" },
};

/** Date fields in those same editors that the drive does NOT yet drive, each with why. A table that can only
 *  shrink: a field added to a driven editor must get a scenario row or be named here. */
const NOT_YET_DRIVEN: Record<string, Record<string, string>> = {
  // Empty, as it was from the eighteenth slice (6-11-2026) until 21-11-2026, and again since the earlier Fee Billing screen's two forms were
  // deleted (POST-A-572). The table stays, because a box added to a driven file must be named here with why or get a row.
};

test("every date field the drive types into is a real DateInput in the editor it names", () => {
  const dates = read(join(SCENARIO_DIR, "dates.mjs"));
  for (const [file, fields] of Object.entries(DRIVEN)) {
    const have = dateInputsOf(file);
    for (const f of fields) {
      assert.ok(have.includes(f), `${file} no longer has a DateInput ${f}: the drive would be typing into nothing`);
      // A per-row label is driven on its first row. A label with some other interpolation (`Date ${r.gstin} was cancelled or surrendered`)
      // is driven when the scenarios mention each fixed part of it.
      const needles = f.startsWith("#") ? [f]
        : f.includes("${n}") ? [f.slice(1, -1).replace("${n}", "1")]
        : f.slice(1, -1).split(/\$\{[^}]*\}/).map((part) => part.trim()).filter(Boolean);
      for (const needle of needles) {
        assert.ok(dates.includes(needle), `the date scenarios never mention ${needle}, so ${f} of ${file} is not driven`);
      }
    }
  }
});

test("a driven editor cannot gain a date field the drive does not know about", () => {
  for (const [file, driven] of Object.entries(DRIVEN)) {
    const known = new Set([...driven, ...Object.keys(NOT_YET_DRIVEN[file] ?? {})]);
    const have = dateInputsOf(file);
    const unknown = have.filter((f) => !known.has(f));
    assert.deepEqual(unknown, [],
      `${file} has date field(s) the drive does not drive and the table does not name: ${unknown.join(", ")}. Add a row ` +
      "to EDITORS in scripts/drive/scenarios/dates.mjs (the claims are the same for every date), or name it in NOT_YET_DRIVEN with why.");
    // …and the table cannot name a field that has gone.
    for (const named of Object.keys(NOT_YET_DRIVEN[file] ?? {})) {
      assert.ok(have.includes(named), `${file}: ${named} is named as not yet driven but is not a DateInput there`);
    }
  }
});

test("the earlier Fee Billing screen holds no form and no date box, so there is nothing for the drive to name (POST-A-572)", () => {
  // The screen is a record since 21-11-2026 (POST-B-193). Its two forms, Add Fee Engagement and Record Receipt, were unreachable and
  // are deleted. If a form comes back it holds date boxes, and each needs a scenario row in the drive or a named reason here.
  const page = read(join(WEB, "app/billing/page.tsx"));
  assert.ok(!/<DateInput\b/.test(page), "the earlier Fee Billing screen holds a date box again: add it to DRIVEN with a scenario row");
  assert.ok(!/Add Fee Engagement|<Modal\b/.test(page), "the earlier Fee Billing screen holds a dialog again");
  assert.ok(!/showEngModal|showReceiptModal/.test(page), "the earlier Fee Billing screen has state for a dialog again");
});

test("every file that holds a date box is driven: a new DateInput anywhere needs a row (POST-A-386)", () => {
  // The DRIVEN table used to be a list of the files somebody had driven, so a date box in any OTHER file was simply not looked at, and
  // forty of them sat undriven for a fortnight. The rule now runs the other way: every .tsx under app/ and components/ that renders a
  // DateInput is in DRIVEN, or in DRIVEN_ELSEWHERE with the scenario that types into it.
  const holders = [...allFiles(join(WEB, "app")), ...allFiles(join(WEB, "components"))]
    .filter((f) => f.endsWith(".tsx") && /<DateInput\b/.test(read(f)))
    .map((f) => relative(WEB, f))
    .filter((rel) => rel !== "components/ui/date-input.tsx");
  assert.ok(holders.length >= 80, `only ${holders.length} files hold a DateInput: the scan has stopped seeing them`);
  const undriven = holders.filter((rel) => !(rel in DRIVEN) && !(rel in DRIVEN_ELSEWHERE)).sort();
  assert.deepEqual(undriven, [], `these files hold a date box no drive row types into: ${undriven.join(", ")}. Add a row to EDITORS or WINDOWS ` +
    "in scripts/drive/scenarios/dates.mjs and the file to DRIVEN.");
  for (const [rel, { scenario, names }] of Object.entries(DRIVEN_ELSEWHERE)) {
    assert.ok(holders.includes(rel), `${rel} is named as driven elsewhere but holds no DateInput`);
    assert.ok(read(join(SCENARIO_DIR, scenario)).includes(names), `${scenario} no longer types into ${names} of ${rel}`);
  }
});

// ═════════════════════════════════════════════════════════════════════════════
// 7. WHAT FAILS A SCENARIO
// ═════════════════════════════════════════════════════════════════════════════

test("a scenario fails on an uncaught exception, a console error, a CSP violation, a foreign host and a native dialog", () => {
  const src = read(DRIVE);
  assert.match(src, /page\.on\("pageerror"/);
  assert.match(src, /m\.type\(\) !== "error"/, "a console error no longer counts");
  assert.match(src, /__cspViolations/);
  assert.match(src, /escaped\.add\(/, "a request for a host that is not the stub is no longer recorded");
  assert.match(src, /exit\(failed\.length \|\| escaped\.size \|\| stoppedAtDeadline \? 1 : 0\)/, "a foreign-host request, or a drive stopped at its deadline, no longer fails the run");
  // The one native dialog allowed is the browser's own leave-site prompt, which the drive accepts so a reload
  // does not hang. Anything else is the product asking with the browser's voice.
  assert.match(src, /d\.type\(\) === "beforeunload"/);
  assert.match(src, /a native \$\{d\.type\(\)\} dialog was shown/);
  // And the report is written BEFORE the exit, or a failing run would leave none.
  assert.ok(src.indexOf("fs.writeFileSync(reportPath") < src.lastIndexOf("process.exit("), "the report must be written before the final exit");
  // Exit 2 is "could not tell": nothing ran, no export, no Playwright.
  assert.match(src, /No scenarios were found/);
  assert.ok(existsSync(join(DRIVE_DIR, "kit.mjs")));
});

// ═════════════════════════════════════════════════════════════════════════════
// 8. A SCENARIO NEVER WAITS FOR "QUIET" RIGHT AFTER A CLICK (the nightly walk was red from 18-10-2026 because two did)
// ═════════════════════════════════════════════════════════════════════════════
// `waitForLoadState("networkidle")` resolves AT ONCE for a document that has already been idle, so a read a click starts
// afterwards is not waited for. On the machine the scenario was written on the read had landed by the next line; on the
// runner it had not, and "Show more should read once more, saw 1 reads" and "the notice goes away" failed every night while
// the same scenarios passed locally. The wait that works is `until(...)` in `drive/kit.mjs`, for the request itself or for the
// page to show the answer. The one `networkidle` that stays follows a typed date's Tab (it waits for a derived field the blur
// causes, and the line after it waits a further 150 ms), which is not a click.

function withoutComments(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, "").split("\n").map((l) => l.replace(/\/\/.*$/, "")).join("\n");
}

/** Every `.click(...)` followed, with nothing but whitespace between, by a `waitForLoadState("networkidle")`. */
export function quietAfterAClick(src: string): number[] {
  const text = withoutComments(src);
  const found: number[] = [];
  const rx = /\.click\((?:[^()]|\([^()]*\))*\);\s*\n\s*(?:await\s+)?[\w.()]*waitForLoadState\(\s*["']networkidle["']\s*\)/g;
  for (let m = rx.exec(text); m; m = rx.exec(text)) found.push(text.slice(0, m.index).split("\n").length);
  return found;
}

test("no scenario waits for the network to be quiet straight after a click", () => {
  const files = readdirSync(SCENARIO_DIR).filter((f) => f.endsWith(".mjs"));
  assert.ok(files.length >= 10, `only ${files.length} scenario files found: the rule has stopped seeing them`);
  const bad: string[] = [];
  let clicks = 0;
  for (const f of files) {
    const src = read(join(SCENARIO_DIR, f));
    clicks += (withoutComments(src).match(/\.click\(/g) ?? []).length;
    for (const line of quietAfterAClick(src)) bad.push(`${f}:${line}`);
  }
  assert.ok(clicks >= 30, `only ${clicks} clicks found in the scenarios: the rule has stopped seeing them`);
  assert.deepEqual(bad, [], `these wait for "quiet" right after a click, which returns at once and races the read the click starts; wait with until(): ${bad.join(", ")}`);
});

test("the click-then-quiet reader finds the shape that failed, and not a wait that follows something else", () => {
  const racy = `await page.getByRole("button", { name: "Show more" }).click();\n      await page.waitForLoadState("networkidle");`;
  assert.deepEqual(quietAfterAClick(racy), [1]);
  assert.deepEqual(quietAfterAClick(`await box.press("Tab");\n  await box.page().waitForLoadState("networkidle");`), []);
  assert.deepEqual(quietAfterAClick(`await page.goto(url, { waitUntil: "networkidle" });`), []);
  assert.deepEqual(quietAfterAClick(`// await x.click();\n// await page.waitForLoadState("networkidle");`), []);
});

test("the shared wait lives in the kit once, and the day book does not keep a copy", () => {
  assert.match(read(join(DRIVE_DIR, "kit.mjs")), /export async function until\(/);
  assert.doesNotMatch(read(join(SCENARIO_DIR, "dayBook.mjs")), /async function until\(/, "dayBook keeps its own copy of until()");
  for (const f of ["dayBook.mjs", "listWindows.mjs", "einvoiceRecords.mjs"]) {
    assert.match(read(join(SCENARIO_DIR, f)), /import \{[^}]*\buntil\b[^}]*\} from "\.\.\/kit\.mjs"/, `${f} does not import until from the kit`);
  }
});
