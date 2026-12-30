/**
 * Every request a screen sends with a body, and the route's own model it is held to (POST-A-033).
 *
 * `lib/api/contract.ts` holds a body to what the server's model takes: `JSON.stringify({ … } satisfies Body<"POST /api/tasks">)`. This finds each request in the
 * source and says which route it is sent to, read off its own address, and which one it is held to, so a test can say that the two are the same and that no
 * request was left out. Read by the TypeScript parser and not by a pattern: a body runs over many lines and an address is often a template.
 *
 * WHAT IT DOES NOT SEE: a body that is not JSON (a file goes up as a form), and one built into a variable of text before the request. Neither is done for JSON today.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import ts from "typescript";

export interface SentBody {
  file: string;
  line: number;
  method: string;
  /** The addresses it may be sent to, `*` where a value goes in; empty where the address is worked out somewhere this cannot follow. */
  addresses: string[];
  /** The routes those are, by the contract's own list. An address no route with a body has gives none. */
  routes: string[];
  /** The routes the body is held to; empty where it is held to none. */
  heldTo: string[];
  /** The function that only passes on the body it was handed: each call of it is judged instead. */
  handedTo: string | null;
}

/** A function of ours that sends the body it is handed: which argument is the address, the method (or the one it always sends) and the body. */
export interface Sender {
  name: string;
  in: string;
  /** Called from other files too, under its own name. */
  shared?: boolean;
  address: number;
  method: number | string;
  body: number;
  /** What stands before the address it is given. */
  under?: string;
}

export const SENDERS: readonly Sender[] = [
  { name: "apiCall", in: "lib/invoices/shared.ts", shared: true, address: 0, method: 1, body: 2 },
  { name: "useServerPreview", in: "lib/api/useServerPreview.ts", shared: true, address: 0, method: "POST", body: 1 },
  { name: "saveLlp", in: "lib/llp/llpAnnual.ts", shared: true, address: 0, method: 1, body: 2 },
  { name: "apiPost", in: "lib/data/gst.ts", address: 0, method: "POST", body: 1 },
  { name: "send", in: "lib/api/claims.ts", address: 0, method: 1, body: 2 },
  { name: "apiCall", in: "lib/api/leave.ts", address: 0, method: 1, body: 2 },
  { name: "send", in: "lib/api/questions.ts", address: 0, method: 1, body: 2 },
  { name: "asked", in: "lib/tds/ownStatementRequests.ts", address: 0, method: 1, body: 2 },
  { name: "callApi", in: "app/accounting/lock-year/page.tsx", address: 0, method: 1, body: 2 },
  { name: "doAction", in: "app/engagements/page.tsx", address: 0, method: "POST", body: 1 },
  { name: "sendHandEdit", in: "app/clients/[id]/tax/computation/page.tsx", address: 0, method: "POST", body: 1 },
  { name: "post", in: "app/accept/page.tsx", address: 0, method: "POST", body: 1, under: "/api/public/document-acceptance/*" },
  { name: "post", in: "app/proposal/page.tsx", address: 0, method: "POST", body: 1, under: "/api/public/proposals/*" },
  { name: "post", in: "app/sign/page.tsx", address: 0, method: "POST", body: 1, under: "/api/public/engagement-letters/*" },
];

/** Where addresses are written out by name, so a request can say `LLP.partner(…)`: the constant, and its file. */
export const ADDRESS_BOOKS: Record<string, string> = { PAPER_ROUTES: "lib/documents/recordPapers.ts", LLP: "lib/llp/llpAnnual.ts" };
/** A function that gives back the address it was handed, with a question after it. */
const ADDRESS_WITH_A_QUESTION = new Set(["noteCreatePath"]);

const HOLE = "\u0000";
type Books = Record<string, Record<string, string[]>>;

export function routesOf(generated: string): string[] {
  return [...generated.slice(generated.indexOf("export interface RouteBodies")).matchAll(/^ {2}"([A-Z]+ [^"]+)":/gm)].map((m) => m[1]);
}

const parse = (source: string, file: string) => ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);

function textOf(n: ts.Node): string | null {
  if (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)) return n.text;
  if (ts.isTemplateExpression(n)) return n.head.text + n.templateSpans.map((s) => HOLE + s.literal.text).join("");
  if (ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.PlusToken) {
    const [left, right] = [textOf(n.left), textOf(n.right)];
    return left === null ? null : left + (right ?? HOLE);
  }
  return null;
}

/** `{ name: { papers: [address, …] } }` for each constant that writes addresses out. */
export function addressBooks(web: string): Books {
  const books: Books = {};
  for (const [name, file] of Object.entries(ADDRESS_BOOKS)) {
    const pages: Record<string, string[]> = {};
    const collect = (n: ts.Node) => {
      if (ts.isPropertyAssignment(n) && ts.isArrowFunction(n.initializer)) {
        const said = textOf(n.initializer.body);
        if (said !== null) (pages[n.name.getText().replace(/"/g, "")] ??= []).push(said);
      }
      ts.forEachChild(n, collect);
    };
    const find = (n: ts.Node) => {
      if (ts.isVariableDeclaration(n) && n.name.getText() === name && n.initializer) collect(n.initializer);
      else ts.forEachChild(n, find);
    };
    find(parse(readFileSync(join(web, file), "utf8"), file));
    books[name] = pages;
  }
  return books;
}

function addressesOf(n: ts.Node | undefined, books: Books): string[] {
  if (!n) return [];
  const said = textOf(n);
  if (said !== null) return [said];
  if (!ts.isCallExpression(n)) return [];
  if (ADDRESS_WITH_A_QUESTION.has(n.expression.getText())) return addressesOf(n.arguments[0], books);
  // `LLP.partner(…)`, `LLP["form-8"](…)`, `PAPER_ROUTES[kind].papers(…)`
  const [, book, page] = /^(\w+)(?:\[\w+\])?(?:\.(\w+)|\["([^"]+)"\])$/.exec(n.expression.getText()) ?? [];
  const named = page ?? /\["([^"]+)"\]$/.exec(n.expression.getText())?.[1];
  return (named && books[book]?.[named]) || [];
}

/** The route an address is: the same number of parts, each one the same word or a place the route leaves open. The one with the most fixed words wins. */
export function routeAt(routes: readonly string[], method: string, address: string): string | null {
  const parts = address.replace(new RegExp(`^${HOLE}(?=/)`), "").split("?")[0].split("/");
  const last = parts.length - 1;
  if (parts[last].length > 1) parts[last] = parts[last].replace(new RegExp(`${HOLE}$`), "");            // `…/run${query}`: the query string
  const slashless = (path: string) => path.replace(/\/$/, "").split("/");
  const asked = slashless(parts.join("/"));
  const fits = routes.map((route) => ({ route, of: slashless(route.slice(route.indexOf(" ") + 1)) }))
    .filter(({ route, of }) => route.startsWith(`${method} `) && of.length === asked.length
      && of.every((word, i) => word === asked[i] || (word.startsWith("{") && asked[i] !== "" && (asked[i] === HOLE || !asked[i].includes(HOLE)))));
  const fixed = (of: string[]) => of.filter((word) => !word.startsWith("{")).length;
  return fits.sort((a, b) => fixed(b.of) - fixed(a.of))[0]?.route ?? null;
}

const unwrapped = (n: ts.Expression): ts.Expression => (ts.isParenthesizedExpression(n) ? unwrapped(n.expression) : n);

/** Every route named in `Body<"…">` after `satisfies`; a place written `${Kind}` in it stands for each one the contract has. */
function heldTo(body: ts.Expression, routes: readonly string[]): string[] {
  const n = unwrapped(body);
  if (!ts.isSatisfiesExpression(n)) return [];
  const said = /^Body<(?:"([^"]+)"|`([^`]+)`)>(?: \| null)?$/.exec(n.type.getText());
  if (!said) return [];
  if (said[1]) return [said[1]];
  const like = new RegExp(`^${said[2].split(/\$\{\w+\}/).map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("[^/{}]+")}$`);
  return routes.filter((r) => like.test(r));
}

/** The function whose own argument `body` is (`send(path, body)` hands on what it was given), or one of `named` the request stands in. */
function handedTo(body: ts.Expression, named: ReadonlySet<string>): string | null {
  const n = unwrapped(body);
  for (let at: ts.Node = n; at.parent; at = at.parent) {
    if (!ts.isFunctionLike(at)) continue;
    const owner = at.parent;
    const name = at.name?.getText() ?? (ts.isVariableDeclaration(owner) || ts.isPropertyAssignment(owner) ? owner.name.getText() : "(a function with no name)");
    if (named.has(name)) return name;
    if (ts.isIdentifier(n) && at.parameters.some((p) => ts.isIdentifier(p.name) && p.name.text === n.text)) return name;
  }
  return null;
}

/** The text a request's `body` is made from: `JSON.stringify(x)`, or `x === undefined ? undefined : JSON.stringify(x)`. */
function stringified(n: ts.Node): ts.Expression | null {
  if (ts.isCallExpression(n)) return n.expression.getText() === "JSON.stringify" ? n.arguments[0] : null;
  return ts.isConditionalExpression(n) ? stringified(n.whenTrue) ?? stringified(n.whenFalse) : null;
}

/** The requests of one source text. */
export function sentIn(source: string, file: string, routes: readonly string[], books: Books = {}): SentBody[] {
  const sf = parse(source, file);
  const own = SENDERS.filter((s) => s.in === file);
  const senders = new Map([...SENDERS.filter((s) => s.shared), ...own].map((s) => [s.name, s]));      // a file's own comes last, so it wins
  const ownNames = new Set(own.map((s) => s.name));
  const out: SentBody[] = [];
  const add = (call: ts.CallExpression, method: string, at: string[], body: ts.Expression) => {
    out.push({ file, line: sf.getLineAndCharacterOfPosition(call.getStart(sf)).line + 1, method, addresses: at.map((a) => a.replaceAll(HOLE, "*")),
      routes: at.map((a) => routeAt(routes, method, a)).filter((r): r is string => r !== null), heldTo: heldTo(body, routes), handedTo: handedTo(body, ownNames) });
  };
  const visit = (n: ts.Node) => {
    if (ts.isCallExpression(n)) {
      let method: string | null = null, body: ts.Expression | null = null;
      for (const arg of n.arguments) if (ts.isObjectLiteralExpression(arg)) for (const p of arg.properties) {
        if (!ts.isPropertyAssignment(p)) continue;
        if (p.name.getText(sf) === "method" && ts.isStringLiteral(p.initializer)) method = p.initializer.text;
        if (p.name.getText(sf) === "body") body = stringified(p.initializer);
      }
      const by = ts.isIdentifier(n.expression) ? senders.get(n.expression.text) : undefined;
      if (body) add(n, method ?? "?", addressesOf(n.arguments[0], books), body);
      else if (by && n.arguments.length > by.body && n.arguments[by.body].getText(sf) !== "undefined") {
        const m = typeof by.method === "string" ? null : n.arguments[by.method];
        add(n, m === null ? String(by.method) : ts.isStringLiteral(m) ? m.text : "?",
          addressesOf(n.arguments[by.address], books).map((a) => (by.under?.replaceAll("*", HOLE) ?? "") + a), n.arguments[by.body]);
      }
    }
    ts.forEachChild(n, visit);
  };
  visit(sf);
  return out;
}

/** Every request the app sends with a body: `lib`, `app` and `components`, without their tests. */
export function everyBody(web: string): SentBody[] {
  const routes = routesOf(readFileSync(join(web, "contract/routes.generated.ts"), "utf8"));
  const books = addressBooks(web);
  const out: SentBody[] = [];
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (/\.tsx?$/.test(name) && !/\.(test|generated)\.tsx?$/.test(name)) out.push(...sentIn(readFileSync(path, "utf8"), relative(web, path), routes, books));
    }
  };
  for (const top of ["lib", "app", "components"]) walk(join(web, top));
  return out;
}

/** What is wrong with one request, in words, or null. */
export function wrongWith(b: SentBody): string | null {
  const at = `${b.file}:${b.line} ${b.method} ${b.addresses.join(" or ") || "(an address this cannot follow)"}`;
  if (b.handedTo && !b.heldTo.length) return SENDERS.some((s) => s.name === b.handedTo && s.in === b.file) ? null : `${at}: "${b.handedTo}" sends what it is handed and is not in SENDERS`;
  if (b.addresses.length && !b.routes.length) return `${at}: no route takes a body there`;
  if (!b.heldTo.length) return `${at}: held to no route's model. Write \`satisfies Body<"${b.routes[0] ?? "METHOD /api/…"}">\``;
  if (!b.addresses.length) return `${at}: held to ${b.heldTo[0]}, and nothing here says that is where it goes`;
  const [sent, held] = [new Set(b.routes), new Set(b.heldTo)];
  return sent.size === held.size && [...sent].every((r) => held.has(r)) ? null : `${at}: sent to ${[...sent].join(", ")} and held to ${[...held].join(", ")}`;
}
