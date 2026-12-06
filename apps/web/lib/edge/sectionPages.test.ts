/**
 * The code that picks a client page's pre-built file answers every address the redirect file answers, the same way
 * (POST-B-055, decision D26). lib/edge/sectionPages.ts is meant to REPLACE public/_redirects, so its claim is equivalence:
 * the yardstick here is the redirect file built from the same app/ tree and read by the same resolver the live check uses
 * (scripts/check-live-redirects.mjs), not a list of addresses written by hand.
 */
import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { buildRedirectsFile } from "../../scripts/generate-redirects.js";
import { deriveProbes, parseRules, resolve } from "../../scripts/check-live-redirects.mjs";
import { KNOWN_ROUTE_SHAPES } from "../workspace/knownRoutes.generated.ts";
import { matchShape, pageFor, readAddress, sectionsWithDynamicPages, type PageShape } from "./sectionPages.ts";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const APP_DIR = path.join(HERE, "..", "..", "app");
const RULES = parseRules(buildRedirectsFile(APP_DIR)).filter((r: { status: string }) => r.status === "200");
const SHAPES: readonly PageShape[] = KNOWN_ROUTE_SHAPES;
const SECTIONS = sectionsWithDynamicPages(SHAPES);
const SAMPLES = ["probe", "7f3c2a1e-0b4d-4c6e-9a8f-1d2e3f4a5b6c"];

const fill = (shape: PageShape, value: string) => "/" + shape.map((s) => (s.startsWith(":") ? value : s)).join("/");
const forms = (base: string) => [base, `${base}/`, `${base}.txt`, `${base}/index.txt`];

test("the sections that need the code are the three the redirect file serves, read from the pages", () => {
  assert.deepEqual(SECTIONS, ["clients", "health", "relationships"]);
  const ruleSections = new Set(RULES.filter((r: { from: string }) => /[:*]/.test(r.from)).map((r: { from: string }) => r.from.split("/")[1]));
  assert.deepEqual([...ruleSections].sort(), SECTIONS, "every dynamic rule of the redirect file is in a section the code serves");
});

test("every address the redirect file's own probes ask for gets the same file from the code", () => {
  const { probes, misrouted } = deriveProbes(RULES);
  assert.deepEqual(misrouted, [], "the redirect file itself answers every page");
  assert.ok(probes.length > 100, `probes: ${probes.length}`);
  const differ = probes
    .map((p: { url: string; target: string }) => ({ url: p.url, file: p.target, code: pageFor(p.url, SHAPES) }))
    .filter((d: { file: string; code: string | null }) => d.code !== d.file);
  assert.deepEqual(differ, []);
});

test("every page in the three sections, in all four address shapes and with two kinds of id, gets the redirect file's answer", () => {
  let checked = 0;
  const differ: object[] = [];
  for (const shape of SHAPES.filter((s) => SECTIONS.includes(s[0]))) {
    for (const value of SAMPLES) {
      for (const url of forms(fill(shape, value))) {
        const hit = resolve(RULES, url);
        const code = pageFor(url, SHAPES);
        if (hit) {
          checked++;
          if (code !== hit.target) differ.push({ url, file: hit.target, code });
        } else {
          // No rule: the export's own file answers it. The code must not rewrite it to some other page.
          const own = url.endsWith(".txt") ? `${url.replace(/(\/index)?\.txt$/, "")}/index.txt` : `${url.replace(/\/$/, "")}/`;
          if (code !== own) differ.push({ url, file: "(the file at this address)", code });
        }
      }
    }
  }
  assert.ok(checked > 300, `addresses checked against a rule: ${checked}`);
  assert.deepEqual(differ, []);
});

test("a real page beside a client's page is never taken for a client id", () => {
  assert.equal(pageFor("/health/critical", SHAPES), "/health/critical/");
  assert.equal(pageFor("/health/critical.txt", SHAPES), "/health/critical/index.txt");
  assert.equal(pageFor("/health/some-client", SHAPES), "/health/_placeholder/");
  assert.equal(pageFor("/clients/index.txt", SHAPES), "/clients/index.txt", "the list's own page data, not a client's");
  assert.equal(pageFor("/clients/abc/year-end/xbrl/", SHAPES), "/clients/_placeholder/year-end/xbrl/", "not an engagement called xbrl");
  assert.equal(pageFor("/clients/abc/year-end/eng-1/", SHAPES), "/clients/_placeholder/year-end/_placeholder/");
  assert.equal(pageFor("/clients/abc/sales/invoices/inv-9/edit", SHAPES), "/clients/_placeholder/sales/invoices/_placeholder/edit/");
});

test("no two pages could claim the same address equally", () => {
  const clash: string[] = [];
  const dyn = (s: PageShape) => s.filter((x) => x.startsWith(":")).length;
  for (let i = 0; i < SHAPES.length; i++) {
    for (let j = i + 1; j < SHAPES.length; j++) {
      const a = SHAPES[i];
      const b = SHAPES[j];
      if (a.length !== b.length || dyn(a) !== dyn(b)) continue;
      if (a.every((s, k) => s === b[k] || s.startsWith(":") || b[k].startsWith(":"))) clash.push(`${a.join("/")} | ${b.join("/")}`);
    }
  }
  assert.deepEqual(clash, []);
});

test("an address that is not a page is passed on untouched", () => {
  assert.equal(pageFor("/clients/abc/no-such-section/", SHAPES), null);
  assert.equal(pageFor("/clients/abc/accounting/logo.png", SHAPES), null);
  assert.equal(pageFor("/clients//accounting/", SHAPES), null);
  assert.equal(pageFor("/clients/../accounting/", SHAPES), null);
  assert.equal(readAddress("relative/path"), null);
});

test("the matcher prefers the page with fewer dynamic segments whatever order the shapes come in", () => {
  const shapes: PageShape[] = [["x", ":id"], ["x", "fixed"]];
  assert.deepEqual(matchShape(["x", "fixed"], shapes), ["x", "fixed"]);
  assert.deepEqual(matchShape(["x", "fixed"], [...shapes].reverse()), ["x", "fixed"]);
  assert.deepEqual(matchShape(["x", "other"], shapes), ["x", ":id"]);
});
