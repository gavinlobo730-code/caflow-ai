/**
 * The server the drive talks to: the static export, a PostgREST that answers from a table map, and an API that
 * answers from a route table and WRITES DOWN every write it is sent.
 *
 * WHY A SECOND SERVER AND NOT THE WALK'S. The walk's stub answers every read `[]` on purpose: it checks that a
 * screen renders with NO data. A money editor cannot be driven that way: Post Entry needs an account to post to,
 * an invoice drawer needs an invoice to open. This stub answers the same URLs with rows, and, the part the walk
 * has no use for, keeps a LOG of every write (an API POST, PUT, PATCH or DELETE, and a PostgREST write) with
 * its body and the moment it arrived. "Exactly one write" is a statement about that log, not about a button's
 * `disabled` attribute.
 *
 * It is built the way the walk's is, and for the same reasons: the smoke build points the API and Supabase at
 * THIS origin, so every call is same-origin and no CORS preflight exists to defeat a stub (the walk's header has
 * the long version); `out/_headers` is applied to every static response exactly as Cloudflare Pages would, so a
 * Content-Security-Policy that stops a screen working is found here; a dynamic segment is served the one page the
 * export built for its route shape (`/clients/<uuid>/…` and `/…/<id>/edit`).
 *
 * WHAT IT DOES NOT DO. It does not filter. A PostgREST read of `client_sales_invoices` returns every row in the
 * table map whatever `.eq()` says, because the tables hold one client's worth and a filter engine would be a
 * reimplementation of PostgREST. It pages the way PostgREST does at its edges (a `Range` that starts past zero,
 * or a keyset `id=gt.…`, gets nothing), because `selectAll` and `fetch_all` loop until a short page and a stub
 * that answered the same rows for ever would loop with them.
 */
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { headersFor } from "../security-headers.mjs";
import { FAKE_SESSION, FAKE_USER, FAKE_USERS_ROW } from "./fixtures.mjs";

/**
 * What an UNROUTED `GET /api/identity/permissions` is answered with: the Partner map, the file
 * `apps/api/scripts/write_drive_permission_fixture.py` writes from `core/permissions.py` (a Python test holds the two
 * equal, so this is not a second copy of the matrix that can drift). A screen offers a write button only when this
 * map admits it, and the `[]` every other unrouted read gets is not a map, so before this every scenario that did not
 * route the endpoint itself saw a screen with no buttons. A scenario that routes it (a restricted role, a missing pair)
 * still wins: routes are tried before this.
 */
const PARTNER_PERMISSIONS = JSON.parse(fs.readFileSync(new URL("./partner-permissions.json", import.meta.url), "utf8"));
/** Each staff role's map, written by the same script from `core/permissions.py` and held by the same Python test. */
const ROLE_PERMISSIONS = JSON.parse(fs.readFileSync(new URL("./role-permissions.json", import.meta.url), "utf8"));
/**
 * A scenario that routes `GET /api/identity/permissions` usually says only what it is ABOUT (`{ gst: ["read", "approve"] }`) and
 * nothing of the rest. That was a person nobody has, and it stopped being harmless on 21-11-2026 (POST-A-543): one gate around
 * every firm and client page now asks the pair that opens the page's AREA (`client` `read` for a client's GST screen), so a
 * "Partner" holding `gst` alone is told the page is not part of their access and the scenario never reaches its screen.
 * So the map a scenario serves is completed here, in one place: every resource the scenario NAMES is served exactly as it
 * wrote it (that is what it is testing, an empty list included), and every resource it does not name is the role's own, read
 * from the file the server's permission table writes. `signInAs` serves a whole map of its own and is left alone (`whole`), and
 * so is a scenario that says `whole: true` on its route because the absence is what it is about.
 *
 * AN ANSWER THAT NAMES NO ROLE is completed from the role of the person signed in (`signedInRole`, the scenario's own `users`
 * row): a scenario that wrote `{ permissions: { client: [...] } }` and nothing else was left partial by the first version of
 * this, and its person lost the Pipeline link (found by running the night's own set, 21-11-2026). A role that IS named and that
 * the file does not hold is still left alone: that is a scenario about somebody else.
 */
export function wholeMapFor(answer, signedInRole) {
  const data = answer?.data;
  if (!answer?.success || !data || typeof data.permissions !== "object" || data.permissions === null) return answer;
  const own = ROLE_PERMISSIONS[data.role === undefined ? signedInRole : data.role];
  if (!own) return answer;
  const permissions = { ...structuredClone(own), ...data.permissions };
  return { ...answer, data: { ...data, permissions } };
}
const IS_PERMISSIONS = /\/api\/identity\/permissions$/;
const IS_SESSION_REPORT = /\/api\/identity\/session-seen$/;

const unroutedGet = (pathname, { users, fixed_assets: assets }) => {
  if (/\/api\/identity\/permissions$/.test(pathname)) {
    return ok({ role: "Partner", permissions: structuredClone(PARTNER_PERMISSIONS), role_defaults: structuredClone(PARTNER_PERMISSIONS), has_overrides: false });
  }
  // The firm's people come from the server and not from the `users` table a browser may read only its own row of (POST-A-924): the scenario's own rows, as
  // `routers/team.firm_people` answers them. Until 28-12-2026 the stub answered an empty list, so every picker of a person offered nobody.
  // The register is the server's list (POST-B-222), which says what each asset stands at: the scenario's own rows, as `routers/fixed_assets.list_assets` answers them.
  if (/\/api\/fixed-assets$/.test(pathname)) return ok((assets ?? []).filter((a) => !a.deleted_at).map((a) => ({ ...a, current_wdv_paise: standsAt(a) })));
  // Which GST a document bears is the server's (POST-A-998): every party of the fixtures is in the client's own State.
  if (/\/api\/tax-heads$/.test(pathname)) return ok({ inter_state: false, said: "IGST Act section 8: both are in State 27, so the tax is CGST and SGST.", by: "states" });
  return /\/api\/team\/people$/.test(pathname) ? ok({ people: (users ?? []).map(personOf) }) : ok([]);
};
const standsAt = (a) => a.purchase_cost_paise + (a.revaluation_paise ?? 0) - (a.accumulated_depreciation_paise ?? 0) - (a.impairment_paise ?? 0);
const personOf = (u) => ({ id: u.id, auth_user_id: u.auth_user_id ?? null, full_name: u.full_name ?? u.email ?? "", role: u.role, is_active: u.is_active !== false,
  removed: !!u.deleted_at, can_be_given_work: u.is_active !== false && !u.deleted_at && u.role !== "Client" });

const MIME = {
  ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
  ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".txt": "text/plain",
  ".woff2": "font/woff2",
};

function sendJson(res, body, status = 200) {
  const text = JSON.stringify(body);
  res.writeHead(status, { "content-type": "application/json", "content-length": Buffer.byteLength(text) });
  res.end(text);
}

/** An answer that is not JSON at all (a proxy's error page that arrives with a 200): the browser's `res.json()` throws, which is the one way a page's own catch is reached without a
 *  connection being dropped (a dropped connection is a console error the runner does not allow). */
export const notJson = (text = "<html><body>Bad gateway</body></html>") => ({ raw: text, reply: () => ({}) });

/** The house envelope, which is what `lib/api` unwraps. */
export const ok = (data) => ({ success: true, data, error: null });
/**
 * A refusal the way the API gives one: an HTTP error status and FastAPI's `{"detail": "<a sentence for the CA>"}`.
 * Spread into a route (`stub.route({ method, re, ...refuse("…") })`). It is the real shape on purpose. `request()`
 * in lib/api throws on a non-2xx and hands the sentence on, while a `200` carrying `success: false` is returned
 * as data for the caller to check; a stub that refused the second way would drive a path the server does not take
 * and miss a screen that only handles the first.
 */
export const refuse = (detail, status = 422) => ({ status, reply: () => ({ detail }) });

/**
 * @param {object} o
 * @param {string} o.root           the static export (`out/`)
 * @param {number} o.port           the port the smoke build baked into the bundle
 * @param {Array}  o.headerRules    parsed `out/_headers`, or [] to serve without
 * @param {(url: string) => string | null} o.resolveBuilt  the file the export serves for a URL
 */
export function createStub({ root, port, headerRules, resolveBuilt }) {
  /** table name -> rows. Replaced wholesale by `reset()`. */
  let tables = {};
  /** API routes, first match wins: { method, re, reply(req, body, url), delay, status }. */
  let routes = [];
  /** table -> ms a PostgREST READ of it is held before it is answered (a slow server, for the cache's first-paint check). Cleared by `reset()`. */
  let readDelays = {};
  let authUserDelayMs = 0;
  // The access token a password grant answers with: a real sign-in service issues a NEW token (a new session) each time.
  let grantedToken = null;
  /** Every write, in arrival order. */
  let writes = [];
  /** How long a write is held before it is answered. Long enough that a second click lands first. */
  let writeDelayMs = 700;
  let inFlight = 0;
  /** table -> (the row sent) => the row made. An insert into such a table is answered with that row, as PostgREST does for `Prefer: return=representation`,
   *  so a page that reads the created row's id back (to record a filing against it) works. Every other insert is answered `[]`. Cleared by `reset()`. */
  let insertAnswers = {};
  /** Which scenario's requests are being answered. `reset()` starts a new one, and a held write of the scenario that just ended is
   *  still answered after the reset (a write is held 700 ms): when it was answered it used to take one off the NEW scenario's count,
   *  so the new scenario's `quiet()` saw "-2 writes held" and never went quiet (found when the TDS scenarios followed the advance-tax
   *  ones in a full run). A write is counted against the scenario it arrived in and only released into that one. */
  let generation = 0;
  /** Refusals this stub sent ON PURPOSE (a route given a 4xx or 5xx status), so the runner can tell the browser's
   *  own "Failed to load resource" line for one of them from a request that failed for a reason nobody planned. */
  let refusals = 0;
  /** The next write whose path matches is refused with this sentence, once, whatever routes say (POST-A-650). */
  let refuseNext = null;
  /** The next change sent to the sign-in service that this refuses (a password sign-in, a new password), in the service's own shape. */
  let refuseAuth = null;
  /** The signed-in auth user, when a scenario needs one other than FAKE_USER (an account holding a verified second
   *  factor, so the sign-in challenge is owed). Cleared by `reset()`. */
  let authUser = null;
  let lastActivity = Date.now();

  const touch = () => { lastActivity = Date.now(); };

  function readTable(name, req, url) {
    const wantsObject = String(req.headers.accept || "").includes("vnd.pgrst.object+json");
    if (name === "users") {
      // The one filter this table honours: the signed-in person's own row is asked for by sign-in id, and a firm may have other members in it.
      const asked = /^eq\.(.+)$/.exec(url.searchParams.get("auth_user_id") ?? "")?.[1];
      const rows = (tables.users ?? []).filter((r) => !asked || r.auth_user_id === undefined || r.auth_user_id === asked);
      return wantsObject ? (rows[0] ?? null) : rows;
    }
    let rows = tables[name] ?? [];
    // The edges of paging, as PostgREST answers them: a page that starts past the first (an OFFSET reader
    // asks `Range: 1000-1999`) or a keyset step (`id=gt.<last>`) comes back empty, so a pager stops.
    const range = String(req.headers.range || "");
    if ((range && !range.startsWith("0-")) || String(url.searchParams.get("id") ?? "").startsWith("gt.")) rows = [];
    // The client library asks for a page by `offset` and `limit`. Without this a table longer than a page answered every page whole, so a
    // pager never came to the end of it.
    if (url.searchParams.has("offset")) {
      const from = Number(url.searchParams.get("offset")) || 0;
      rows = rows.slice(from, from + (Number(url.searchParams.get("limit")) || rows.length));
    }
    return wantsObject ? (rows[0] ?? null) : rows;
  }

  const server = http.createServer((req, res) => {
    const url = new URL(req.url, "http://stub");
    const pathname = decodeURIComponent(url.pathname);
    const siteHeaders = headersFor(headerRules, pathname);

    if (pathname.startsWith("/__supabase/auth/v1/")) {
      // A refusal the scenario asked for (POST-A-669): the service answers in its own shape, `{ code, error_code, msg }`, which the
      // sign-in library turns into the error a page reads. A read (GET) is never refused, so the page can still load.
      if (refuseAuth && req.method !== "GET" && refuseAuth.re.test(pathname + url.search)) {
        const { sentence } = refuseAuth;
        refuseAuth = null;
        refusals += 1;
        return sendJson(res, { code: 422, error_code: "validation_failed", msg: sentence }, 422);
      }
      // The sign-in service answers the account lookup after `authUserDelayMs`: what the assurance check waits for in production.
      if (pathname.endsWith("/user")) {
        return authUserDelayMs
          ? void setTimeout(() => { if (!res.destroyed) sendJson(res, authUser ?? FAKE_USER); }, authUserDelayMs)
          : sendJson(res, authUser ?? FAKE_USER);
      }
      if (pathname.endsWith("/logout")) return sendJson(res, {});
      return sendJson(res, { ...FAKE_SESSION, access_token: grantedToken ?? FAKE_SESSION.access_token, user: authUser ?? FAKE_SESSION.user });
    }

    if (pathname.startsWith("/__supabase/rest/v1/")) {
      const table = pathname.split("/").pop();
      if (req.method !== "GET" && req.method !== "HEAD") {
        let body = "";
        req.on("data", (d) => { body += d; });
        req.on("end", () => {
          writes.push({ t: Date.now(), via: "postgrest", method: req.method, path: pathname, table, search: url.search, body });
          touch();
          // The drive's one-shot refusal (POST-A-650), in PostgREST's own shape: the client library hands `message` on as the error.
          if (refuseNext && refuseNext.re.test(pathname + url.search)) {
            const { sentence } = refuseNext;
            refuseNext = null;
            refusals += 1;
            return sendJson(res, { code: "P0001", message: sentence, details: null, hint: null }, 400);
          }
          const answer = req.method === "POST" ? insertAnswers[table] : undefined;
          if (answer) {
            let sent = {};
            try { sent = JSON.parse(body); } catch { /* an unreadable body is answered with the row made from nothing */ }
            const made = (Array.isArray(sent) ? sent : [sent]).map((row) => answer(row));
            const wantsObject = String(req.headers.accept || "").includes("vnd.pgrst.object+json");
            return sendJson(res, wantsObject ? made[0] : made, 201);
          }
          sendJson(res, [], 201);
        });
        return;
      }
      const held = readDelays[table] ?? 0;
      return held ? void setTimeout(() => { if (!res.destroyed) sendJson(res, readTable(table, req, url)); }, held) : sendJson(res, readTable(table, req, url));
    }

    if (pathname.startsWith("/__supabase/storage/")) return sendJson(res, []);
    if (pathname.startsWith("/__supabase/")) return sendJson(res, {});

    if (pathname.startsWith("/__api/")) {
      let body = "";
      const chunks = [];
      req.on("data", (d) => { body += d; chunks.push(d); });
      req.on("end", () => {
        const target = pathname + url.search;
        const route = routes.find((r) => (!r.method || r.method === req.method) && r.re.test(target));
        const isWrite = req.method !== "GET" && req.method !== "HEAD" && req.method !== "OPTIONS";
        const born = generation;
        if (isWrite) {
          // THE SHELL'S OWN REPORT THAT THE SESSION IS IN USE IS NOT A WRITE A SCENARIO MADE (POST-A-486's `POST /api/identity/session-seen`,
          // sent once when a sign-in is complete). It is kept out of the log a scenario reads, as the keep-alive's `/health` is never held:
          // "the screen wrote nothing" is a claim about the screen, and the e-invoice records scenario failed on this request every time.
          // It still counts as in flight, so `quiet()` waits for it.
          if (!IS_SESSION_REPORT.test(pathname)) {
            writes.push({ t: Date.now(), via: "api", method: req.method, path: pathname, search: url.search, body, bytes: Buffer.concat(chunks) });
          }
          inFlight += 1;
          touch();
        }
        const forced = isWrite && refuseNext && refuseNext.re.test(target) ? refuseNext : null;
        if (forced) refuseNext = null;
        const answered = forced ? { detail: forced.sentence } : route
          ? route.reply(req, body, url)
          // A route's `status` may be a function of the request, for a door that answers 422 for some bodies and 200 for others (a date before the period ended).
          : (req.method === "GET" ? unroutedGet(pathname, tables) : ok({ id: "new-1" }));
        const out = route && !route.whole && req.method === "GET" && IS_PERMISSIONS.test(pathname)
          ? wholeMapFor(answered, tables.users?.[0]?.role) : answered;
        const status = forced ? 422 : typeof route?.status === "function" ? route.status(req, body, url) : (route?.status ?? 200);
        const delay = !isWrite ? (route?.delay ?? 0) : (route?.delay ?? writeDelayMs);
        // /health is the keep-alive's own ping and never waits.
        const wait = pathname.startsWith("/__api/health") ? 0 : delay;
        setTimeout(() => {
          if (isWrite && born === generation) { inFlight -= 1; touch(); }
          if (res.destroyed || res.writableEnded) return;
          if (status >= 400) refusals += 1;
          if (route?.raw !== undefined) {
            res.writeHead(status, { "content-type": "text/html", "content-length": Buffer.byteLength(route.raw) });
            return res.end(route.raw);
          }
          // A FILE: `{ body: Buffer, type, headers }`, for a download. The headers (Content-Disposition, X-Export-Problems) are the ones the real door sends.
          if (route?.file !== undefined) {
            res.writeHead(status, { "content-type": route.file.type, "content-length": route.file.body.length, ...(route.file.headers ?? {}) });
            return res.end(route.file.body);
          }
          sendJson(res, out, status);
        }, wait);
      });
      return;
    }

    const file = resolveBuilt(pathname);
    if (!file) {
      res.writeHead(404, { ...siteHeaders, "content-type": "text/plain" });
      return res.end("not found");
    }
    res.writeHead(200, { ...siteHeaders, "content-type": MIME[path.extname(file)] || "application/octet-stream" });
    fs.createReadStream(file).pipe(res);
  });

  return {
    /** Listen, and resolve when it is ready. */
    start: () => new Promise((resolve) => server.listen(port, "127.0.0.1", () => resolve())),
    stop: () => new Promise((resolve) => { server.closeAllConnections?.(); server.close(() => resolve()); }),

    /** Back to a known state before each scenario: the baseline tables and no routes, writes or delay change. */
    reset(baseline) {
      tables = Object.fromEntries(Object.entries(baseline).map(([k, v]) => [k, structuredClone(v)]));
      routes = [];
      readDelays = {};
      authUserDelayMs = 0;
      grantedToken = null;
      insertAnswers = {};
      refuseNext = null;
      refuseAuth = null;
      writes = [];
      writeDelayMs = 700;
      generation += 1;
      inFlight = 0;
      refusals = 0;
      authUser = null;
      touch();
    },
    refusalsServed: () => refusals,
    setTable(name, rows) { tables[name] = rows; },
    /**
     * Sign the scenario in as a staff role: the person's own row says the role AND the permission map served is that
     * role's own (`role-permissions.json`). Changing the row alone leaves the Partner's map in place, which drives a
     * screen that asks the map (a button, an access gate) as nobody the product has.
     */
    signInAs(role, { grant = [], block = [] } = {}) {
      const defaults = ROLE_PERMISSIONS[role];
      if (!defaults) throw new Error(`signInAs: no permission map for the role ${JSON.stringify(role)}`);
      // What a Partner ticked for this one person, over the role's own start: `grant` adds "resource:action" pairs and
      // `block` takes them away, which is what the Team screen's Permissions tab does (POST-A-543).
      const map = structuredClone(defaults);
      for (const pair of grant) {
        const [resource, action] = pair.split(":");
        map[resource] = [...new Set([...(map[resource] ?? []), action])];
      }
      for (const pair of block) {
        const [resource, action] = pair.split(":");
        map[resource] = (map[resource] ?? []).filter((held) => held !== action);
      }
      tables.users = [{ ...FAKE_USERS_ROW, role }];
      routes.unshift({ method: "GET", re: /\/api\/identity\/permissions$/, delay: undefined, status: undefined, whole: true,
        reply: () => ok({ role, permissions: structuredClone(map), role_defaults: structuredClone(defaults), has_overrides: grant.length + block.length > 0 }) });
    },
    /** Answer an insert into `name` with the row `makeRow(sent)` returns (see `insertAnswers`). */
    answerInserts(name, makeRow) { insertAnswers[name] = makeRow; },
    /** Sign in as this auth user from now on (call BEFORE the first navigation of a scenario). */
    setAuthUser(user) { authUser = user; },
    setAuthUserDelay(ms) { authUserDelayMs = ms; },
    setGrantedToken(token) { grantedToken = token; },
    /** Refuse the next write whose path matches `re` with a 422 carrying `sentence`, once, ahead of every route (POST-A-650). */
    refuseNextWrite(re, sentence) { refuseNext = { re, sentence }; },
    /** Refuse the next change sent to the sign-in service whose path matches (a sign-in, a new password), with this sentence. */
    refuseNextAuth(re, sentence) { refuseAuth = { re, sentence }; },
    /** Register an API route ahead of the defaults. */
    route(spec) { routes.unshift({ method: undefined, delay: undefined, status: undefined, ...spec }); },
    setWriteDelay(ms) { writeDelayMs = ms; },
    setReadDelay(table, ms) { readDelays[table] = ms; },

    /** Every write whose path matches, optionally by method. */
    writesTo(re, method) {
      return writes.filter((w) => re.test(w.path + w.search) && (!method || w.method === method));
    },
    allWrites: () => writes.slice(),
    /** Forget the writes so far: a scenario whose OPENER writes (an approval, a save) counts only what the step under test writes. */
    forgetWrites() { writes.length = 0; },

    /**
     * Resolves when no write is being held and nothing has been written for `quietMs`, counted FROM THIS CALL.
     *
     * Counting from the call and not from the last write is what makes "exactly one" mean something. A click's
     * write does not reach the server on the same tick: the handler validates, awaits the session token and only
     * then sends, so a check that asked "has anything happened lately?" before the first write arrived would
     * answer yes and count zero. Starting the clock here gives the first write `quietMs` to show up, and a second
     * write (the defect) the same again after the first is answered.
     */
    async quiet({ quietMs = 900, timeoutMs = 12_000 } = {}) {
      touch();
      const started = Date.now();
      for (;;) {
        if (inFlight === 0 && Date.now() - lastActivity >= quietMs) return;
        if (Date.now() - started > timeoutMs) throw new Error(`the stub never went quiet (${inFlight} write(s) still held)`);
        await new Promise((r) => setTimeout(r, 40));
      }
    },
  };
}
