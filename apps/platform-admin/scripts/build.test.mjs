// The platform administration site's rules (POST-B-351). Run with: node --test scripts/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { build, headersFor, settingsFrom } from "./build.mjs";

const ROOT = path.join(import.meta.dirname, "..");
const src = (f) => fs.readFileSync(path.join(ROOT, "src", f), "utf8");
const code = (s) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

const b64 = (o) => Buffer.from(JSON.stringify(o)).toString("base64url");
const ANON = `${b64({ alg: "HS256" })}.${b64({ role: "anon" })}.signaturesignature`;
const GOOD = { PLATFORM_API_URL: "https://api.example.com", SUPABASE_URL: "https://abc.supabase.co", SUPABASE_ANON_KEY: ANON };

test("a build with its three settings writes the page, its settings and its headers", () => {
  const out = build(GOOD, fs.mkdtempSync(path.join(os.tmpdir(), "padmin-")));
  for (const f of ["index.html", "app.js", "style.css", "robots.txt", "config.js", "_headers"]) {
    assert.ok(fs.existsSync(path.join(out, f)), f);
  }
  const config = fs.readFileSync(path.join(out, "config.js"), "utf8");
  assert.match(config, /"apiUrl":"https:\/\/api\.example\.com"/);
  assert.match(config, /Object\.freeze/);
});

test("a missing, non-https or service key setting stops the build", () => {
  const service = `${b64({ alg: "HS256" })}.${b64({ role: "service_role" })}.signaturesignature`;
  for (const [name, env] of [
    ["no api", { ...GOOD, PLATFORM_API_URL: "" }],
    ["http api", { ...GOOD, PLATFORM_API_URL: "http://api.example.com" }],
    ["api with a path", { ...GOOD, PLATFORM_API_URL: "https://api.example.com/x" }],
    ["wildcard", { ...GOOD, SUPABASE_URL: "https://*.supabase.co" }],
    ["no key", { ...GOOD, SUPABASE_ANON_KEY: "" }],
    ["service key", { ...GOOD, SUPABASE_ANON_KEY: service }],
    ["new-style secret key", { ...GOOD, SUPABASE_ANON_KEY: "sb_secret_abcdefghijklmnopqrstuvwxyz" }],
  ]) {
    assert.ok(settingsFrom(env).problems.length > 0, name);
    assert.throws(() => build(env, fs.mkdtempSync(path.join(os.tmpdir(), "padmin-"))), name);
  }
});

test("the page may talk to the API and the sign-in service exactly, and to nothing else", () => {
  const headers = headersFor(settingsFrom(GOOD).settings);
  assert.match(headers, /connect-src https:\/\/api\.example\.com https:\/\/abc\.supabase\.co;/);
  assert.match(headers, /default-src 'none'/);
  assert.match(headers, /script-src 'self';/);
  assert.match(headers, /frame-ancestors 'none'/);
  assert.match(headers, /X-Robots-Tag: noindex/);
  assert.match(headers, /Cache-Control: no-store/);
  const csp = headers.split("\n").find((l) => l.includes("Content-Security-Policy"));
  assert.doesNotMatch(csp, /\*|unsafe-inline|unsafe-eval/, "no wildcard host and no inline code");
});

test("the page keeps no session anywhere but its own memory", () => {
  const app = code(src("app.js")) + code(src("rates.js"));
  assert.doesNotMatch(app, /localStorage|sessionStorage|indexedDB|document\.cookie/);
  assert.match(app, /credentials: "omit"/);
});

test("text from the server reaches the page as text, never as markup", () => {
  const app = code(src("app.js")) + code(src("rates.js"));
  assert.doesNotMatch(app, /innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|new Function/);
});

test("the page loads nothing from another site and runs no inline script", () => {
  const html = src("index.html");
  assert.doesNotMatch(html, /<script(?![^>]*\bsrc=)[^>]*>/, "an inline script would need 'unsafe-inline'");
  assert.doesNotMatch(html, /\bstyle="/, "an inline style would need 'unsafe-inline'");
  assert.doesNotMatch(html, /(src|href)="(https?:)?\/\//, "everything is served by the site itself");
  assert.match(html, /noindex, nofollow/);
  assert.equal(src("robots.txt").trim(), "User-agent: *\nDisallow: /");
});

test("every destructive action asks for a code first, and the permanent one for the firm's name", () => {
  const app = code(src("app.js"));
  for (const fn of ["suspend", "softDelete", "purge"]) {
    const body = app.slice(app.indexOf(`async function ${fn}(`), app.indexOf("\n}\n", app.indexOf(`async function ${fn}(`)));
    assert.match(body, /withCode\(answer/, fn);
  }
  const purge = app.slice(app.indexOf("async function purge("));
  assert.match(purge.slice(0, 400), /typedName: f\.name/);
});

test("a permanent delete is asked for, waits, and is confirmed or cancelled through the server's own routes", () => {
  // The page called the immediate DELETE /firms/{id}/permanent that the server removed on 3-12-2026 (POST-B-350), so the
  // button answered "Not Found" (8-12-2026). It asks for the delete, lists what waits, and confirms or cancels it.
  const app = code(src("app.js"));
  assert.doesNotMatch(app, /\/permanent`/, "the immediate delete route no longer exists on the server");
  const fn = (name) => app.slice(app.indexOf(`async function ${name}(`), app.indexOf("\n}\n", app.indexOf(`async function ${name}(`)));
  assert.match(fn("purge"), /\/purge-requests`,\s*\{ method: "POST", body: \{ firm_name: answer\.name \} \}/);
  assert.match(fn("confirmPurge"), /withCode\(answer/);
  assert.match(fn("confirmPurge"), /typedName: w\.firm_name/);
  assert.match(fn("confirmPurge"), /\/purge-requests\/\$\{encodeURIComponent\(w\.id\)\}\/confirm`,\s*\{ method: "POST", body: \{ firm_name: answer\.name \} \}/);
  assert.match(fn("cancelPurge"), /withCode\(answer/);
  assert.match(fn("cancelPurge"), /\/purge-requests\/\$\{encodeURIComponent\(w\.id\)\}\/cancel`/);
  assert.match(app, /api\("\/api\/platform\/purge-requests"\)/, "the waiting deletes are read");
  assert.match(app, /b\.disabled = !ready/, "a delete is not offered for confirmation before the server says it may be");
  assert.match(app, /name: \$\("confirm-name"\)\.value/, "the typed name reaches the server, which checks it");
  const html = src("index.html");
  assert.match(html, /<tbody id="purges"><\/tbody>/);
  assert.match(html, /id="purges-empty"/);
});

test("an idle session ends and a reload starts again from the password", () => {
  const app = code(src("app.js"));
  assert.match(app, /const IDLE_MS = 15 \* 60 \* 1000;/);
  assert.match(app, /let session = null;/);
});

test("the code check sends a body, sign-out ends only this session, and Escape is a cancel", () => {
  const app = code(src("app.js"));
  assert.match(app, /\/challenge`, \{ method: "POST", token: session\.token, body: \{\} \}/);
  assert.match(app, /\/logout\?scope=local/);
  assert.match(app, /dialog\.oncancel = \(\) => resolve\(null\)/);
  const start = app.indexOf("function confirmAction");
  assert.doesNotMatch(app.slice(start, app.indexOf("\n}\n", start)), /\bfail\(/, "the dialog speaks inside itself");
});

test("the build reads its own folder without import.meta.dirname, and asks for Node 22", () => {
  const b = code(fs.readFileSync(path.join(ROOT, "scripts", "build.mjs"), "utf8"));
  assert.doesNotMatch(b, /import\.meta\.dirname/);
  assert.equal(fs.readFileSync(path.join(ROOT, ".nvmrc"), "utf8").trim(), "22");
});

test("on a phone a table row is a card with each cell under its heading, and a laptop sees none of it (POST-B-280)", () => {
  const css = src("style.css").replace(/\/\*[\s\S]*?\*\//g, "");
  // Every rule that reads a cell's heading, or makes a row a grid, sits inside the phone's query.
  const phone = css.indexOf("@media screen and (max-width: 639.98px)");
  assert.ok(phone > 0, "no phone query");
  for (const needle of ["attr(data-label)", "grid-template-columns: repeat(2"]) {
    const at = css.indexOf(needle);
    assert.ok(at > phone, `${needle} is outside the phone's query`);
  }
  assert.match(css, /@media screen and \(pointer: coarse\) \{\s*input, select \{ font-size: 16px; \}/, "a phone zooms into a box under 16px");
  // Every table body the page fills has its cells labelled from that table's own headings.
  const bodies = [...src("index.html").matchAll(/<tbody id="([^"]+)">/g)].map((m) => m[1]);
  const app = code(src("app.js")) + code(src("rates.js"));
  assert.equal(bodies.length, 5);
  assert.equal((app.match(/^\s*labelCells\(\w+\);$/gm) ?? []).length, bodies.length, "a table body is filled without its labels");
  assert.match(app, /td\.dataset\.label = heads\[i\] \|\| "";/);
});

test("a part marked hidden stays hidden, so a confirmation shows only the boxes its action reads (POST-B-280)", () => {
  // `label { display: grid }` outranked the browser's own `[hidden]` rule: the suspend box showed "Type the firm's name exactly"
  // and the permanent-delete box "Reason", each a box nothing read. The page toggles `hidden` on both, on the people list and
  // on the authenticator set-up, so the attribute has to win over every display a rule gives an element.
  const css = src("style.css").replace(/\/\*[\s\S]*?\*\//g, "");
  assert.match(css, /\[hidden\]\s*\{\s*display:\s*none\s*!important;\s*\}/);
  const html = src("index.html");
  for (const id of ["confirm-reason-label", "confirm-name-label"]) {
    assert.match(html, new RegExp(`<label id="${id}" hidden>`), `${id} is not a label the page hides`);
  }
});

test("the page wears the product's frame: a navy bar, a menu of its five parts and a drawer on a phone (POST-A-679)", () => {
  const html = src("index.html");
  const app = code(src("app.js"));
  const css = src("style.css").replace(/\/\*[\s\S]*?\*\//g, "");
  // The menu's five entries each point at a heading this page has.
  const parts = [...html.matchAll(/<a href="#([^"]+)" data-part="([^"]+)">/g)];
  assert.equal(parts.length, 5);
  for (const [, href, part] of parts) {
    assert.equal(href, part);
    assert.match(html, new RegExp(`<h2 id="${part}" tabindex="-1">`), `${part} names no heading`);
  }
  assert.match(html, /<button id="menu-button"[^>]*aria-controls="side"[^>]*aria-expanded="false"/);
  // Below 1024px the menu is a drawer, inert while it is shut, and Escape, the shade or a link shuts it.
  const narrow = css.indexOf("@media screen and (max-width: 1023.98px)");
  assert.ok(narrow > 0 && css.indexOf(".side { position: fixed", narrow) > narrow, "the menu is not a drawer below 1024px");
  assert.match(app, /side\.inert = NARROW\.matches && !open;/);
  assert.match(app, /event\.key === "Escape" && \$\("side"\)\.classList\.contains\("open"\)/);
  assert.match(app, /\$\("side-backdrop"\)\.addEventListener\("click", \(\) => openMenu\(false\)\)/);
  // The menu and the bar are offered only once signed in.
  assert.match(app, /for \(const id of \["sign-out", "who", "side", "menu-button"\]\) \$\(id\)\.hidden = !inside;/);
});

test("every colour on the page is a value of the product's recorded palette (POST-A-679)", () => {
  // The palette is read from the product's token file, so a colour this page invents fails here and not in a review.
  const tokens = fs.readFileSync(path.join(ROOT, "..", "web", "tailwind.config.ts"), "utf8");
  const palette = new Set([...tokens.matchAll(/"(#[0-9A-Fa-f]{6})"/g)].map((m) => m[1].toUpperCase()));
  palette.add("#FFFFFF");
  // The front-door wash's three stops are one string in the token file, not three tokens; they are the recorded wash the
  // signed-out page wears (11-12-2026, IST), so they are read from that string and from nowhere else.
  const wash = /"front-door":\s*"linear-gradient\(([^)]*)\)"/.exec(tokens);
  assert.ok(wash, "the token file no longer declares the front-door wash");
  for (const m of wash[1].matchAll(/#[0-9A-Fa-f]{6}\b/g)) palette.add(m[0].toUpperCase());
  const hex = (r, g, b) => `#${[r, g, b].map((n) => Number(n).toString(16).padStart(2, "0")).join("")}`.toUpperCase();
  const css = src("style.css").replace(/\/\*[\s\S]*?\*\//g, "");
  const used = [
    ...[...css.matchAll(/#[0-9A-Fa-f]{6}\b/g)].map((m) => m[0].toUpperCase()),
    ...[...css.matchAll(/#fff\b/gi)].map(() => "#FFFFFF"),
    ...[...css.matchAll(/rgba?\((\d+),\s*(\d+),\s*(\d+)/g)].map((m) => hex(m[1], m[2], m[3])),
  ];
  assert.ok(used.length > 20, "the sheet's colours were not read");
  const strays = [...new Set(used.filter((c) => !palette.has(c)))];
  assert.deepEqual(strays, [], `colours not in the palette: ${strays.join(", ")}`);
});

test("signed out, the page wears the product's front-door wash, and its two message lines sit on a surface of their own", () => {
  const tokens = fs.readFileSync(path.join(ROOT, "..", "web", "tailwind.config.ts"), "utf8");
  const wash = /"front-door":\s*"(linear-gradient\([^)]*\))"/.exec(tokens);
  assert.ok(wash, "the token file no longer declares the front-door wash");
  const css = src("style.css").replace(/\/\*[\s\S]*?\*\//g, "");
  assert.ok(css.includes(`background-image: ${wash[1]}`), "the signed-out page does not wear the product's wash, stop for stop");
  assert.match(css, /body\.front-door #error:not\(:empty\)[^{]*\{[^}]*border/, "a refusal would sit straight on the wash");
  assert.match(css, /body\.front-door #error:not\(:empty\) \{ background: var\(--danger-surface\)/);
  assert.match(src("app.js"), /classList\.toggle\("front-door", !inside\)/, "the wash is not switched on for the signed-out steps");
});

test("each menu entry opens a page of its own, and a firm's people open in the firms' place (POST-A-923)", () => {
  const html = src("index.html");
  const app = code(src("app.js"));
  // Every heading a menu entry names sits in a section of its own, hidden until its address is asked for, and so does the people list.
  const pages = [...html.matchAll(/<section[^>]*\bdata-page="([^"]+)"[^>]*\bhidden>/g)].map((m) => m[1]);
  assert.deepEqual(pages, ["part-platform", "part-firms", "firm", "part-purges", "part-rates", "part-activity"]);
  for (const page of pages.filter((p) => p !== "firm")) {
    const from = html.indexOf(`data-page="${page}"`);
    const section = html.slice(from, html.indexOf("</section>", from));
    assert.match(section, new RegExp(`<h2 id="${page}" tabindex="-1">`), `${page}: its heading cannot take the keyboard`);
    assert.equal((section.match(/<h2/g) ?? []).length, 1, `${page} holds another part's heading`);
  }
  assert.match(html, /<section id="people" data-page="firm"[\s\S]*?<a href="#part-firms">All firms<\/a>/, "a firm's people have no way back");
  // One part is shown at a time, the address decides which, and the browser's Back is the address changing.
  assert.match(app, /section\.hidden = section\.dataset\.page !== page;/);
  assert.match(app, /window\.addEventListener\("hashchange", opened\)/);
  assert.match(app, /heading\.focus\(\{ preventScroll: true \}\)/);
  assert.match(app, /setAttribute\("aria-current", "page"\)/);
  assert.match(app, /window\.location\.hash = `firm-\$\{encodeURIComponent\(f\.id\)\}`/, "pressing People does not open the firm's own address");
  assert.match(app, /if \(asked !== peopleAsked\) return;/, "a slow answer for one firm could be drawn under another's name");
  assert.doesNotMatch(app, /scrollIntoView\(\{ block: "start"/, "a part is opened, not scrolled to");
  // An open permanent delete is seen from every part: beside the menu entry, and on the firm's own row.
  assert.match(html, /<span id="purges-count" class="count" hidden><\/span>/);
  assert.match(app, /\$\("purges-count"\)\.textContent = open\.length \? String\(open\.length\) : "";/);
  assert.match(app, /link\.href = "#part-purges";/);
});

test("a phone's keyboard: a confirmation sits above it and a box being typed in is moved into view", () => {
  const css = src("style.css");
  assert.match(css, /dialog\[open\] \{ top: var\(--vv-top, 0px\); bottom: var\(--kb-room, 0px\)/);
  const js = src("app.js");
  assert.match(js, /visualViewport/);
  assert.match(js, /scrollIntoView\(\{ block: "center" \}\)/);
  assert.match(js, /keyboard\(\);\n  show\("step-password"\)/, "the keyboard watch is not started with the page");
});

test("a confirmed permanent delete is shown under way, refreshed while it runs, and carried on when it stopped part-way", () => {
  // POST-A-700: the delete runs in steps on the server after the confirmation answers; the server says each state in words.
  const app = code(src("app.js"));
  const fn = (name) => app.slice(app.indexOf(`async function ${name}(`), app.indexOf("\n}\n", app.indexOf(`async function ${name}(`)));
  assert.match(app, /purges && purges\.open/, "the open deletes are read: waiting, under way or stopped part-way");
  assert.match(app, /cell\(row, w\.state_words\)/, "each row shows the server's own words for its state");
  assert.match(app, /w\.can_carry_on \? \[\["Carry on with the delete", carryOnPurge, true\]\]/);
  assert.match(fn("carryOnPurge"), /typedName: w\.firm_name/);
  assert.match(fn("carryOnPurge"), /withCode\(answer/);
  assert.match(fn("carryOnPurge"), /\/purge-requests\/\$\{encodeURIComponent\(w\.id\)\}\/confirm`,\s*\{ method: "POST", body: \{ firm_name: answer\.name \} \}/);
  assert.match(app, /refreshWhileUnderWay\(open\.some\(\(w\) => w\.under_way \|\| w\.status === "scheduled"\)\)/,
    "the list reads itself again while a delete runs, and while a confirmed one waits its thirty minutes (POST-A-701)");
  // POST-A-701: a confirmed delete waits thirty minutes; it is cancelled in them, and begun with the name typed once due.
  assert.match(app, /w\.status === "scheduled"/);
  assert.match(fn("beginPurge"), /typedName: w\.firm_name/);
  assert.match(fn("beginPurge"), /withCode\(answer/);
  assert.match(fn("confirmPurge"), /thirty minutes/, "the confirmation says the delete waits thirty minutes and can be cancelled");
  assert.doesNotMatch(fn("confirmPurge"), /was permanently deleted/, "the confirmation starts the delete; it does not claim it ended");
  const html = src("index.html");
  assert.match(html, /<th scope="col">State<\/th>/);
});

test("reopening a firm asks for the authenticator code like the suspension it undoes, and one person is not one people (POST-B-351)", () => {
  const app = code(src("app.js"));
  const reopen = app.slice(app.indexOf("async function reopen("), app.indexOf("async function softDelete("));
  assert.match(reopen, /await confirmAction\(/);
  assert.match(reopen, /withCode\(answer, \(\) => api\(`[^`]*\/unsuspend`/, "Reopen calls the server without a fresh code");
  assert.match(app, /n === 1 \? "1 person was"/);
  assert.doesNotMatch(app, /sessions_ended\} people/, "a count of people is worded without asking whether it is one");
  assert.match(app, /\["Deleted", "deleted_firms"\]/, "the totals have no figure for the deleted firms");
});

test("every script the page imports is in the build, and the GST rate list sends only what was ticked (POST-B-107)", () => {
  const app = src("app.js");
  const built = fs.readFileSync(path.join(ROOT, "scripts", "build.mjs"), "utf8");
  const imported = [...app.matchAll(/^import .* from "\.\/([^"]+)";$/gm)].map((m) => m[1]);
  assert.deepEqual(imported, ["rates.js"]);
  for (const f of imported) assert.ok(built.includes(`"${f}"`), `${f} is imported and never copied: the page would not start`);
  const rates = code(src("rates.js"));
  assert.match(rates, /const ids = ticked\(\);\s*if \(ids\.length === 0\) throw new Error/, "a press with nothing ticked would be sent");
  assert.doesNotMatch(rates, /window\.(prompt|confirm|alert)/, "a browser pop-up");
  assert.match(code(app), /if \(page === "part-rates"\) await rates\.read\(\);/, "the list is not read when its page opens");
  assert.match(code(app), /rates\.clear\(\);/, "signing out leaves the list on the page");
});
