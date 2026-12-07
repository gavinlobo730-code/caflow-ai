// A screen's own request helper reads a refusal before it hands the answer back (POST-A-650). Run with:
//   node --experimental-strip-types --test scripts/a-helper-that-returns-the-answer-reads-a-refusal-first.test.ts
//
// WHY THIS EXISTS
//     The nightly walk was taught to press each editor's save while the server refuses it in a sentence, and to look for that sentence
//     on the screen. Fifteen screens kept a request helper of their own that returned the body as it came: a FastAPI refusal is
//     `{"detail": "..."}` under an error status and carries no `error`, so the caller's `json.error ?? "Failed to save"` printed its own
//     fallback, or nothing, where the server had said what to correct (a task from a template, a health override, a renewal among them).
//
//     The rule, over the whole tree and by shape rather than by file: a function that RETURNS `jsonPlain(...)` reads a failed status
//     first, by testing the response's `ok` and handing a failure to lib/api's `errorMessage`, the one reader of a refusal, or to one of
//     the two readers built on it that keep more than the sentence: `refusalFrom` (the sentence and the server's code, for a screen that
//     offers the way past a refusal) and lib/invoices' `refusalSentence` (which says a bare status as advice). The branding logo's upload
//     printed `API error 422: {"detail": ...}` and was found by this rule.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

const WEB = path.join(import.meta.dirname, "..");

/** The readers of a refusal: `errorMessage`, and the two built on it named in the header. */
const READERS = /\b(errorMessage|refusalFrom|refusalSentence)\(/;

function sources(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name === "node_modules" || e.name.startsWith(".")) continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) sources(p, out);
    else if (/\.(ts|tsx)$/.test(p) && !/\.test\.tsx?$/.test(p)) out.push(p);
  }
  return out;
}

/** Each function that returns `jsonPlain(...)` without testing `.ok` and calling a reader of a refusal first, as "file:line". */
export function unguarded(file: string, code: string): string[] {
  const src = ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, file.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const out: string[] = [];
  const isFn = (n: ts.Node): n is ts.FunctionLikeDeclaration =>
    ts.isFunctionDeclaration(n) || ts.isFunctionExpression(n) || ts.isArrowFunction(n) || ts.isMethodDeclaration(n);
  const visit = (n: ts.Node): void => {
    if (ts.isReturnStatement(n) && n.expression) {
      let e: ts.Expression = n.expression;
      if (ts.isAwaitExpression(e)) e = e.expression;
      if (ts.isCallExpression(e) && ts.isIdentifier(e.expression) && e.expression.text === "jsonPlain") {
        let fn: ts.Node | undefined = n.parent;
        while (fn && !isFn(fn)) fn = fn.parent;
        const before = fn ? code.slice(fn.getStart(src), n.getStart(src)) : "";
        if (!/\.ok\b/.test(before) || !READERS.test(before)) {
          out.push(`${file}:${src.getLineAndCharacterOfPosition(n.getStart(src)).line + 1}`);
        }
      }
    }
    ts.forEachChild(n, visit);
  };
  visit(src);
  return out;
}

test("every helper that returns the answer reads a refusal through errorMessage first", () => {
  const files = [...sources(path.join(WEB, "app")), ...sources(path.join(WEB, "components")), ...sources(path.join(WEB, "lib"))];
  let seen = 0;
  const bad: string[] = [];
  for (const f of files) {
    const code = fs.readFileSync(f, "utf8");
    if (!code.includes("jsonPlain")) continue;
    const rel = path.relative(WEB, f).split(path.sep).join("/");
    seen += (code.match(/return (await )?jsonPlain\b/g) ?? []).length;
    bad.push(...unguarded(rel, code));
  }
  assert.ok(seen >= 25, `only ${seen} helpers that return jsonPlain were found: the rule is reading nothing`);
  assert.deepEqual(bad, [], "test `res.ok` and return `errorMessage(res)` before handing the body back");
});

test("the rule tells a guarded helper from one that hands a refusal on", () => {
  const guarded = [
    "async function a(path: string) {",
    "  const res = await fetchBounded(path, {}, 'read');",
    "  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };",
    "  return jsonPlain(res, 'read');",
    "}",
  ].join("\n");
  const open = "async function b(path: string) {\n  const res = await fetchBounded(path, {}, 'read');\n  return jsonPlain(res, 'read');\n}";
  assert.deepEqual(unguarded("probe.ts", guarded), []);
  assert.deepEqual(unguarded("probe.ts", open), ["probe.ts:3"]);
});
