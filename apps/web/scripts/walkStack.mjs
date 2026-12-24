/**
 * The walk with REAL ROWS (POST-A-036): what it needs to know about the local copy of the product it is pointed at.
 *
 * WHY. The nightly walk answers every list with nothing, on purpose: the empty state is the one a developer never looks at. It is also all the walk could see. A
 * column that only breaks with a name in it, a total over real figures, a contrast failure in a status a list never showed, a request only a screen with rows
 * makes: none of them was looked at by anything. `apps/api/scripts/local_stack.py` starts the product whole (its database from every migration, PostgREST, a
 * stand-in sign-in service and the API) and writes the demo firm into it through the API, and its `--ready-file` is what this reads.
 *
 * The export is built for this script's own address, so the walk's server passes the two prefixes on; the browser sees one origin, as in the stubbed walk.
 */
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { servedFrom } from "./servedFile.mjs";

/** The stack's ready file, with the client the walk is for: the named one, or the one with the most kinds of record. Refuses a file with no client in it.
 *  `role` walks as that member of the team (`--team`) instead of the Partner, and only on a client they are assigned to. */
export function readStack(file, name, role) {
  const whole = JSON.parse(fs.readFileSync(file, "utf8"));
  const member = role ? Object.entries(whole.team ?? {}).find(([r]) => r.toLowerCase() === role.toLowerCase()) : null;
  if (role && !member) throw new Error(`the local copy has no ${role}: start it with --team`);
  const stack = member ? { ...whole, role: member[0], session: member[1].session, strangers: strangersTo(whole.clients, member[1].clients) } : whole;
  const reach = member ? stack.clients.filter((c) => member[1].clients.includes(c.id)) : stack.clients;
  const kinds = (c) => Object.keys(c.records ?? {}).length;
  const client = name
    ? reach.find((c) => c.name.toLowerCase().startsWith(name.toLowerCase()))
    : [...reach].sort((a, b) => kinds(b) - kinds(a))[0];
  if (!client) throw new Error(name ? `the local copy has no client called ${name}${member ? ` that the ${member[0]} is assigned to` : ""}` : "the local copy has no client: start it with --seed");
  return { ...stack, client };
}

/** The clients a member of the team is NOT assigned to, by name: none of them may be named on any screen that member opens. */
export const strangersTo = (clients, assigned) => clients.filter((c) => !assigned.includes(c.id)).map((c) => c.name);

/** The words a screen says when it is not the person's to open: the firm's gate, the practice's own guard, and the notices a client's sections and the fee pages carry. */
const CLOSED = /is not part of your access|You do not have access to|Partner access only/;
/** Whether the screen told the person it is not theirs. What it asked the server for before it knew was refused, and nothing of it was shown. */
export const isClosedTo = (main) => CLOSED.test(main);
/** The server's own sentence for a refused permission (`core/permission_words.refused_sentence`). On a screen the person was let into it means that the screen asked for something that is not theirs. */
export const refusalShownBy = (main) => (main.match(/Your access does not include this\.[^\n]*/) ?? [])[0] ?? null;

/** What a walk as one member of the team sees that they should not: the name of a client they are not assigned to. A longer name is looked for whole. */
export const namesOfStrangers = (strangers, text) => (strangers ?? []).filter((name) => text.includes(name));

/**
 * The addresses a walk with real rows opens: every route with its client's id and, where it is about one record, that record's id. A route about a record this
 * client has none of is NAMED in `without` and never opened on an id that does not exist, which would be a walk of the refusal.
 */
export function screensOf(allRoutes, client, clientsOnly = false) {
  const routes = [];
  const without = [];
  for (const route of allRoutes) {
    if (clientsOnly && !route.startsWith("/clients/:id")) continue;
    let missing = false;
    const address = route.replace(/:([^/]+)/g, (_, segment) => {
      // `/clients/:id` and `/health/:client_id` are the client; every other segment names the record it is.
      const id = segment === "id" || segment === "client_id" ? client.id : client.records?.[segment];
      if (!id) missing = true;
      return id ?? "";
    });
    if (missing) without.push(route);
    else routes.push(address);
  }
  return { routes, without };
}

/**
 * Whether a line in the console is the one refusal a walk with real rows is meant to meet. The portal is the CLIENT's own door, the walk is signed in as a member of the
 * practice, and the server refuses to say which clients a portal login is for. With nobody behind it the stubbed walk was answered, so only this walk sees it.
 */
export const isThePortalsRefusal = (route, said) => route === "/portal/dashboard" && /status of 403/.test(said) && said.includes("/api/portal/memberships");

/** Pass a request to the stack with the prefix cut off, and its answer back, both as they are. */
export function passTo(base, prefix, req, res) {
  const target = new URL(base);
  const onward = http.request({
    host: target.hostname, port: target.port, method: req.method, path: req.url.slice(prefix.length) || "/",
    headers: { ...req.headers, host: target.host },
  }, (answer) => {
    res.writeHead(answer.statusCode ?? 502, answer.headers);
    answer.pipe(res);
  });
  onward.on("error", (e) => {
    if (!res.headersSent) res.writeHead(502, { "content-type": "text/plain" });
    res.end(`the local copy did not answer: ${e.message}`);
  });
  req.pipe(onward);
}

/** The ping a signed-in tab keeps the server awake with (lib/api/keepAwake.ts). Nobody reads its answer, and a real one says `no-store`, so Chromium holds it open
 *  for as long as the page lives and "the network is quiet" never comes. The local copy does not sleep: it is answered here. */
export const KEEP_AWAKE = "/__api/health";
export function stayAwake(res) {
  const body = '{"success":true,"data":{"status":"ok"},"error":null}';
  res.writeHead(200, { "content-type": "application/json", "content-length": body.length });
  res.end(body);
}

/** The export at `root` and the local copy behind it, on the one address the smoke build is made for: the product, whole, on this machine. */
export async function serveWithStack(root, stack, port, { headersFor = () => ({}) } = {}) {
  const served = await servedFrom(root);
  const server = http.createServer((req, res) => {
    const pathname = decodeURIComponent(req.url.split("?")[0]);
    if (pathname.startsWith("/__supabase/")) return passTo(stack.supabase_url, "/__supabase", req, res);
    if (pathname === KEEP_AWAKE) return stayAwake(res);
    if (pathname.startsWith("/__api/")) return passTo(stack.api_url, "/__api", req, res);
    const file = served(pathname);
    if (!file) { res.writeHead(404, { "content-type": "text/plain" }); return res.end("not found"); }
    res.writeHead(200, { ...headersFor(pathname), "content-type": KINDS[path.extname(file)] || "application/octet-stream" });
    return fs.createReadStream(file).pipe(res);
  });
  await new Promise((resolve) => { server.listen(port, "127.0.0.1", resolve); });
  return server;
}

const KINDS = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png",
  ".ico": "image/x-icon", ".txt": "text/plain", ".woff2": "font/woff2" };
