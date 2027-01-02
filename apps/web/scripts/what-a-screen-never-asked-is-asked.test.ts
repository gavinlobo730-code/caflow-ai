/**
 * POST-A-998: the places where a screen left a fact out of its request and the server filled it in, found on 2-1-2027 when the browser's contract began to ask for
 * every fact with no question mark. Each is held here on the thing it got wrong; that no NEW one is left out is the type checker's work
 * (`apps/api/tests/test_a_fact_is_said_and_never_filled_in.py` and `contract/routes.generated.ts`).
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const read = (f: string) => fs.readFileSync(path.resolve(import.meta.dirname, "..", f), "utf8");

test("a return raised in one click carries the bill line's own credit, cess and unit", () => {
  const src = read("components/purchases/PurchaseBillViewDrawer.tsx");
  const made = [...src.matchAll(/service_catalogue_id: l\.service_catalogue_id \?\? undefined,([\s\S]*?)\}\)\);/g)].map((m) => m[1]);
  assert.equal(made.length, 2, "the debit note and the credit note made from a bill");
  for (const line of made) {
    assert.match(line, /\.\.\.blockedCreditPayload\(l\)/, "a return against a blocked line would reverse credit that was never claimed");
    for (const key of ["unit", "cess_rate_bps", "cess_specific_paise_per_unit"]) assert.match(line, new RegExp(`${key}: l\\.${key}`), key);
  }
});

test("a salary template starts with nothing filled in and sends every part of the pay", () => {
  const src = read("components/payroll/SalaryStructuresTab.tsx");
  assert.match(src, /const NEW_STRUCTURE = \{ name: "", basic: "", hra: "", da: "", lta: "", medical: "" \};/);
  for (const key of ["basic_percent", "hra_percent", "da_percent", "lta_percent", "medical_paise"]) assert.match(src, new RegExp(`${key}: `), key);
  assert.doesNotMatch(src, /pf_applicable|esi_applicable/, "the template claims a fund that is set on each employee");
});

test("who the person is starts on no answer, on both tax screens", () => {
  const planner = read("components/tax/DeductionsPlanner.tsx"), computation = read("app/clients/[id]/tax/computation/page.tsx");
  assert.match(planner, /age: "",\n  isResident: null,/);
  assert.match(planner, /cityType: "",/);
  assert.match(computation, /useState<AgeInTheYear>\(""\)/);
  for (const fact of ["isResident", "hraMetro"]) assert.match(computation, new RegExp(`const \\[${fact}, \\w+\\] = useState<boolean \\| null>\\(null\\)`), fact);
  assert.match(computation, /if \(unsaid\) \{ setComputeError\(unsaid\); return; \}/, "a tax is worked out before the person is described");
  assert.match(read("components/tax/CompanyRegime.tsx"), /const \[regime, setRegime\] = useState\(""\)/);
  assert.match(read("components/tax/TrustAndSociety.tsx"), /const \[societyRegime, setSocietyRegime\] = useState\(""\)/);
});

test("a benefit's facts start on no answer", () => {
  const src = read("components/payroll/EmployeeDrawer.tsx");
  const section = src.slice(src.indexOf("function PerquisitesSection("));
  for (const box of ["populationLakh", "accommodationMonths", "engineLitres", "carMonths", "loanMonths"]) assert.match(section, new RegExp(`const \\[${box}, \\w+\\] = useState\\(""\\)`), box);
  for (const box of ["employerOwns", "withDriver", "employerBearsRunning", "loanForDisease", "electricCar"]) assert.match(section, new RegExp(`const \\[${box}, \\w+\\] = useState<boolean \\| null>\\(null\\)`), box);
});

test("how an asset left, and what a recorded rate is for, are asked", () => {
  assert.match(read("components/fixed-assets/DisposalTab.tsx"), /const \[how, setHow\] = useState\(""\)/);
  assert.match(read("components/fixed-assets/DisposalTab.tsx"), /disposal_type:\s+how,/);
  assert.match(read("components/settings/RecordedRates.tsx"), /supply_type: kind,/);
});

// ── what a form starts on ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

/** A box that begins on a fact: a rate of tax, how money moved, what kind of person or thing it is, where somebody is. Each of these decided a figure, a ledger or a
 *  due date on nobody's word. A form begins on "Choose" and refuses the save. What decides only how a list is SHOWN (a tab, a filter, a year) is not one. */
const STARTS_ON_A_FACT = [
  /\bgst_?[rR]ate\w*: (?:18|1800|"18")(?![\d.])/,
  /\b\w*[mM]ode\b: "(?:bank|cash|road|NEFT)"/,
  /\b(?:entity_type|account_type|registration_type|gst_registration_type|filing_frequency|gst_filing_frequency|vehicle_type|transport_mode|depreciation_method|acquisition_mode|state_code|state|kind): +"(?!")[^"]+"(?: as [^,]+)?,?$/,
  /useState(?:<[^>]*>)?\((?:18|1800|"18"|"bank"|"cash"|"road"|"regular"|"monthly"|"27"|"Maharashtra"|"WDV"|"SL"|"paid"|"goods"|"services"|"26Q"|"Current"|"job_work"|"Executive"|"access"|"answered"|"Class 3"|"Expense"|"in"|"equity"|"Individual"|"Proprietorship"|"resigned"|"compensation"|"original"|"ITR-\d"|"AOC-4"|"booking"|"USD"|"eMudhra"|"physical_count_\w+")\)/,
];
/** What a box begins on that is no fact about anybody, with the reason. */
const NOT_A_FACT: Record<string, string> = {
  "lib/imports/mappers.ts": "the importers build a row from what the file says and refuse a blank",
  "app/tds/returns/page.tsx": "26Q is which of the quarter's statements is on the screen, and the picker says so above it",
  "components/sales/SalesCycleTab.tsx": "the kind of document is the tab the person opened",
};

test("no form starts on a fact nobody gave", () => {
  const root = path.resolve(import.meta.dirname, "..");
  const found: string[] = [];
  let read_ = 0;
  for (const top of ["app", "components", "lib"]) {
    for (const entry of fs.readdirSync(path.join(root, top), { recursive: true, withFileTypes: true })) {
      if (!entry.isFile() || !/\.tsx?$/.test(entry.name) || /\.test\.ts$|\.generated\.ts$/.test(entry.name)) continue;
      const file = path.relative(root, path.join(entry.parentPath, entry.name));
      if (NOT_A_FACT[file]) continue;
      const src = fs.readFileSync(path.join(root, file), "utf8");
      read_ += 1;
      // Only what a form begins on: a `useState(...)`, or an object named for the empty form.
      const starts = [...src.matchAll(/^.*useState\b.*$/gm)].map((m) => m[0]).concat(
        [...src.matchAll(/^( *)const \[[^\n]*useState(?:<[^\n]*>)?\(\{\n([\s\S]*?)\n\1\}\)/gm)].flatMap((m) => m[2].split("\n"))).concat(
        [...src.matchAll(/^(?:export )?const (?:EMPTY|BLANK|NEW|START|INITIAL)\w*\b[^=]*= (?:\{[^\n]*\};|\{\n[\s\S]*?\n\};)/gm)].flatMap((m) => m[0].split("\n")));
      for (const line of starts) if (STARTS_ON_A_FACT.some((re) => re.test(line))) found.push(`${file}: ${line.trim().slice(0, 140)}`);
    }
  }
  assert.ok(read_ > 400, `only ${read_} files were read`);
  assert.deepEqual(found, [], "these begin on an answer nobody gave: begin on nothing, offer \"Choose\", and refuse the save until it is chosen");
});

test("the rule sees the spellings it was written for", () => {
  for (const line of ['const [mode, setMode] = useState("bank");', "const EMPTY_LINE: InvoiceLine = { description: \"\", gst_rate: 18, unit: \"\" };", '  entity_type: "Proprietorship",', 'const [form, setForm] = useState("ITR-6");']) {
    assert.ok(STARTS_ON_A_FACT.some((re) => re.test(line)), line);
  }
  for (const line of ['const [mode, setMode] = useState("");', "gst_rate: null,", '  entity_type: "",', "gst_rate: 1800.5"]) assert.ok(!STARTS_ON_A_FACT.some((re) => re.test(line)), line);
});
