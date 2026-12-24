/**
 * A BUTTON THAT SHOWS ONLY A PICTURE SAYS WHAT IT DOES (24 December 2026).
 *
 * The walk that opens every screen had always walked empty lists, and a row's buttons are drawn only when there is a row: with real rows in the database it found
 * thirty-seven "delete this time entry" buttons and five on the task templates that a screen reader announces as "button" and nothing else (WCAG 2.1, 4.1.2). This reads the
 * source instead, so a list nobody has a row for is held too: a <button>, <Button>, <Link> or <a> whose content is only pictures carries `aria-label`, `aria-labelledby`
 * or `title`, unless it spreads props that may carry one.
 */
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";
import ts from "typescript";

const WEB = join(import.meta.dirname, "..");
const PRESSED = new Set(["button", "Button", "Link", "a"]);
const NAMES = new Set(["aria-label", "aria-labelledby", "title"]);

function files(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const at = join(dir, name);
    if (statSync(at).isDirectory()) files(at, out);
    else if (name.endsWith(".tsx")) out.push(at);
  }
  return out;
}

/** Whether what is drawn is only pictures: components that take a `size` or are an <svg>, with no text and no expression that could be text. */
function onlyPictures(children: readonly ts.JsxChild[]): boolean {
  let pictures = 0;
  const picture = (node: ts.Node): boolean => {
    if (ts.isJsxText(node)) return node.text.trim() === "";
    if (ts.isJsxExpression(node)) return !node.expression || picture(node.expression);
    if (ts.isParenthesizedExpression(node)) return picture(node.expression);
    if (ts.isConditionalExpression(node)) return picture(node.whenTrue) && picture(node.whenFalse);
    if (ts.isJsxSelfClosingElement(node)) {
      const drawn = node.attributes.properties.some((p) => ts.isJsxAttribute(p) && ["size", "className"].includes(p.name.getText()));
      if (drawn) pictures += 1;
      return drawn;
    }
    if (ts.isJsxElement(node) && node.openingElement.tagName.getText() === "svg") { pictures += 1; return true; }
    return false;
  };
  return children.every(picture) && pictures > 0;
}

export function unnamed(path: string, source: string): string[] {
  const tree = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: string[] = [];
  const visit = (node: ts.Node) => {
    if (ts.isJsxElement(node) && PRESSED.has(node.openingElement.tagName.getText())) {
      const props = node.openingElement.attributes.properties;
      const named = props.some((p) => ts.isJsxSpreadAttribute(p) || (ts.isJsxAttribute(p) && NAMES.has(p.name.getText())));
      if (!named && onlyPictures(node.children)) found.push(`${path}:${tree.getLineAndCharacterOfPosition(node.getStart()).line + 1}`);
    }
    ts.forEachChild(node, visit);
  };
  visit(tree);
  return found;
}

test("every button that is only a picture says what it does", () => {
  const all = ["app", "components"].flatMap((d) => files(join(WEB, d)));
  assert.ok(all.length > 300, "the scan has gone blind");
  const found = all.flatMap((f) => unnamed(relative(WEB, f), readFileSync(f, "utf8")));
  assert.deepEqual(found, [], `these are announced as "button" and nothing else; give each an aria-label:\n${found.join("\n")}`);
});

test("the reader knows a named button, a worded one and a bare one apart", () => {
  const of = (jsx: string) => unnamed("x.tsx", `const x = ${jsx};`).length;
  assert.equal(of("<button onClick={f}><Trash2 size={13} /></button>"), 1);
  assert.equal(of("<Button>{busy ? <Loader size={13} /> : <Trash2 size={13} />}</Button>"), 1);
  assert.equal(of('<button aria-label="Delete this entry"><Trash2 size={13} /></button>'), 0);
  assert.equal(of("<button><Trash2 size={13} /> Delete</button>"), 0);
  assert.equal(of("<button>{label}</button>"), 0);
  assert.equal(of("<button {...rest}><Trash2 size={13} /></button>"), 0);
});
