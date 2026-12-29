// There is ONE filing demo, and ENABLE_FILING_SIMULATION reaches it. Run with:
//   node --experimental-strip-types --test scripts/one-filing-demo-and-the-kill-switch-reaches-it.test.ts
//
// WHY THIS EXISTS
//     Until 2026-09-05 there were TWO demo-filing implementations, and the one
//     CLAUDE.md did not know about was the unsafe one.
//
//     components/DemoFilingModal, reachable from /deadlines, generated the demo
//     reference and ran the validation IN THE BROWSER (lib/filing/demoFiling),
//     then wrote the result straight to demo_filings over PostgREST. It never
//     called the server. So it never asked /api/filing-demo/capabilities, and
//     ENABLE_FILING_SIMULATION — which CLAUDE.md calls the KILL SWITCH, to be
//     set false on any deployment that records real filings — did not reach it.
//     Turning the flag off left that button simulating filings and persisting
//     references.
//
//     The shared framework does it properly: services/filing_demo/ builds the
//     stages, the flag gates the capabilities probe AND every preview endpoint,
//     and components/FilingDemoWizard renders whatever the server returns with
//     a banner and SPECIMEN badge it has no code path to omit.
//
//     Both are deleted. These assertions are INVERTED — their subject is code
//     that must never exist again — because "just add a Simulate button here
//     too, it's only a modal" is a change nobody would flag in review, and the
//     thing it would quietly cost is the kill switch.
//
// AND ONE MORE THING THAT MUST NEVER COME BACK: A CREDENTIAL FIELD
//     The wizard's OTP stage used to render a six-digit input and accept any
//     value. The STEP is real and stays — nearly every Indian return is signed
//     with an EVC or Aadhaar OTP — but the input is gone, along with the state
//     behind it. CLAUDE.md, on real filing: "an EVC OTP field in this app is a
//     credential capture surface whatever it is labelled." A demo that trains a
//     CA to type a portal OTP into their practice software is how that habit
//     arrives before the real thing does.
//
//     It is also the more faithful rendering, which is why removing it cost the
//     walk-through nothing: the code is typed on gst.gov.in or incometax.gov.in,
//     never in the software that prepared the return, so a field here taught the
//     step in the wrong PLACE.
//
//     The same inverted shape is used, for the same reason: "let them type
//     something, it's only a demo" is a change nobody would flag in review.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.resolve(import.meta.dirname, "..");

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name === "node_modules" || e.name === ".next" || e.name.startsWith(".")) continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.(ts|tsx)$/.test(e.name) && !p.includes(`${path.sep}scripts${path.sep}`)) out.push(p);
  }
  return out;
}

const SOURCES = walk(WEB);

function read(p: string) {
  return fs.readFileSync(p, "utf8");
}

test("the deleted browser-side demo modules are gone and stay gone", () => {
  for (const gone of [
    "components/DemoFilingModal.tsx",
    "components/DemoModeBanner.tsx",
    "lib/filing/demoFiling.ts",
    "lib/data/demoFilings.ts",
  ]) {
    assert.equal(
      fs.existsSync(path.join(WEB, gone)), false,
      `${gone} is back. It was the second filing-demo implementation and the ` +
      `one the kill switch could not reach — see the header of this file.`,
    );
  }
});

test("no screen generates a filing reference in the browser", () => {
  // The server owns the reference. Its demo flows return an honest
  // SIM-NOT-FILED value, and any realistic-looking one carries a SPECIMEN
  // badge at the point of display. A reference minted in the browser has
  // neither property and nothing to enforce them.
  const offenders = SOURCES.filter((p) =>
    /generateDemoReference|DEMO-ARN-|DEMO-SRN-|SIM-GST-/.test(read(p)));
  assert.deepEqual(
    offenders.map((p) => path.relative(WEB, p)), [],
    "a filing reference is being built in the browser",
  );
});

test("nothing writes demo_filings from the browser", () => {
  // rbac() never runs on a PostgREST call, so a write here is checked only by
  // RLS — and RLS cannot see ENABLE_FILING_SIMULATION at all.
  const offenders = SOURCES.filter((p) => {
    const src = read(p);
    return /from\(["']demo_filings["']\)/.test(src)
        && /\.(insert|upsert|update|delete)\(/.test(src);
  });
  assert.deepEqual(
    offenders.map((p) => path.relative(WEB, p)), [],
    "demo_filings is being written from the browser",
  );
});

test("every screen that offers a filing demo asks the server first", () => {
  // The dead-control rule, and the kill switch in one: a screen that renders
  // FilingDemoWizard must also probe capabilities, because only the server
  // knows whether demos are enabled and which flows this role may run.
  const users = SOURCES.filter((p) => /<FilingDemoWizard/.test(read(p)));
  assert.ok(users.length >= 5, `expected the wizard on the module screens, found ${users.length}`);
  for (const p of users) {
    assert.match(
      read(p), /fetchFilingDemoCapabilities/,
      `${path.relative(WEB, p)} renders FilingDemoWizard without probing capabilities`,
    );
  }
});

test("the firm-level GST workspaces offer the walk-through, for an approved return and only in the flow the server lists (POST-A-003)", () => {
  // Until now the walk-through was reachable only from each client's Compliance tab, so the two screens where a CA computes, approves, downloads
  // and marks a return as filed (the primary ones) had no control for it: a dead end for the demonstration the product relies on.
  for (const [file, flow, lookup] of [
    ["app/gst/gstr1/page.tsx", "gstr1", "getGSTR1Return"],
    ["app/gst/gstr3b/page.tsx", "gstr3b", "getGSTR3BReturn"],
  ] as const) {
    const src = read(path.join(WEB, file));
    assert.match(src, /fetchFilingDemoCapabilities\(\)\.then\(\(c\) => \{[^}]*c\.enabled \? c\.flows : \[\]/s, `${file} does not read the flows the server offers`);
    assert.match(src, new RegExp(`filingStatus === "ca_approved" && demoFlows\\.includes\\("${flow}"\\)`), `${file} offers the demo on something other than an approved return in the ${flow} flow`);
    assert.match(src, new RegExp(`<FilingDemoWizard flow="${flow}" clientId=\\{clientId\\} refData=\\{\\{ return_id: demo\\.id \\}\\}`), `${file} does not address the walk-through by the saved return`);
    assert.match(src, new RegExp(`await ${lookup}\\(clientId, toPeriod\\(yearMonth\\), result\\.gstin\\)`), `${file} does not look the saved return up for the registration it built`);
    assert.match(src, /Walk through the portal \(demo\)/, `${file} lost the control's label`);
  }
});

test("a walk-through's control says it walks through the portal, never that it files (the owner, 16-12-2026, POST-A-476)", () => {
  // "File (demo)" read to a CA as "this will file". Every control that opens the wizard is named for what it does.
  const offenders = SOURCES.filter((p) => /File \(demo\)/.test(read(p).replace(/\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "")));
  assert.deepEqual(offenders.map((p) => path.relative(WEB, p)), [], "a control still says File (demo)");
  const labelled = SOURCES.filter((p) => /<FilingDemoWizard/.test(read(p)) && /Walk through the portal \(demo\)/.test(read(p)));
  const users = SOURCES.filter((p) => /<FilingDemoWizard/.test(read(p)));
  assert.deepEqual(labelled.map((p) => path.relative(WEB, p)).sort(), users.map((p) => path.relative(WEB, p)).sort(),
    "a screen opens the wizard from a control that is not named Walk through the portal (demo)");
});

test("only what software could file or complete has a walk-through, and no TDS, PF, ESI or MCA screen offers one (POST-A-476, POST-A-739)", () => {
  // The owner retired the TDS, PF ECR, ESI and MCA walk-throughs on 16-12-2026: no software can file those, so no simulation of filing
  // them is shown; on 17-12-2026 the owner asked for the e-invoice and e-way bill ones, the two outputs software can complete. The
  // server's registry and every screen's flow are read, so a walk-through cannot come back, or appear, on one side only.
  const registry = fs.readFileSync(path.join(WEB, "..", "api", "services", "filing_demo", "__init__.py"), "utf8");
  const block = /FLOWS: dict = \{([\s\S]*?)\n\}/.exec(registry)?.[1] ?? "";
  const served = [...block.matchAll(/^\s*"([a-z0-9]+)":/gm)].map((m) => m[1]).sort();
  assert.deepEqual(served, ["einvoice", "eway", "gstr1", "gstr3b", "gstr9", "itr"], "the server's walk-throughs are not the six with a route");
  const asked = new Set<string>();
  for (const p of SOURCES) {
    for (const m of read(p).matchAll(/<FilingDemoWizard\s+flow="([a-z0-9]+)"/g)) asked.add(m[1]);
    // A screen that picks the flow at run time names each one it may pick as a literal `flow: "…"`.
    if (/<FilingDemoWizard\s+flow=\{/.test(read(p))) for (const m of read(p).matchAll(/flow:\s*"([a-z0-9]+)"/g)) asked.add(m[1]);
  }
  for (const flow of ["einvoice", "eway"]) assert.ok(asked.has(flow), `no screen offers the ${flow} walk-through the server has`);
  assert.ok(asked.size >= 3, "the screens' flows were not read");
  for (const flow of asked) assert.ok(served.includes(flow), `a screen opens a walk-through the server does not have: ${flow}`);
  for (const file of ["components/tds/TdsWorkspace.tsx", "app/tds/returns/page.tsx", "app/payroll/page.tsx",
    "components/payroll/PayrollWorkspace.tsx", "app/mca/page.tsx", "app/clients/[id]/compliance/mca/page.tsx"]) {
    const src = read(path.join(WEB, file));
    assert.doesNotMatch(src, /FilingDemoWizard|fetchFilingDemoCapabilities|demoFlows/, `${file} still offers a walk-through`);
    assert.doesNotMatch(src, /(?:PF ECR|ESI|File) \(demo\)/, `${file} still draws a walk-through button`);
  }
});

test("the wizard cannot render a result without its SPECIMEN badge and truth lines", () => {
  const src = read(path.join(WEB, "components/FilingDemoWizard.tsx"));
  assert.match(src, /SPECIMEN/, "the wizard lost its SPECIMEN badge");

  // THIS ASSERTION USED TO READ  assert.match(src, /DEMO — nothing is being filed/)
  // and it was a spelling of its own rule, in the shape this repository has now
  // had to fix five times. It asserted that a STRING was present in the source:
  // it could not tell a rendered banner from a commented-out one, could not tell
  // a sticky banner from one that scrolls away, and it failed on any rewording
  // however much better — which is what it did the day the wording moved into
  // `domain/filing_posture.py` so the server and the screen would stop stating
  // the product's filing position two different ways.
  //
  // What it cares about is that the banner EXISTS, is unmissable, and says what
  // the server says. The first two are asserted here; the third is asserted
  // from the Python side, in
  // apps/api/tests/test_one_filing_posture_and_the_browser_echoes_it.py,
  // because a guard written here would compare the browser against a copy of
  // itself.
  // The wizard is the shared dialog since POST-A-130. That dialog's scrolling panel has 16px of padding and holds a sticky box inside
  // its content edge, so the banner's offset is minus that padding (`-top-4`), which is what puts it on the panel's own top edge.
  // That it stays there while the body scrolls is measured in a browser (weekly group `last-dialogs`).
  // Its fill is the palette's own value for the amber it always was (`state.attention-hover` is #FEF3C7, Tailwind's amber-100), with
  // a solid `attention` rule beneath and the words in ink, so moving it onto the token file (POST-A-143, 10-12-2026) changed no colour
  // a person sees except the rule, which got darker.
  assert.match(
    src, /sticky -top-4[^"]*bg-state-attention-hover/,
    "the DEMO banner is no longer sticky — it must never scroll away, because " +
      "whoever glances at this screen, including somebody who did not watch it " +
      "start, has to see what it is",
  );
  assert.match(
    src, /\{posture\.headline\}/,
    "the banner no longer renders the served posture headline",
  );
  assert.match(
    src, /\{posture\.roadmap\}/,
    "the banner no longer renders what happens instead of filing, and what " +
      "would have to change — the sentence a CA asks for before they finish " +
      "the walk-through",
  );
});

test("the guard would actually catch a reference minted in the browser", () => {
  // The negative control. Without it a broken walk() — a wrong root, a filter
  // that excludes everything — would make all of the above pass for ever.
  assert.ok(SOURCES.length > 50, `walk() found only ${SOURCES.length} sources`);
  const sample = "const ref = 'DEMO-ARN-' + suffix;";
  assert.match(sample, /DEMO-ARN-/, "the pattern itself no longer matches");
});

test("the wizard takes no credential — no OTP field, no password field", () => {
  // CLAUDE.md, on real filing: "an EVC OTP field in this app is a credential
  // capture surface whatever it is labelled". The demo used to render one and
  // accept any six digits. The STEP stays — it is real, and every GST and
  // income-tax filing is signed that way — but the input is gone, and so is
  // the state behind it, because a component still holding a six-digit value
  // is one edit away from rendering a box for it again.
  //
  // It is also the more faithful rendering. The OTP is typed on gst.gov.in or
  // incometax.gov.in, never in the software that prepared the return, so a
  // field here taught the step in the wrong place.
  const src = read(path.join(WEB, "components/FilingDemoWizard.tsx"));
  assert.doesNotMatch(
    src, /<[iI]nput[^>]*\b(?:aria-label|placeholder)="[^"]*(?:OTP|otp|PIN|password)/,
    "the wizard has an OTP or credential input again",
  );
  assert.doesNotMatch(src, /type="password"/, "the wizard has a password field");
  assert.doesNotMatch(
    src, /setOtp|verifyOtp/,
    "the wizard is holding OTP state again — the input follows the state",
  );
  assert.match(
    src, /stage\?\.kind === "otp"/,
    "the otp STAGE must still render; it is the step that is real",
  );
});

/** The screens that ask for a password that is not a portal's: the person's own, on signing in, joining or changing it, and the one that opens
 *  a bank statement's PDF. Another screen that draws the shared password box is asked about here. */
const ASKS_FOR_ITS_OWN_PASSWORD = new Set([
  "app/login/page.tsx", "app/join/page.tsx", "app/portal/login/page.tsx", "app/settings/security/page.tsx", "components/banking/AccountsPanel.tsx",
]);

test("no screen anywhere collects a portal credential for a demo", () => {
  // Wider than the wizard: the point of deleting the field is that nobody
  // rebuilds it beside the wizard, the way the browser-side demo was built
  // beside the server one.
  const offenders = SOURCES.filter((p) => {
    const src = read(p);
    return /\b(?:demo|filing|evc|otp)/i.test(src)
        && (/<[iI]nput\b[^>]*type="password"/.test(src)
            || (/<PasswordField\b/.test(src) && !ASKS_FOR_ITS_OWN_PASSWORD.has(path.relative(WEB, p))));
  });
  assert.deepEqual(
    offenders.map((p) => path.relative(WEB, p)), [],
    "a filing screen is collecting a credential",
  );
});

test("the transmit stage says nothing is being sent, in its own frame", () => {
  // The stage that most looks like a real upload — ticks appearing one by one
  // — and the one most likely to be screenshotted mid-play. The sticky banner
  // says it too; this says it inside the frame the ticks are in, and it is
  // rendered unconditionally rather than supplied by a flow.
  const src = read(path.join(WEB, "components/FilingDemoWizard.tsx"));
  assert.match(src, /Nothing is being sent/);
});

test("the success panel cannot show its heading without disowning it", () => {
  // "✓ Filing successful" is what makes the walk-through recognisable and it
  // is the single most dangerous string in the product. It keeps its DEMO
  // badge and now carries a line saying whose words they are — rendered by
  // the component, so no server-side flow can leave it out.
  const src = read(path.join(WEB, "components/FilingDemoWizard.tsx"));
  assert.match(src, /Filing successful/);
  assert.match(src, /That is what the portal would say/);
  assert.match(src, /nothing was sent, and no return has been filed/);
});

test("the wizard shows what changes when the filing is real", () => {
  // Required of every flow server-side (services/filing_demo/common.envelope
  // will not build without it), so there is no empty state: the panel names
  // the registration that gates real filing and what the CA will do
  // differently. It is what makes the demo a sales asset rather than a toy.
  const src = read(path.join(WEB, "components/FilingDemoWizard.tsx"));
  assert.match(src, /when_this_is_real/);
  assert.match(src, /What changes when this is real/);
});

test("the credential guard would catch a field that came back", () => {
  // The negative control for the two credential tests above: assertions that
  // something is ABSENT prove nothing until the pattern is shown matching.
  const otpField = '<input value={otp} aria-label="OTP" className="..." />';
  assert.match(otpField, /<[iI]nput[^>]*\baria-label="[^"]*OTP/);
  const passwordField = '<input type="password" name="evc" />';
  assert.match(passwordField, /<[iI]nput[^>]*type="password"/);
  // and through the shared boxes, which is how a screen draws one now
  assert.match('<Input value={otp} aria-label="OTP" />', /<[iI]nput[^>]*\b(?:aria-label|placeholder)="[^"]*(?:OTP|otp|PIN|password)/);
  for (const file of ASKS_FOR_ITS_OWN_PASSWORD) assert.match(read(path.join(WEB, file)), /<PasswordField\b/, `${file} draws no password box now: take it off the list`);
});
