// The live page check asks the right URLs, reads the answers honestly, and fails when it should (ops-25, POST-A-652).
// Run with: node --experimental-strip-types --test scripts/check-live-redirects.test.ts
//
// WHAT CANNOT BE TESTED HERE, SAID FIRST
//   Whether Cloudflare runs the Pages Functions for these addresses is a fact about Cloudflare. It was measured against
//   the production site when this check was restated (19-12-2026: 198 of 198 URLs answered, every one carrying the
//   Functions' x-page-file header, and the control a 404), and it is measured again every time the workflow runs. What
//   these tests pin is everything AROUND that: which URLs are derived from the page tree, what counts as a failure, and
//   that a site which serves the wrong page, answers without the Functions, redirects, answers everything or is down
//   comes back RED.
//
//   The server below emulates the Functions with the REAL rule (lib/edge/sectionPages.ts) over a set of files, so the
//   checker is tested against the code it watches, and a hook can break one answer to watch the checker say so.
//
// NEGATIVE CONTROLS — each applied to check-live-redirects.mjs, measured, reverted:
//
//   | control                                                   | tests that fail |
//   |-----------------------------------------------------------|-----------------|
//   | stop requiring the x-page-file header                     | 2               |
//   | drop the body comparison in judge()                       | 1               |
//   | stop reporting 3xx as a failure                           | 1               |
//   | accept any control answer, not only 404                   | 1               |
//   | never retry                                               | 1               |
//   | stop checking the content type                            | 1               |
//   | ask only the bare and slash shapes, not the page data     | 4               |
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import type { AddressInfo } from "node:net";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";
import { CONTROL_PATH, PAGE_FILE_HEADER, PRODUCTION_URL, deriveProbes, pageDataParts, run, sectionsOf } from "./check-live-redirects.mjs";
import { walkPages } from "./walk-pages.mjs";
import { pageFor, sectionsWithDynamicPages } from "../lib/edge/sectionPages.ts";
import { PAGE_FILE_HEADER as FUNCTIONS_HEADER } from "../lib/edge/serveSectionPage.ts";
import { KNOWN_ROUTE_SHAPES } from "../lib/workspace/knownRoutes.generated.ts";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const WEB = path.join(HERE, "..");
const WORKFLOW = path.join(WEB, "..", "..", ".github", "workflows", "live-redirects.yml");
const SHAPES: string[][] = walkPages(path.join(WEB, "app"));

type Probe = { kind: "dynamic" | "page"; page: string; url: string; target: string };
const { sections, probes } = deriveProbes(SHAPES) as { sections: string[]; probes: Probe[] };

// ── which URLs are asked ───────────────────────────────────────────────────────

test("every page of the three sections is asked for: a client's page in four shapes, a real page in two, and each in the two parts of its data", () => {
  assert.deepEqual(sections, ["clients", "health", "relationships"]);
  const byPage = new Map<string, Probe[]>();
  for (const p of probes) byPage.set(p.page, [...(byPage.get(p.page) ?? []), p]);
  const expected = SHAPES.filter((s) => s.length > 0 && sections.includes(s[0]));
  assert.equal(byPage.size, expected.length, "one entry per page of the three sections");
  for (const shape of expected) {
    const asked = byPage.get("/" + shape.join("/")) ?? [];
    assert.equal(asked.length, (shape.some((s) => s.startsWith(":")) ? 4 : 2) + 2, `/${shape.join("/")}`);
  }
  assert.ok(probes.length > 150, `URLs: ${probes.length}`);
  assert.ok(probes.every((p) => !p.url.includes("_placeholder")), "an address is asked with a real-looking id, never the placeholder");
});

test("the file each URL should get is read off the page's own shape", () => {
  const target = (url: string) => probes.find((p) => p.url === url)?.target;
  assert.equal(target("/clients/probe/accounting"), "/clients/_placeholder/accounting/");
  assert.equal(target("/clients/probe/accounting/"), "/clients/_placeholder/accounting/");
  assert.equal(target("/clients/probe/accounting.txt"), "/clients/_placeholder/accounting/index.txt");
  assert.equal(target("/clients/probe/accounting/index.txt"), "/clients/_placeholder/accounting/index.txt");
  assert.equal(target("/clients/probe/year-end/probe/"), "/clients/_placeholder/year-end/_placeholder/");
  assert.equal(target("/health/critical/"), "/health/critical/", "a real page beside a client's page is its own file");
  assert.equal(target("/clients/index.txt"), "/clients/index.txt", "the list's own page data, not a client's");
});

test("the parts of a page's data are asked for by the names the framework itself builds and fetches them under", async () => {
  // A part's name is Next's own business and may change with it. Held to the function Next names them with, so an update that
  // renames them fails here and not on every click into a client.
  const encoder = createRequire(import.meta.url).resolve("next/dist/shared/lib/segment-cache/segment-value-encoding.js");
  const { convertSegmentPathToStaticExportFilename: nameOf, createSegmentRequestKeyPart: partOf } = (await import(pathToFileURL(encoder).href)) as {
    convertSegmentPathToStaticExportFilename: (segmentPath: string) => string;
    createSegmentRequestKeyPart: (segment: unknown) => string;
  };
  const anId = partOf(["id", "a-real-client", "d", null]);
  const names = (...shape: string[]) => pageDataParts(shape) as string[];
  assert.deepEqual(names("clients", ":id", "sales"), [nameOf("/_tree"), nameOf(`/clients/${anId}/sales/__PAGE__`)]);
  assert.deepEqual(names("health", "critical"), [nameOf("/_tree"), nameOf("/health/critical/__PAGE__")]);
  const target = (url: string) => probes.find((p) => p.url === url)?.target;
  assert.equal(target("/clients/probe/sales/__next._tree.txt"), "/clients/_placeholder/sales/__next._tree.txt");
});

test("the sections the check asks are the ones the Functions serve, each with a Function of its own", () => {
  assert.deepEqual(sectionsOf(SHAPES), sectionsWithDynamicPages(KNOWN_ROUTE_SHAPES));
  const functions = fs.readdirSync(path.join(WEB, "functions"), { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name).sort();
  assert.deepEqual(functions, sections, "a section with a page under a dynamic segment and no Function would 404 on every reload");
  for (const section of sections) assert.ok(fs.existsSync(path.join(WEB, "functions", section, "[[path]].js")), `functions/${section}/[[path]].js`);
  assert.equal(PAGE_FILE_HEADER, FUNCTIONS_HEADER, "the check reads the header the Functions write");
});

test("every URL the check asks gets, from the Functions' rule, the file the check expects", () => {
  const differ = probes.filter((p) => pageFor(p.url, KNOWN_ROUTE_SHAPES) !== p.target).map((p) => `${p.url}: ${pageFor(p.url, KNOWN_ROUTE_SHAPES)} != ${p.target}`);
  assert.deepEqual(differ, []);
});

// ── an emulated site, and the checker against it ───────────────────────────────

type Reply = { status: number; type?: string; body?: string; location?: string; pageFile?: string | null };
type Hook = (pathname: string, count: number) => Reply | undefined;

/** The files the export builds for the pages asked: every target, page and page data. */
const FILES = new Set(probes.map((p) => p.target));

async function emulate(hook: Hook = () => undefined) {
  const seen = new Map<string, number>();
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url ?? "/", "http://x").pathname;
    const count = (seen.get(pathname) ?? 0) + 1;
    seen.set(pathname, count);
    let reply = hook(pathname, count);
    if (!reply) {
      // What the Functions do: pick the file by the real rule, answer it in place, and name it in the header.
      const chosen = sections.includes(pathname.split("/")[1]) ? pageFor(pathname, KNOWN_ROUTE_SHAPES) : null;
      const served = chosen ?? pathname;
      reply = FILES.has(served)
        ? { status: 200, type: served.endsWith(".txt") ? "text/plain" : "text/html", body: `file:${served}`, pageFile: chosen }
        : { status: 404, type: "text/html", body: "not found", pageFile: chosen };
    }
    res.writeHead(reply.status, {
      "content-type": reply.type ?? "text/html",
      ...(reply.location ? { location: reply.location } : {}),
      ...(reply.pageFile ? { [PAGE_FILE_HEADER]: reply.pageFile } : {}),
    });
    res.end(reply.body ?? "");
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return {
    base,
    seen,
    close: () => new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); }),
  };
}

const FAST = { attempts: 1, retryDelayMs: 0, timeoutMs: 2000 } as const;
const problems = (out: { failures: { url: string; problem: string }[] }) => out.failures.map((f) => `${f.url}: ${f.problem}`);

async function against(hook: Hook, opts: Record<string, unknown> = FAST) {
  const site = await emulate(hook);
  try {
    return await run({ base: site.base, probes, ...opts });
  } finally {
    await site.close();
  }
}

test("a site whose Functions answer every page faithfully is green, control included", async () => {
  const out = await against(() => undefined);
  assert.deepEqual(problems(out), []);
  assert.equal(out.control.ok, true);
  assert.equal(out.checked, probes.length);
});

test("an address answered without the Functions is a failure that says so, whether a 404 or the right file", async () => {
  // What the site looks like when a Function cannot run: Cloudflare serves the static files unchanged (the project fails
  // open), so with the redirect file gone a client's address is a 404, and the right file reaching the browser some other
  // way (a rule somebody added back) carries no header naming the Functions' choice.
  const out = await against((p) => {
    if (p === "/clients/probe/accounting/") return { status: 404, type: "text/html", body: "not found" };
    if (p === "/clients/probe/accounting/index.txt") {
      return { status: 200, type: "text/plain", body: "file:/clients/_placeholder/accounting/index.txt" };
    }
    return undefined;
  });
  assert.deepEqual(problems(out), [
    "/clients/probe/accounting/: answered HTTP 404",
    "/clients/probe/accounting/index.txt: answered 200 without the x-page-file header — the Pages Functions did not answer it, and nothing else serves this address",
  ]);
});

test("the Functions naming another file is a failure, even when the body matches", async () => {
  const out = await against((p) =>
    p === "/health/probe/" ? { status: 200, type: "text/html", body: "file:/health/_placeholder/", pageFile: "/health/critical/" } : undefined);
  assert.deepEqual(problems(out), ["/health/probe/: answered 200, but the Functions chose /health/critical/ and not /health/_placeholder/"]);
});

test("a 200 with the WRONG PAGE is a failure — the shape a status code cannot see", async () => {
  const out = await against((p) =>
    p === "/clients/probe/accounting/" ? { status: 200, type: "text/html", body: "file:/clients/_placeholder/", pageFile: "/clients/_placeholder/accounting/" } : undefined);
  assert.equal(out.failures.length, 1);
  assert.match(out.failures[0].problem, /DIFFERENT page/);
});

test("page data answered with HTML is a failure, by content type", async () => {
  const out = await against((p) =>
    p === "/relationships/probe.txt" ? { status: 200, type: "text/html", body: "x", pageFile: "/relationships/_placeholder/index.txt" } : undefined);
  assert.equal(out.failures.length, 1);
  assert.match(out.failures[0].problem, /as text\/html, where .*index\.txt is text\/plain/);
});

test("a redirect is a failure: a bounce has put the placeholder in the address bar", async () => {
  const out = await against((p) =>
    p === "/clients/probe/accounting" ? { status: 308, location: "/clients/_placeholder/accounting/" } : undefined);
  assert.equal(out.failures.length, 1);
  assert.match(out.failures[0].problem, /308 redirect to \/clients\/_placeholder\/accounting\//);
});

test("a site that answers 200 to the control path is reported, because every green above it means nothing", async () => {
  const out = await against((p) => (p === CONTROL_PATH ? { status: 200, type: "text/html", body: "everything" } : undefined));
  assert.equal(out.control.ok, false);
  assert.match(out.control.reason ?? "", /must answer 404, but answered HTTP 200/);
});

test("a site that is down is red on every URL and on the control, never green", async () => {
  const dead = http.createServer();
  await new Promise<void>((ok) => dead.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${(dead.address() as AddressInfo).port}`;
  await new Promise<void>((ok) => dead.close(() => ok())); // the port is now refusing
  const out = await run({ base, probes, ...FAST });
  assert.equal(out.failures.length, probes.length);
  assert.equal(out.control.ok, false);
  assert.match(out.failures[0].problem, /the request failed/);
});

test("a transient failure is retried and passes; a persistent one fails after the last attempt", async () => {
  const retrying = { attempts: 3, retryDelayMs: 0, timeoutMs: 2000 };
  const flaky = await against((p, n) =>
    p === "/clients/probe/accounting" && n <= 2 ? { status: 503, type: "text/html", body: "busy" } : undefined, retrying);
  assert.deepEqual(flaky.failures, [], "two 503s then a 200 must not page anybody");
  assert.equal(flaky.retried, 2);

  const site = await emulate((p) => (p === "/clients/probe/accounting" ? { status: 404, type: "text/html", body: "not found" } : undefined));
  try {
    const out = await run({ base: site.base, probes, ...retrying });
    assert.equal(out.failures.length, 1, "a page that stays broken stays reported");
    assert.equal(out.retried, 2);
    assert.equal(site.seen.get("/clients/probe/accounting"), 3, "asked once per attempt");
  } finally {
    await site.close();
  }
});

// ── the workflow and the address ───────────────────────────────────────────────

test("the workflow exists, runs on a schedule and on demand, and cannot hide a failure", () => {
  const raw = fs.readFileSync(WORKFLOW, "utf8");
  const code = raw.split("\n").filter((l) => !l.trimStart().startsWith("#")).join("\n");
  assert.match(code, /^\s*schedule:/m);
  assert.match(code, /^\s*workflow_dispatch:/m);
  assert.match(code, /run:\s*node apps\/web\/scripts\/check-live-redirects\.mjs\s*$/m);
  assert.doesNotMatch(code, /continue-on-error/, "a check that cannot fail the job checks nothing");
  // CLAUDE.md: a path-filtered workflow does not run when the filter misses. This is not a required check, but a page
  // regression arrives with a change to nothing in particular: a Cloudflare deploy, or a page added elsewhere.
  assert.doesNotMatch(code, /^\s*paths(-ignore)?:/m);
});

test("the default host is the PRODUCT's Cloudflare project, not the marketing site's", () => {
  // `practicesync.pages.dev` is apps/marketing, a different project: asking it for the product's pages would fail every
  // URL for a reason that is not a bug.
  assert.equal(PRODUCTION_URL, "https://caflow-ai.pages.dev");
  const code = fs.readFileSync(WORKFLOW, "utf8").split("\n").filter((l) => !l.trimStart().startsWith("#")).join("\n");
  assert.doesNotMatch(code, /practicesync\.pages\.dev/);
});
