/**
 * NOTHING A PERSON TYPES IS SENT UNDER A NAME THE ROUTE DOES NOT HAVE (POST-A-033).
 * Run with: node --experimental-strip-types --test scripts/a-request-sends-no-field-its-route-ignores.test.ts
 *
 * The server ignores a field its model does not have and says nothing. `satisfies Body<"…">` refuses one that is written out in the braces, and not one that comes
 * in by `...form` or in a list built above, which is how most screens send what was typed. So this asks the type checker what each body holds, and each row of a
 * list in it, and names what the route would drop. A function that is handed its body (`update: (id, body: Body<"PATCH …">) => …`) compares that type with itself,
 * so there the question is asked of what each CALLER hands it. A route that takes a free object is not judged: it says nothing about what it reads.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import ts from "typescript";

const WEB = path.join(import.meta.dirname, "..");
const each = (t: ts.Type): readonly ts.Type[] => (t.isUnion() ? t.types : [t]);

/** "file:line BODY ignores: names", for every body held to a route and everything handed to a function that takes one. The second and third answers are how many
 *  of each were read. */
function ignored(files: readonly string[], options: ts.CompilerOptions, root: string): [string[], number, number] {
  const program = ts.createProgram(files, { ...options, noEmit: true });
  const checker = program.getTypeChecker();
  const out: string[] = [];
  let read = 0, handed = 0;
  const names = (t: ts.Type) => new Set(each(t).flatMap((x) => checker.getPropertiesOfType(x).map((p) => p.name)));
  const free = (t: ts.Type) => each(t).some((x) => !!x.getStringIndexType() || !!(x.flags & (ts.TypeFlags.NonPrimitive | ts.TypeFlags.Unknown | ts.TypeFlags.Any)));
  const rowOf = (t: ts.Type) => each(t).filter((x) => checker.isArrayType(x)).map((x) => checker.getTypeArguments(x as ts.TypeReference)[0])[0];
  const more = (sent: ts.Type, taken: ts.Type) => (free(taken) ? [] : [...names(sent)].filter((name) => !names(taken).has(name)));
  const sources = files.map((file) => program.getSourceFile(file)).filter((source) => source !== undefined);
  // The parameters a function sends as they are (`body satisfies Body<"…">`), whatever type is written on them, with the route each goes to.
  const passedOn = new Map<ts.Node, ts.TypeNode>();
  const collect = (node: ts.Node): void => {
    if (ts.isSatisfiesExpression(node) && /^Body</.test(node.type.getText()) && ts.isIdentifier(node.expression)) {
      const from = checker.getSymbolAtLocation(node.expression)?.valueDeclaration;
      if (from && ts.isParameter(from)) passedOn.set(from, node.type);
    }
    ts.forEachChild(node, collect);
  };
  sources.forEach(collect);
  for (const source of sources) {
    const file = source.fileName;
    const compare = (node: ts.Node, sent: ts.Type, taken: ts.Type, body: string): void => {
      const where = `${path.relative(root, file)}:${source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1} ${body}`;
      const top = more(sent, taken);
      if (top.length) out.push(`${where} ignores: ${top.join(", ")}`);
      for (const list of names(taken)) {
        const of = (t: ts.Type) => each(t).map((x) => checker.getPropertyOfType(x, list)).filter((p) => p !== undefined).map((p) => rowOf(checker.getTypeOfSymbolAtLocation(p, node))).find(Boolean);
        const [rowSent, rowTaken] = [of(sent), of(taken)];
        const inRow = rowSent && rowTaken && names(rowTaken).size && !(rowTaken.flags & (ts.TypeFlags.StringLike | ts.TypeFlags.NumberLike)) ? more(rowSent, rowTaken) : [];
        if (inRow.length) out.push(`${where} ignores in each of ${list}: ${inRow.join(", ")}`);
      }
    };
    const visit = (node: ts.Node): void => {
      if (ts.isSatisfiesExpression(node) && /^Body</.test(node.type.getText(source))) {
        read++;
        compare(node, checker.getTypeAtLocation(node.expression), checker.getTypeFromTypeNode(node.type), node.type.getText(source));
      }
      if (ts.isCallExpression(node)) {
        const takes = checker.getResolvedSignature(node)?.declaration?.parameters ?? [];
        node.arguments.forEach((given, at) => {
          const asked = takes[at];
          const body = asked && ts.isParameter(asked) ? passedOn.get(asked) ?? (asked.type && /\bBody</.test(asked.type.getText()) ? asked.type : undefined) : undefined;
          if (!body) return;
          handed++;
          compare(given, checker.getTypeAtLocation(given), checker.getTypeFromTypeNode(body), body.getText());
        });
      }
      ts.forEachChild(node, visit);
    };
    visit(source);
  }
  return [out, read, handed];
}

test("no body carries a field its route would drop", () => {
  const config = ts.getParsedCommandLineOfConfigFile(path.join(WEB, "tsconfig.json"), {}, { ...ts.sys, onUnRecoverableConfigFileDiagnostic: () => {} });
  assert.ok(config);
  const [found, read, handed] = ignored(config.fileNames.filter((f) => !f.includes("/scripts/") && !/\.test\.tsx?$/.test(f)), config.options, WEB);
  assert.ok(read > 600, `only ${read} bodies were read: the finder has gone blind`);
  assert.ok(handed > 200, `only ${handed} bodies handed to a function were read: the finder has gone blind`);
  assert.deepEqual(found, []);
});

test("a field that comes in by a spread, in a row of a list, or in what a function is handed, is named", () => {
  const dir = mkdtempSync(path.join(tmpdir(), "ignored-"));
  const file = path.join(dir, "x.ts");
  writeFileSync(file, `
    type Body<R extends string> = R extends "POST /a" ? { title: string; lines?: { qty: number }[] | null } : { title: string; extra: object };
    const form = { title: "t", assigned_to: "me" };
    const lines = [{ qty: 1, discount: 5 }];
    export const a = { ...form } satisfies Body<"POST /a">;
    export const b = { title: "t", lines } satisfies Body<"POST /a">;
    export const c = { title: "t", lines: [{ qty: 1 }] } satisfies Body<"POST /a">;
    export const d = { title: "t", extra: form } satisfies Body<"POST /b">;
    const send = (id: string, body: Body<"POST /a">) => id + JSON.stringify(body satisfies Body<"POST /a">);
    export const e = send("1", form) + send("2", { title: "t" }) + send("3", { title: "t", lines });
    const post = (body: { title: string }) => JSON.stringify(body satisfies Body<"POST /a">);
    export const f = post(form) + post({ title: "t" });
  `);
  try {
    assert.deepEqual(ignored([file], { strict: true, target: ts.ScriptTarget.ES2022 }, dir), [[
      `x.ts:5 Body<"POST /a"> ignores: assigned_to`, `x.ts:6 Body<"POST /a"> ignores in each of lines: discount`,
      `x.ts:10 Body<"POST /a"> ignores: assigned_to`, `x.ts:10 Body<"POST /a"> ignores in each of lines: discount`,
      `x.ts:12 Body<"POST /a"> ignores: assigned_to`], 6, 5]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});
