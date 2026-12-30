// A text box, a drop-down and a text area are the shared ones (POST-A-138). Run with:
//   node --experimental-strip-types --test scripts/a-text-box-is-the-shared-one.test.ts
//
// WHAT WAS WRONG
//   `components/ui/field.tsx` has held `Input`, `Select` and `Textarea` since September 2026, and the screens went on writing their own: 1,517 hand-written
//   boxes in 356 files against 275 uses of the shared ones. Each carried its own string of classes, so there were eighteen ways of showing that the keyboard is
//   in a box and 603 boxes with none of them, 1,439 had no look of their own for a box that is switched off, and the arrow of a drop-down was the browser's own
//   on all but five. A change to how a box looks had to be made 1,517 times, so it was not made.
//
// THE RULE (the TypeScript parser and not a regex)
//   An `<input>` a person types in, a `<select>` and a `<textarea>` are written only in `components/ui/`. A tick box, a radio button, a file, a colour, a slider and a
//   hidden field are other controls and are not asked about. What a screen needs of its own (a width, a mono number, a smaller box in a table's row) goes in
//   `className` or `size="sm"` on the shared one.
//
// WHAT STAYS, each with its reason and its count, exact both ways: a box whose frame is drawn by what stands round it, because the picture or the rupee sign
//   beside it belongs inside the same border.
//
// WHAT A SCREEN MAY NOT DO TO A SHARED BOX (30-12-2026: an independent reading of the conversion found fifteen boxes and 29 red borders that did, none of them seen by a measurement of
// every box's size and letters)
//   WRITE A CLASS ANOTHER OF ITS OWN UNDOES. The last one wins, so in `pl-9 pr-4 px-0` the room for the magnifying glass is gone and the words start under it.
//   TAKE THE ROOM AWAY FROM THE ARROW of a `Select`: `px-2` after its own `pr-8` puts the chosen words under it (write `pl-2`).
//   DRAW A SECOND ARROW beside a `Select`, which has one.
//   MAKE THE BORDER RED BY HAND. The colour of the box the keyboard is in wins over it, so a wrong entry looks right while it is being typed. `invalid` wins.
//
// WHAT IT DOES NOT SEE
//   A box made with `createElement`, a class that comes through a prop or from another file, and a class that undoes what the shared one gives (a screen may still
//   write `border-0`).
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";
import { cn } from "../lib/utils.ts";
import { SOURCES, WEB, sharedUsesByFile } from "./formControlSources.ts";

const OTHER_KINDS = new Set(["checkbox", "radio", "file", "hidden", "color", "range", "submit", "button", "reset", "image"]);
const BOXES = new Set(["input", "select", "textarea"]);

/** The line of every hand-written box in a file: an input that is typed in, a select or a text area. */
export function handWrittenBoxes(source: string, file = "x.tsx"): number[] {
  const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const out: number[] = [];
  const visit = (n: ts.Node): void => {
    if ((ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) && BOXES.has(n.tagName.getText(sf))) {
      const type = n.attributes.properties.find((a): a is ts.JsxAttribute => ts.isJsxAttribute(a) && a.name.getText(sf) === "type")?.initializer;
      const said = type && (ts.isStringLiteral(type) ? type.text
        : ts.isJsxExpression(type) && type.expression && ts.isStringLiteralLike(type.expression) ? type.expression.text : null);
      if (!(n.tagName.getText(sf) === "input" && said && OTHER_KINDS.has(said.toLowerCase()))) out.push(sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1);
    }
    ts.forEachChild(n, visit);
  };
  visit(sf);
  return out;
}

/** The boxes that stay, and what stands round each. */
const FRAMED_FROM_OUTSIDE: Record<string, [number, string]> = {
  "app/clients/[id]/knowledge/page.tsx": [1, "the search bar: the glass and the box share one border"],
  "app/knowledge/page.tsx": [1, "the search bar: the glass and the box share one border"],
  "app/team/assignments/page.tsx": [1, "the search bar: the glass and the box share one border"],
  "components/SearchModal.tsx": [1, "the search over everything: the box is the dialog's own top row"],
  "components/portal/TaxDeclarationTab.tsx": [1, "the rupee sign and the amount share one border"],
};

test("the walk reads the tree, and the shared boxes are what it is made of", () => {
  assert.ok(SOURCES.length > 400, `read only ${SOURCES.length} files`);
  const uses: Record<string, number> = {};
  for (const list of Object.values(sharedUsesByFile())) for (const u of list) uses[u.component] = (uses[u.component] ?? 0) + 1;
  for (const [component, floor] of [["Input", 900], ["Select", 480], ["Textarea", 90]] as const) {
    assert.ok((uses[component] ?? 0) >= floor, `${component}: ${uses[component] ?? 0} uses found, expected at least ${floor}`);
  }
});

test("nobody writes a box by hand, but for the few whose frame is drawn round them", () => {
  const found: Record<string, number> = {};
  const where: string[] = [];
  for (const f of SOURCES) {
    if (f.startsWith("components/ui/")) continue;
    const lines = handWrittenBoxes(fs.readFileSync(path.join(WEB, f), "utf8"), f);
    if (lines.length) { found[f] = lines.length; where.push(`${f}:${lines.join(", ")}`); }
  }
  assert.deepEqual(found, Object.fromEntries(Object.entries(FRAMED_FROM_OUTSIDE).map(([f, [n]]) => [f, n])),
    "use Input, Select or Textarea from @/components/ui/field (size=\"sm\" for a small one, className for a width). If a picture or a sign shares the box's own border, " +
    "name the file here with that reason; if one has gone, take it off.\n  " + where.join("\n  "));
  for (const [f, [, why]] of Object.entries(FRAMED_FROM_OUTSIDE)) assert.ok(why.length > 20, `${f} needs its reason`);
});

test("the reader tells a box a person types in from the other controls", () => {
  const seen = (jsx: string) => handWrittenBoxes(`export const X = () => (<div>${jsx}</div>);`).length;
  assert.equal(seen(`<input value={v} />`), 1, "an input with no type is a text box");
  assert.equal(seen(`<input type="month" value={v} />`), 1);
  assert.equal(seen(`<input type={shown ? "text" : "password"} />`), 1, "a type worked out in code is asked about");
  assert.equal(seen(`<select><option>a</option></select><textarea rows={2} />`), 2);
  assert.equal(seen(`<input type="checkbox" /><input type={"file"} /><input type="radio" /><input type='hidden' />`), 0);
  assert.equal(seen(`<Input value={v} /><Select /><Textarea />`), 0);
  assert.equal(handWrittenBoxes("// <input />\nconst s = 'an <input> in words';\nexport const Y = 1;").length, 0, "a comment or a sentence is not a box");
});

// ── what a screen adds to a shared box ──────────────────────────────────────

/** Every string an expression can come to, as far as the file itself says; "" stands for a part it does not. */
function canBe(n: ts.Expression | undefined, sf: ts.SourceFile, depth = 0): string[] {
  if (!n || depth > 5) return [""];
  const each = (parts: string[][], glue: string) => parts.reduce((all, some) => all.flatMap((a) => some.map((b) => a + glue + b)), [""]).slice(0, 64);
  if (ts.isParenthesizedExpression(n) || ts.isAsExpression(n)) return canBe(n.expression, sf, depth);
  if (ts.isStringLiteralLike(n)) return [n.text];
  if (ts.isTemplateExpression(n)) return each([[n.head.text], ...n.templateSpans.map((s) => canBe(s.expression, sf, depth + 1).map((x) => x + s.literal.text))], "");
  if (ts.isConditionalExpression(n)) return [...canBe(n.whenTrue, sf, depth + 1), ...canBe(n.whenFalse, sf, depth + 1)];
  if (ts.isBinaryExpression(n)) {
    if (n.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken) return ["", ...canBe(n.right, sf, depth + 1)];
    if (n.operatorToken.kind === ts.SyntaxKind.PlusToken) return each([canBe(n.left, sf, depth + 1), canBe(n.right, sf, depth + 1)], "");
    return [...canBe(n.left, sf, depth + 1), ...canBe(n.right, sf, depth + 1)];
  }
  if (ts.isCallExpression(n) && n.expression.getText(sf) === "cn") return each(n.arguments.map((a) => canBe(a, sf, depth + 1)), " ");
  if (ts.isIdentifier(n)) {
    let found: ts.Expression | undefined;
    const look = (x: ts.Node): void => { if (ts.isVariableDeclaration(x) && x.name.getText(sf) === n.text) found = x.initializer; else ts.forEachChild(x, look); };
    look(sf);
    return canBe(found, sf, depth + 1);
  }
  return [""];
}

const SHARED = new Set(["Input", "Select", "Textarea", "DateInput"]);
const words = (s: string) => s.split(/\s+/).filter(Boolean);

/** What is wrong with the way a file dresses its shared boxes. */
export function wronglyDressed(source: string, file = "x.tsx"): string[] {
  const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const out: string[] = [];
  const at = (n: ts.Node) => `${file}:${sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1}`;
  const visit = (n: ts.Node): void => {
    if ((ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) && SHARED.has(n.tagName.getText(sf))) {
      const given = n.attributes.properties.find((a): a is ts.JsxAttribute => ts.isJsxAttribute(a) && a.name.getText(sf) === "className")?.initializer;
      const said = !given ? [] : ts.isStringLiteral(given) ? [given.text] : ts.isJsxExpression(given) ? canBe(given.expression, sf) : [];
      for (const classes of said) {
        const kept = new Set(words(cn(classes)));
        const undone = words(classes).filter((c) => !kept.has(c));
        if (undone.length) out.push(`${at(n)} "${undone.join(" ")}" is undone by another class of the same box: ${classes.trim()}`);
        if (n.tagName.getText(sf) === "Select" && !words(cn("pr-8", classes)).some((c) => /^pr-/.test(c))) out.push(`${at(n)} the room for the arrow is taken away: ${classes.trim()}`);
        if (words(classes).includes("border-state-problem")) out.push(`${at(n)} a wrong entry is said with \`invalid\`, and the border follows`);
      }
    }
    if (ts.isJsxElement(n) || ts.isJsxFragment(n)) {
      const beside = n.children.map((c) => c.getText(sf));
      const arrow = n.children.find((c) => !(ts.isJsxElement(c) && c.openingElement.tagName.getText(sf) === "Select") && /<Chevron(Down|sUpDown)\b/.test(c.getText(sf)) && !/<(Select|button|Button)\b/.test(c.getText(sf)));
      if (arrow && beside.some((t) => t.startsWith("<Select"))) out.push(`${at(arrow)} a second arrow: a Select draws its own`);
    }
    ts.forEachChild(n, visit);
  };
  visit(sf);
  return [...new Set(out)];
}

test("a screen does not undo its own classes, crowd the arrow, draw a second one or make a border red by hand", () => {
  const wrong = SOURCES.filter((f) => !f.startsWith("components/ui/")).flatMap((f) => wronglyDressed(fs.readFileSync(path.join(WEB, f), "utf8"), f));
  assert.deepEqual(wrong, []);
});

test("each of the four is seen, and a box dressed rightly is not", () => {
  const seen = (jsx: string) => wronglyDressed(`const MONO = "font-mono"; export const X = () => (<div>${jsx}</div>);`);
  assert.match(seen(`<Input className="pl-9 pr-4 px-0 py-2" />`).join(), /"pl-9 pr-4" is undone/);
  assert.match(seen("<Input className={`w-24 ${bad ? \"w-32\" : \"\"}`} />").join(), /"w-24" is undone/);
  assert.match(seen(`<Select className="px-2" />`).join(), /the room for the arrow/);
  assert.match(seen("<Input className={`${MONO} ${bad ? \"border-state-problem\" : \"\"}`} />").join(), /said with `invalid`/);
  assert.match(seen(`<div><Select value={v}><option>a</option></Select><ChevronDown size={9} /></div>`).join(), /a second arrow/);
  assert.deepEqual(seen(`<Input invalid={bad} className="pl-9 pr-4 py-2.5" /><Select className={cn("pl-2 w-auto", MONO)} /><button><ChevronDown /></button>`), []);
});
