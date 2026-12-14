// A text a person reads in the product names the product through lib/brand.ts, never spelled out, so a rename is one edit (POST-A-508).
//
// Run with:
//   node --experimental-strip-types --test scripts/the-product-is-named-through-one-constant.test.ts
//
// WHAT WAS WRONG (19-11-2026, the owner, from a screenshot that still said "Caflow"): the name was typed by hand in 172 places in the
// product's screens and libraries and no one place held it, so a rename would have been a sweep, and a missed sentence reads as another
// company's product. lib/brand.ts holds PRODUCT_NAME and AI_NAME now and every sentence, title and label reads them.
//
// THE RULE: no source file under app, components or lib, outside lib/brand.ts, spells the name outside a comment. The static files the browser
// loads without the app's code cannot import a constant, so they are listed below and each must carry the name PRODUCT_NAME holds today: a
// rename changes the constant, this test then names every static file still to edit, and nothing else needs finding. The public site holds
// its own copy (apps/marketing/lib/brand.ts, a separate build) and is scanned by the same rule; the copies, and the server's, must agree. The
// lower-case `practicesync` of a host name is an identifier, not the name. The server keeps the same rule in apps/api/tests/test_the_product_is_named_through_one_constant.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { AI_NAME, PRODUCT_NAME } from "../lib/brand.ts";
import { stripComments } from "./stripComments.ts";

const WEB = path.resolve(import.meta.dirname, "..");
const MARKETING = path.resolve(WEB, "..", "marketing");
const ROOTS = ["app", "components", "lib"];
const BRANDS = [path.join(WEB, "lib", "brand.ts"), path.join(MARKETING, "lib", "brand.ts")];
/** Plain-JavaScript tools that put the name on something a person sees; they read lib/brand.ts as text. */
const TOOLS = ["scripts/smoke-walk.mjs", "../marketing/scripts/build-og-image.mjs"];

/** The static files, each with the forms of the name it must carry. */
const STATIC: Record<string, string[]> = {
  "public/offline.html": [`Can't reach ${PRODUCT_NAME}`, `aria-label="${PRODUCT_NAME}"`],
  "public/manifest.json": [`"name": "${AI_NAME}"`, `"short_name": "${PRODUCT_NAME}"`],
  "public/logo.svg": [`aria-label="${PRODUCT_NAME}"`],
  "../platform-admin/src/index.html": [`<span>${PRODUCT_NAME}</span>`, `Every firm on ${PRODUCT_NAME}`],
};

export function spelledOut(code: string): number {
  return (code.match(/PracticeSync/g) ?? []).length;
}

function sourceFiles(): string[] {
  const out: string[] = [];
  const walk = (dir: string) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, e.name);
      if (e.isDirectory()) { if (!["node_modules", ".next", "out"].includes(e.name)) walk(full); continue; }
      if (/\.(ts|tsx)$/.test(e.name) && !/\.test\.(ts|tsx)$/.test(e.name) && !BRANDS.includes(full)) out.push(full);
    }
  };
  for (const app of [WEB, MARKETING]) for (const r of ROOTS) walk(path.join(app, r));
  return out;
}

test("the detector counts the name in code and not in a comment or a host name", () => {
  assert.equal(spelledOut(stripComments('<p>Welcome to PracticeSync</p>')), 1);
  assert.equal(spelledOut(stripComments("// PracticeSync does this\nconst a = 1;")), 0);
  assert.equal(spelledOut(stripComments("const host = 'practicesync.pages.dev';")), 0, "a host name is not the name");
  assert.equal(spelledOut(stripComments("<p>{PRODUCT_NAME} does not</p>")), 0);
});

test("the constants hold the name, and the product reads them, so the rule is not vacuous", () => {
  assert.equal(PRODUCT_NAME, "PracticeSync");
  assert.equal(AI_NAME, `${PRODUCT_NAME} AI`);
  const files = sourceFiles();
  assert.ok(files.length > 330, `only ${files.length} product and public-site source files were scanned`);
  const readers = files.filter((f) => /from "(@\/lib\/brand|(\.\.?\/)+(lib\/)?brand\.ts)"/.test(fs.readFileSync(f, "utf8")));
  assert.ok(readers.length >= 50, `only ${readers.length} files read lib/brand.ts`);
});

test("no screen, title or label spells the product's name outside lib/brand.ts", () => {
  const found = sourceFiles()
    .filter((f) => spelledOut(stripComments(fs.readFileSync(f, "utf8"))) > 0)
    .map((f) => path.relative(WEB, f));
  assert.deepEqual(found, [], `a text a person reads spells the product's name; read PRODUCT_NAME or AI_NAME from lib/brand.ts:\n  ${found.join("\n  ")}`);
});

test("each static file the browser loads without the app's code carries the name lib/brand.ts holds", () => {
  for (const [rel, forms] of Object.entries(STATIC)) {
    const text = fs.readFileSync(path.join(WEB, rel), "utf8");
    for (const form of forms) assert.ok(text.includes(form), `${rel} does not carry «${form}»: after a rename, edit it to the new name`);
  }
});

test("the public site's copy and the server's copy hold the same name", () => {
  const site = fs.readFileSync(path.join(MARKETING, "lib", "brand.ts"), "utf8");
  assert.match(site, new RegExp(`export const PRODUCT_NAME = "${PRODUCT_NAME}";`), "apps/marketing/lib/brand.ts names the product differently");
  const server = fs.readFileSync(path.resolve(WEB, "..", "api", "core", "brand.py"), "utf8");
  assert.match(server, new RegExp(`^PRODUCT_NAME = "${PRODUCT_NAME}"$`, "m"), "apps/api/core/brand.py names the product differently");
});

test("the plain-JavaScript tools that print the name read it from lib/brand.ts", () => {
  for (const rel of TOOLS) {
    const code = stripComments(fs.readFileSync(path.join(WEB, rel), "utf8"));
    assert.equal(spelledOut(code), 0, `${rel} spells the product's name; read it from lib/brand.ts`);
    assert.match(code, /lib", "brand\.ts"/, `${rel} does not read lib/brand.ts`);
  }
});
