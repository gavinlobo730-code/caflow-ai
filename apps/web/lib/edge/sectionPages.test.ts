/**
 * The code that picks a client page's pre-built file answers every page of the tree in the sections it serves, with the
 * page's own file (POST-B-055, decision D26). Until 19-12-2026 the yardstick here was the redirect file built from the
 * same app/ tree; once the Functions had answered every address live the file was deleted (POST-A-652), so the yardstick
 * is now the page tree itself: each page's file is worked out here from its own shape, not by asking the code under test.
 * The live check (scripts/check-live-redirects.mjs) asks the site the same addresses and its test holds the two equal.
 */
import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { walkPages } from "../../scripts/walk-pages.mjs";
import { KNOWN_ROUTE_SHAPES } from "../workspace/knownRoutes.generated.ts";
import { matchShape, pageFor, readAddress, sectionsWithDynamicPages, type PageShape } from "./sectionPages.ts";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const APP_DIR = path.join(HERE, "..", "..", "app");
const SHAPES: readonly PageShape[] = KNOWN_ROUTE_SHAPES;
const SECTIONS = sectionsWithDynamicPages(SHAPES);
const SAMPLES = ["probe", "7f3c2a1e-0b4d-4c6e-9a8f-1d2e3f4a5b6c"];

const fill = (shape: PageShape, value: string) => "/" + shape.map((s) => (s.startsWith(":") ? value : s)).join("/");
const PARTS = ["__next._tree.txt", "__next.clients.$d$id.sales.__PAGE__.txt"];
const forms = (base: string) => [base, `${base}/`, `${base}.txt`, `${base}/index.txt`, ...PARTS.map((p) => `${base}/${p}`)];
const ownFile = (shape: PageShape) => "/" + shape.map((s) => (s.startsWith(":") ? "_placeholder" : s)).join("/") + "/";

test("the shapes the Functions serve from are the page tree's, as it stands", () => {
  const tree = (walkPages(APP_DIR) as string[][]).map((s) => s.join("/")).sort();
  assert.deepEqual(SHAPES.map((s) => s.join("/")).sort(), tree, "knownRoutes.generated.ts is stale: run `node scripts/generate-known-routes.js`");
});

test("the sections that need the code are the three that hold a page under a dynamic segment, read from the pages", () => {
  assert.deepEqual(SECTIONS, ["clients", "health", "relationships"]);
});

test("every page in the three sections, in all five address shapes and with two kinds of id, gets its own file", () => {
  let checked = 0;
  const differ: object[] = [];
  for (const shape of SHAPES.filter((s) => SECTIONS.includes(s[0]))) {
    const own = ownFile(shape);
    for (const value of SAMPLES) {
      for (const url of forms(fill(shape, value))) {
        checked++;
        const part = PARTS.find((p) => url.endsWith(`/${p}`));
        const want = part ? own + part : url.endsWith(".txt") ? `${own}index.txt` : own;
        const code = pageFor(url, SHAPES);
        if (code !== want) differ.push({ url, want, code });
      }
    }
  }
  assert.ok(checked > 300, `addresses checked: ${checked}`);
  assert.deepEqual(differ, []);
});

test("a real page beside a client's page is never taken for a client id", () => {
  assert.equal(pageFor("/health/critical", SHAPES), "/health/critical/");
  assert.equal(pageFor("/health/critical.txt", SHAPES), "/health/critical/index.txt");
  assert.equal(pageFor("/health/some-client", SHAPES), "/health/_placeholder/");
  assert.equal(pageFor("/clients/index.txt", SHAPES), "/clients/index.txt", "the list's own page data, not a client's");
  assert.equal(pageFor("/clients/__next._tree.txt", SHAPES), "/clients/__next._tree.txt", "the list's own tree, not a client's");
  assert.equal(pageFor("/health/critical/__next._tree.txt", SHAPES), "/health/critical/__next._tree.txt");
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
  assert.equal(pageFor("/clients/abc/no-such-section/__next._tree.txt", SHAPES), null);
  assert.equal(pageFor("/clients/abc/../__next._tree.txt", SHAPES), null);
  assert.equal(pageFor("/clients/../accounting/", SHAPES), null);
  assert.equal(readAddress("relative/path"), null);
});

test("the matcher prefers the page with fewer dynamic segments whatever order the shapes come in", () => {
  const shapes: PageShape[] = [["x", ":id"], ["x", "fixed"]];
  assert.deepEqual(matchShape(["x", "fixed"], shapes), ["x", "fixed"]);
  assert.deepEqual(matchShape(["x", "fixed"], [...shapes].reverse()), ["x", "fixed"]);
  assert.deepEqual(matchShape(["x", "other"], shapes), ["x", ":id"]);
});
