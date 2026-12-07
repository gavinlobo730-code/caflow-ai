// A number is never the condition that shows a part of a screen (POST-A-643).
//
// In JSX, `{count && <Thing />}` renders the number itself when the count is zero: React prints `0` where the condition is the
// number zero, so a screen shows a stray "0" with nothing beside it. The owner saw one under a copilot reply whose recorded
// token count was zero (the token line itself went, because a CA has no use for it). The rule is the shape, read with the type
// checker so a name cannot hide it: the left side of `&&` inside a JSX expression may not be a number (or a union holding one).
// Write `count > 0 && ...`, `count != null && ...` or `Boolean(count) && ...` instead, saying which you mean.
//
// Run with:  node --experimental-strip-types --test scripts/a-number-is-never-the-condition-that-shows-a-part-of-a-screen.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import ts from "typescript";

const WEB = path.join(import.meta.dirname, "..");

/** A number, or a number that may be missing (`number | undefined | null`). A value typed as anything React can show (a
 *  ReactNode, which includes number) is not: what it renders is the caller's to choose, and a node is not a count. */
function numberish(type: ts.Type): boolean {
  if (type.flags & ts.TypeFlags.NumberLike) return true;
  if (!type.isUnion()) return false;
  const present = type.types.filter((t) => !(t.flags & (ts.TypeFlags.Undefined | ts.TypeFlags.Null)));
  return present.length > 0 && present.every((t) => (t.flags & ts.TypeFlags.NumberLike) !== 0);
}

/** The conditions of the `&&` chain an expression is, after its brackets: `a && b && c` has `a` and `b`. */
function conditions(expression: ts.Expression): ts.Expression[] {
  let e = expression;
  while (ts.isParenthesizedExpression(e)) e = e.expression;
  if (!ts.isBinaryExpression(e) || e.operatorToken.kind !== ts.SyntaxKind.AmpersandAmpersandToken) return [];
  const operands = (x: ts.Expression): ts.Expression[] => {
    let y = x;
    while (ts.isParenthesizedExpression(y)) y = y.expression;
    return ts.isBinaryExpression(y) && y.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken
      ? [...operands(y.left), y.right] : [y];
  };
  return operands(e.left);
}

/** Every `{number && ...}` in the screens, as "file:line text". */
function findings(files: readonly string[], options: ts.CompilerOptions): string[] {
  const program = ts.createProgram(files, { ...options, noEmit: true });
  const checker = program.getTypeChecker();
  const out: string[] = [];
  for (const file of files) {
    const source = program.getSourceFile(file);
    if (!source) continue;
    const visit = (node: ts.Node): void => {
      // What a `{...}` in JSX renders: in `a && b && <X />` it is `a` when `a` is falsy, then `b`, so each condition counts.
      if (ts.isJsxExpression(node) && node.expression) {
        for (const condition of conditions(node.expression)) {
          if (numberish(checker.getTypeAtLocation(condition))) {
            const { line } = source.getLineAndCharacterOfPosition(condition.getStart(source));
            out.push(`${path.relative(WEB, file)}:${line + 1} ${condition.getText(source)} && …`);
          }
        }
      }
      ts.forEachChild(node, visit);
    };
    visit(source);
  }
  return out;
}

function screens(): { files: string[]; options: ts.CompilerOptions } {
  const configPath = ts.findConfigFile(WEB, ts.sys.fileExists, "tsconfig.json")!;
  const parsed = ts.parseJsonConfigFileContent(ts.readConfigFile(configPath, ts.sys.readFile).config, ts.sys, WEB);
  const files = parsed.fileNames.filter((f) => f.endsWith(".tsx") && /^(app|components)[\\/]/.test(path.relative(WEB, f))
    && !/\.test\.tsx$/.test(f));
  return { files, options: parsed.options };
}

test("no screen shows a part of itself on a number, which renders a stray 0 when the number is zero", () => {
  const { files, options } = screens();
  assert.ok(files.length > 300, `only ${files.length} screen files found: the scan has stopped seeing them`);
  assert.deepEqual(findings(files, options), [], "say which you mean: `n > 0 &&`, `n != null &&` or `Boolean(n) &&`");
});

test("the rule sees the shape it is about, and lets a comparison or a Boolean through", async () => {
  const fs = await import("node:fs");
  const os = await import("node:os");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stray-zero-"));
  const file = path.join(dir, "probe.tsx");
  fs.writeFileSync(file, [
    "declare const n: number; declare const m: number | undefined; declare const s: string; declare const b: boolean;",
    "export const A = <div>{n && <span>{n} tokens</span>}</div>;",
    "export const B = <div>{m && <span>x</span>}</div>;",
    "export const C = <div>{n > 0 && <span>x</span>}{Boolean(m) && <i />}{s && <b />}{b && <u />}</div>;",
    "export const D = () => { const ok = n && 1; return <p>{ok}</p>; };",
    "declare const node: import('react').ReactNode; export const E = <div>{node && <i />}</div>;",
  ].join("\n"));
  const found = findings([file], { jsx: ts.JsxEmit.Preserve, strict: true, noEmit: true, skipLibCheck: true });
  assert.deepEqual(found.map((f) => f.split(":")[1].split(" ")[0]), ["2", "3"], found.join("\n"));
});
