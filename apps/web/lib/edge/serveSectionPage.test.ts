/**
 * The Pages Functions that serve client pages answer with the right file and the site's security headers (POST-B-055).
 *
 * Cloudflare does not apply `_headers` to a Function's response, so a client page served this way carries only the headers the
 * Function sets. These tests hold that it sets every header `_headers` would have given the same address, read from the same
 * text, and that one Function file exists, wired the same way, for each section that holds client pages.
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  buildHeadersFile, EDGE_RULES_PATH as SCRIPT_RULES_PATH, edgeRulesJson, HSTS, headersFor, parseHeadersFile, patternMatches,
  PERMISSIONS_POLICY, REFERRER_POLICY, X_FRAME_OPTIONS,
} from "../../scripts/security-headers.mjs";
import { KNOWN_ROUTE_SHAPES } from "../workspace/knownRoutes.generated.ts";
import { sectionsWithDynamicPages } from "./sectionPages.ts";
import {
  BASELINE_HEADERS, EDGE_RULES_PATH, forgetHeaderRules, headerPatternMatches, headersForPath, PAGE_FILE_HEADER, serveSectionPage,
} from "./serveSectionPage.ts";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const WEB = path.join(HERE, "..", "..");
const HEADERS_TEXT = buildHeadersFile({
  apiUrl: "https://api.example.test",
  supabaseUrl: "https://db.example.test",
  sentryDsn: undefined,
  mode: "report-only",
}).content;
const RULES = parseHeadersFile(HEADERS_TEXT);

/** A stand-in for the static files: answers what it holds, 404 otherwise, and remembers what it was asked. */
function assets(files: Record<string, string>) {
  const asked: string[] = [];
  return {
    asked,
    async fetch(request: Request): Promise<Response> {
      const p = new URL(request.url).pathname;
      asked.push(`${request.method} ${p}`);
      if (p in files) return new Response(files[p], { status: 200, headers: { "content-type": "text/html", etag: "e1" } });
      return new Response("not found", { status: 404, headers: { "content-type": "text/html" } });
    },
  };
}

test("a client page is answered with its pre-built file at the address the browser asked for, with the security headers", async () => {
  const a = assets({ "/clients/_placeholder/accounting/": "<html>accounting</html>" });
  const res = await serveSectionPage(new Request("https://app.example/clients/c-1/accounting?tab=journal"), a, KNOWN_ROUTE_SHAPES, RULES);
  assert.equal(res.status, 200);
  assert.equal(await res.text(), "<html>accounting</html>");
  assert.deepEqual(a.asked, ["GET /clients/_placeholder/accounting/"]);
  assert.equal(res.headers.get("x-frame-options"), "DENY");
  assert.equal(res.headers.get("etag"), "e1", "the file's own headers are kept");
  assert.equal(res.headers.get(PAGE_FILE_HEADER), "/clients/_placeholder/accounting/", "it says which file answered");
  for (const [name, value] of Object.entries(headersFor(RULES, "/clients/c-1/accounting"))) {
    assert.equal(res.headers.get(name), value, `${name} is what _headers gives the address`);
  }
  assert.ok(res.headers.get("content-security-policy-report-only")?.includes("https://api.example.test"));
});

test("page data is answered from the pre-built page data", async () => {
  const a = assets({ "/clients/_placeholder/year-end/_placeholder/index.txt": "rsc" });
  const res = await serveSectionPage(new Request("https://app.example/clients/c-1/year-end/eng-7.txt"), a, KNOWN_ROUTE_SHAPES, RULES);
  assert.equal(res.status, 200);
  assert.deepEqual(a.asked, ["GET /clients/_placeholder/year-end/_placeholder/index.txt"]);
});

test("an address that is not a page, and a request that is not a read, go to the static files untouched, headers still set", async () => {
  const a = assets({});
  const missing = await serveSectionPage(new Request("https://app.example/clients/c-1/nothing-here/"), a, KNOWN_ROUTE_SHAPES, RULES);
  assert.equal(missing.status, 404);
  assert.equal(missing.headers.get("x-content-type-options"), "nosniff");
  assert.equal(missing.headers.get(PAGE_FILE_HEADER), null, "no file was picked, so none is named");
  await serveSectionPage(new Request("https://app.example/clients/c-1/accounting", { method: "POST", body: "x" }), a, KNOWN_ROUTE_SHAPES, RULES);
  assert.deepEqual(a.asked, ["GET /clients/c-1/nothing-here/", "POST /clients/c-1/accounting"]);
});

test("a section's own list page is asked for as it is", async () => {
  const a = assets({ "/health/critical/": "<html>critical</html>" });
  const res = await serveSectionPage(new Request("https://app.example/health/critical/"), a, KNOWN_ROUTE_SHAPES, RULES);
  assert.equal(await res.text(), "<html>critical</html>");
  assert.deepEqual(a.asked, ["GET /health/critical/"]);
});

test("the header matching is the same rule as the one that writes and checks _headers", () => {
  const paths = ["/", "/clients/x/", "/a.b", "/x*y", "/_next/static/a.js"];
  for (const pattern of ["/*", "/clients/*", "/a.b", "/x*y", "/"]) {
    for (const p of paths) assert.equal(headerPatternMatches(pattern, p), patternMatches(pattern, p), `${pattern} vs ${p}`);
  }
  for (const p of paths) assert.deepEqual(headersForPath(RULES, p), headersFor(RULES, p));
});

test("the rules the build publishes for the Functions are exactly the rules of _headers, at the address the Functions read", () => {
  assert.deepEqual(JSON.parse(edgeRulesJson(HEADERS_TEXT)), { rules: RULES });
  assert.equal(EDGE_RULES_PATH, SCRIPT_RULES_PATH);
});

test("with no rules given, the Function reads the published rules once and applies them", async () => {
  forgetHeaderRules();
  const a = assets({ "/clients/_placeholder/": "<html>client</html>", [EDGE_RULES_PATH]: edgeRulesJson(HEADERS_TEXT) });
  const first = await serveSectionPage(new Request("https://app.example/clients/c-1/"), a, KNOWN_ROUTE_SHAPES);
  await serveSectionPage(new Request("https://app.example/clients/c-2/"), a, KNOWN_ROUTE_SHAPES);
  assert.ok(first.headers.get("content-security-policy-report-only")?.includes("https://db.example.test"));
  assert.deepEqual(a.asked.filter((x) => x.endsWith(".json")), [`GET ${EDGE_RULES_PATH}`], "read once, then remembered");
  forgetHeaderRules();
});

test("if the published rules cannot be read, the page is still served, with the fixed headers, and the next request tries again", async () => {
  forgetHeaderRules();
  const a = assets({ "/clients/_placeholder/": "<html>client</html>" });
  const res = await serveSectionPage(new Request("https://app.example/clients/c-1/"), a, KNOWN_ROUTE_SHAPES);
  assert.equal(res.status, 200);
  assert.equal(res.headers.get("x-frame-options"), "DENY");
  assert.equal(res.headers.get("content-security-policy-report-only"), null);
  await serveSectionPage(new Request("https://app.example/clients/c-2/"), a, KNOWN_ROUTE_SHAPES);
  assert.equal(a.asked.filter((x) => x.endsWith(".json")).length, 2);
  forgetHeaderRules();
});

test("the fixed headers are the script's own fixed values, every one of them", () => {
  const fixed = Object.fromEntries(BASELINE_HEADERS[0].headers);
  assert.deepEqual(fixed, {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": X_FRAME_OPTIONS,
    "Referrer-Policy": REFERRER_POLICY,
    "Permissions-Policy": PERMISSIONS_POLICY,
    "Strict-Transport-Security": HSTS,
  });
  const offHeaders = parseHeadersFile(buildHeadersFile({ apiUrl: "https://a.test", supabaseUrl: "https://b.test", mode: "off" }).content);
  assert.deepEqual(BASELINE_HEADERS, offHeaders, "what _headers holds with the content security policy switched off");
});

test("one Function file serves each section that holds client pages, and each is wired the same way", () => {
  const sections = sectionsWithDynamicPages(KNOWN_ROUTE_SHAPES);
  const dir = path.join(WEB, "functions");
  const onDisk = fs.readdirSync(dir).filter((n) => fs.statSync(path.join(dir, n)).isDirectory()).sort();
  assert.deepEqual(onDisk, sections, "a new section with a page under a dynamic segment needs its own Function file");
  const bodies = sections.map((s) => fs.readFileSync(path.join(dir, s, "[[path]].js"), "utf8").replace(new RegExp(`/${s}/`, "g"), "/<section>/"));
  assert.ok(bodies.every((b) => b === bodies[0]), "the three files differ only in the section they name");
  for (const wanted of ["serveSectionPage(request, env.ASSETS, KNOWN_ROUTE_SHAPES)", '"../../lib/workspace/knownRoutes.generated.ts"']) {
    assert.ok(bodies[0].includes(wanted), wanted);
  }
  assert.ok(!/generated\/|from "\.\.\/\.\.\/out/.test(bodies[0]), "a Function imports nothing the build writes: Cloudflare compiles it first");
});
