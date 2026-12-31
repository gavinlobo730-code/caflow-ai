/**
 * EVERY SCREEN'S WORDING CAN BE COLLECTED, AND THE SCREENS WRITTEN AGAIN IN OTHER WORDS (POST-B-282, the owner, 30-11-2026: prepare only, translate nothing).
 *
 * The product is in English and stays so. What is kept true here is that it can be translated without going through every screen by hand: `wording.ts` reads each piece
 * of wording as a whole sentence and can put another in its place. The proof is the whole tree: every screen file is written in a made-up language, read again, and must
 * say exactly the made-up words and nothing must be lost. A file the reader cannot follow fails here on the day it is written, which is the only day that is cheap.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import ts from "typescript";
import { messagesOf, screenFiles, storedIn, withWords } from "./wording.ts";

const WEB = resolve(import.meta.dirname, "..");
const files = screenFiles(WEB).map((f): [string, string] => [f, readFileSync(join(WEB, f), "utf8")]);
const stored = storedIn(files);
const said = (code: string, more: string[] = []) => messagesOf("x.tsx", code, new Set(more)).map((m) => m.words);
const written = (code: string, words: Record<string, string>) => withWords("x.tsx", code, (w) => words[w] ?? null);

test("the whole product, written in a made-up language and read again, says those words and only those", () => {
  let n = 0; const lost: string[] = []; const broken: string[] = [];
  for (const [file, text] of files) {
    const was = messagesOf(file, text, stored).map((m) => m.words);
    const other = withWords(file, text, (w) => `Qq ${w}`, stored);
    const parsed = ts.createSourceFile(file, other, ts.ScriptTarget.Latest, false, file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS) as ts.SourceFile & { parseDiagnostics: ts.Diagnostic[] };
    if (parsed.parseDiagnostics.length > 0) broken.push(`${file}: ${ts.flattenDiagnosticMessageText(parsed.parseDiagnostics[0].messageText, " ")}`);
    const now = messagesOf(file, other, stored).map((m) => m.words);
    const have = new Set(now);
    lost.push(...was.filter((w) => !have.has(`Qq ${w}`)).map((w) => `${file}: ${w}`));
    n += was.length;
  }
  assert.deepEqual(broken, [], "these files do not parse once their wording is replaced");
  assert.deepEqual(lost, [], "this wording was read and could not be written back");
  assert.ok(n > 20_000, `only ${n} pieces of wording were read: the reader has stopped seeing something`);
});

test("a file with nothing said in its place is not touched, to the letter", () => {
  for (const [file, text] of files) assert.equal(withWords(file, text, () => null, stored), text, file);
});

test("a sentence is read whole, with a named gap for a value and a numbered tag for an element inside it", () => {
  assert.deepEqual(said(`const a = <p>Read the <b>notice</b> before {formatDate(x.due_date)}, and\n   keep it.</p>;`), ["Read the <1>notice</1> before {due_date}, and keep it."]);
  assert.deepEqual(said("const a = `Take ${m.name} off the group?`;"), ["Take {name} off the group?"]);
  assert.deepEqual(said(`const a = "It was not saved. " + why + " Try again.";`), ["It was not saved. {why} Try again."]);
  assert.deepEqual(said(`const a = <p>{n} bill{n === 1 ? "" : "s"} left</p>;`), ["{n} bill{s} left"], "an ending the code adds is named by what it adds");
  assert.deepEqual(said(`const a = <Button><Plus /> New invoice</Button>;`), ["New invoice"], "an icon beside the words is not part of them");
  assert.deepEqual(said(`const a = <p>{ok ? "Yes" : "Not yet"} on {day}</p>;`), ["{1} on {day}", "Yes", "Not yet"]);
});

test("what a program reads is not wording: a class, a column list, a comparison, a stored word, a header, a path, a script", () => {
  for (const code of [
    `const a = <p className="text-xs font-medium text-ps-body" />;`, `const a = cn("rounded-lg px-3 py-2", on && "border bg-white");`, `const q = db.from("clients").select("id, client_name, gstin");`,
    `const a = status === "Ready For Review";`, `const h = { "Content-Type": "application/json; charset=utf-8", Authorization: \`Bearer \${t}\` };`, `const s = "if (a) { b(); }";`,
    `type T = "Needs Attention"; const a: T = "Needs Attention";`, `const TABS = ["Advance Tax", "ITR Status"] as const;`,
    `const STATES = ["Tamil Nadu", "West Bengal"]; const a = STATES.map((s) => <option key={s} value={s}>{s}</option>);`,
  ]) assert.deepEqual(said(code), [], code);
  assert.deepEqual(said(`const STATUS_LABELS = { at_risk: "At Risk", ok: "Healthy" };`, ["At Risk", "Healthy"]), ["At Risk", "Healthy"], "the words FOR a stored word are wording");
  assert.deepEqual(said(`const a = <Field label="Critical" value="Critical" />;`, ["Critical"]), ["Critical"]);
});

test("other words are written back with the values and the elements where the new sentence puts them", () => {
  assert.equal(written("const a = `Take ${m.name} off ${group}?`;", { "Take {name} off {group}?": "{group} se {name} hatayein?" }), "const a = `${group} se ${m.name} hatayein?`;");
  assert.equal(written(`const a = <p>Read the <b>notice</b> by {day}.</p>;`, { "Read the <1>notice</1> by {day}.": "{day} tak <1>suchna</1> padhein." }), `const a = <p>{day}{" tak "}<b>{"suchna"}</b>{" padhein."}</p>;`);
  assert.equal(written(`const a = <Input label="Name" className="w-32" />;`, { Name: 'Naam "poora"' }), `const a = <Input label={"Naam \\"poora\\""} className="w-32" />;`);
  assert.equal(written(`const a = <p>{n} bill{n === 1 ? "" : "s"}</p>;`, { "{n} bill{s}": "{n} bill" }), `const a = <p>{n}{" bill"}</p>;`, "a language may leave an ending out");
  assert.throws(() => written(`const a = <p>Due {day}</p>;`, { "Due {day}": "Due {date}" }), /has a gap/);
});
