/**
 * EVERY PIECE OF WORDING A SCREEN CAN SHOW, FOUND IN THE SOURCE (POST-B-282, the owner, 30-11-2026: prepare only, translate nothing).
 *
 * `messagesOf` reads one file and gives each piece of wording as a whole sentence, with a named gap where the code puts a value in and a numbered tag where an element
 * stands inside it: `Take {name} off the group?`, `Read the <1>notice</1> first`. A translator can move a gap, which is the reason a sentence is never kept in pieces.
 * `withWords` writes the file again with other words in those places and changes nothing else, so a language is a file of answers and no screen is edited for it.
 *
 * WHAT COUNTS. Text between tags is wording. A string in the code is wording where it reads as words (two of them, or one in a place that is only ever read, such as a
 * `label`), unless it stands where a program reads it: a class, a column list, a comparison, a header. Those places are the lists below. What is left out is left out by
 * its place and not by its look, so a sentence can be missed only where one of the lists says so.
 */
import ts from "typescript";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

/** Attributes, properties and calls whose strings a program reads, not a person. */
const READ_BY_A_PROGRAM = {
  attribute: /class(name)?$|^(style|id|htmlFor|type|value|defaultValue|name|href|src|rel|target|accept|persistKey|templateFilename|color|fill|stroke|d|viewBox|xmlns|key|role|method|autoComplete|inputMode|pattern|step|min|max|form|scope|lang|dir|from|to|on|section|tab|currency|axis|size|tone|variant|data-(?!label)[\w-]*)$/i,
  property: /class(name)?$|^(cls|color|colour|bg|text(Class|Color)|badge|border|dot|surface|id|key|keywords|keys|value|values|type|kind|status|state|role|from|to|href|url|path|file|filename|re|method|headers|Authorization|"?Content-Type"?|Accept|apikey|Prefer|locale|timeZone|currency|variant|tone|size|account_type|entity_type|client_type|category|action|resource|permission|table|column|sort|order|event|mode|purpose|template_type)$/i,
  call: /^(cn|clsx|cva|twMerge|pageFrameClass|require|import|otpTrace|downloadFile|downloadCsv|RegExp|URL|URLSearchParams|Set|Map|Date|Intl|BroadcastChannel|request|fetch|useState|useRef|track|asset)$|\.(select|or|eq|neq|in|is|not|order|filter|like|ilike|match|contains|rpc|from|includes|startsWith|endsWith|indexOf|lastIndexOf|split|replace|replaceAll|test|exec|get|set|has|delete|append|open|error|warn|info|debug|log|getItem|setItem|removeItem|querySelector|querySelectorAll|getAttribute|setAttribute|addEventListener|removeEventListener|createElement|dispatchEvent|localeCompare|toLocaleString|toLocaleDateString|getContext|captureMessage|setTag|setExtra|postMessage|matchMedia|execCommand|download|padStart|padEnd|join|DateTimeFormat|NumberFormat|channel|refetch|closest|matches|classList|add|toggle|schema)$/,
};
/** Properties and attributes that hold one word as often as a sentence, and are only ever read by a person. */
const READ_BY_A_PERSON = /^(aria-?label|label|\w*Label|title|\w*Title|placeholder|\w*Placeholder|description|\w*Description|desc|hint|note|heading|\w*Heading|header|subtitle|sub|legend|caption|message|\w*Message|confirm|alt|link|noun|what|of|head|first|text|emptyText|data-label|moduleName|page|says|sentence|words|unit|short|long|plain|current|prior|sameAs|lead|cta|reason|tag|portal|heads?|columns|choices|does|steps|allLabel|saveLabel|savingLabel|actionLabel|body|intro|before|elsewhere|row|where|askedFrom)$/i;
/** The places whose string is a sentence even where the same word is stored somewhere: the label of a stored word is written beside it. */
const ONLY_EVER_READ = /^(aria-?label|label|\w*Label|title|\w*Title|placeholder|description|hint|header|heading|subtitle|message|confirm|alt|caption|legend|data-label)$/i;
/** Elements that stand inside a sentence. Any other element is a gap in it, and its own words are a message of their own. */
const IN_A_SENTENCE = new Set(["a", "abbr", "b", "br", "cite", "code", "em", "i", "kbd", "mark", "q", "s", "small", "span", "strong", "sub", "sup", "time", "u", "wbr", "Link"]);
/** A Tailwind class list is made of tokens like these, and a sentence is not. */
const CLASS_TOKEN = /^!?-?(?:[a-z]+(?:-[\w./%[\]()#,:]+)+|[a-z-]+:[^\s]+|flex|grid|block|inline|hidden|relative|absolute|fixed|sticky|truncate|italic|underline|uppercase|lowercase|capitalize|border|rounded|shadow|transition|container|static|table|contents|grow|shrink|animate|print|group|peer)$/;

const looksLikeClasses = (s: string) => { const t = s.trim().split(/\s+/); return t.filter((x) => CLASS_TOKEN.test(x)).length * 2 > t.length; };
/** A stored word, a path, an address, a column, an id: something written for a program whatever it stands beside. */
const writtenForAProgram = (s: string) => /^(?:[\w$]+(?:_[\w$]+)+|[a-z]+(?:[A-Z][a-z0-9]*)+|[./#?@&][\w./?=&{}#-]*|https?:\S+|[\w.-]+@[\w.-]+|\w+\/[\w.+/-]+|[\w-]+\.(?:csv|xlsx?|json|pdf|png|svg|tsx?|xml|zip|txt)|(?:\.\w+,?)+|\w+:\{\w+\}.*)$/.test(s.trim());
/** A piece of a script or of a document kept in a string. */
const isCode = (s: string) => /^\s*(?:<!DOCTYPE|<style|return ["'\d]|if \()|===|!==|=>|&&|\|\||\w\(\)|\{[^}]*:[^}]*;/.test(s);
const hasAWord = (s: string) => /[A-Za-z]{2}/.test(s.replace(/\{\w+\}|<\/?\d+\/?>/g, " "));
const hasTwoWords = (s: string) => { const t = s.replace(/\{\w+\}/g, " x ").replace(/<\/?\d+\/?>/g, " "); return (t.match(/[A-Za-z][A-Za-z'’&/-]*/g) ?? []).filter((w) => w.length > 1).length >= 1 && /[A-Za-z)][\s,.:;—–-]+[(“"]?[A-Za-z0-9₹§]/.test(t); };

/** One gap of a message: a value the code puts in (`source` is its own text), or an element with or without words inside it. */
interface Gap { name: string; start: number; end: number; open?: [number, number]; close?: [number, number] }
export interface Message {
  words: string;
  start: number; end: number;
  /** How it stands in the file, which is how other words for it are written back. */
  as: "tags" | "string" | "attribute";
  gaps: Gap[];
  /** White space outside the sentence that the page keeps. */
  before: string; after: string;
}

const unwrapped = (e: ts.Expression): ts.Expression => (ts.isParenthesizedExpression(e) || ts.isAsExpression(e) || ts.isNonNullExpression(e) || ts.isSatisfiesExpression(e) ? unwrapped(e.expression) : e);

/** What to call the value in a gap: the last name in it, or the ending it adds (`{n} item{s}`), or nothing, and then it has a number. */
function nameOf(expr: ts.Expression): string | null {
  const e = unwrapped(expr);
  if (ts.isIdentifier(e)) return e.text;
  if (ts.isPropertyAccessExpression(e)) return e.name.text;
  if (ts.isCallExpression(e)) return e.arguments.length > 0 && !ts.isStringLiteralLike(e.arguments[0]) ? nameOf(e.arguments[0]) : ts.isPropertyAccessExpression(e.expression) ? nameOf(e.expression.expression) : null;
  if (ts.isBinaryExpression(e) && [ts.SyntaxKind.QuestionQuestionToken, ts.SyntaxKind.BarBarToken].includes(e.operatorToken.kind)) return nameOf(e.left);
  return ending(e);
}
/** The ending or the small word a number decides, `n === 1 ? "" : "s"` or `n === 1 ? "is" : "are"`. It is a gap of the sentence and never wording of its own: a language
 *  that needs none leaves the gap out. */
function ending(expr: ts.Node): string | null {
  if (!ts.isConditionalExpression(expr)) return null;
  const [a, b] = [unwrapped(expr.whenTrue), unwrapped(expr.whenFalse)];
  if (!ts.isStringLiteralLike(a) || !ts.isStringLiteralLike(b) || (a.text + b.text).length > 5) return null;
  return [b.text, a.text].find((x) => /^[a-z]{1,3}$/.test(x)) ?? null;
}

/** The text of a `JsxText` as the page shows it: each line trimmed at a line break, empty lines dropped, the rest joined with a space. */
function shown(raw: string): string {
  const lines = raw.split(/\r\n|\n|\r/);
  const kept = lines.map((l, i) => (i > 0 ? l.replace(/^[ \t]+/, "") : l)).map((l, i) => (i < lines.length - 1 ? l.replace(/[ \t]+$/, "") : l)).filter((l) => l !== "");
  return decoded(kept.join(" "));
}
const ENTITIES: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", rsquo: "’", lsquo: "‘", ldquo: "“", rdquo: "”", mdash: "—", ndash: "–", hellip: "…", middot: "·", rarr: "→", larr: "←", times: "×", sect: "§", bull: "•", copy: "©", le: "≤", ge: "≥", rsaquo: "›", check: "✓", deg: "°", minus: "−", darr: "↓", uarr: "↑", frac12: "½", rupee: "₹" };
const decoded = (s: string) => s.replace(/&(?:#(\d+)|#x([0-9a-f]+)|(\w+));/gi, (all, dec, hex, word) => (dec ? String.fromCodePoint(Number(dec)) : hex ? String.fromCodePoint(parseInt(hex, 16)) : ENTITIES[word] ?? all));

/** The gaps of one message, each with a name of its own. */
class Gaps {
  list: Gap[] = [];
  private seen = new Map<string, number>();
  private tags = 0;
  value(node: ts.Expression): string {
    const base = nameOf(node) ?? String(this.list.length + 1);
    const n = (this.seen.get(base) ?? 0) + 1;
    this.seen.set(base, n);
    const name = n === 1 ? base : `${base}${/\d$/.test(base) ? "_" : ""}${n}`;
    this.list.push({ name, start: node.getStart(), end: node.end });
    return `{${name}}`;
  }
  element(node: ts.JsxChild & ts.Node, inside: (() => string) | null): string {
    const name = String(++this.tags);
    const gap: Gap = { name, start: node.getStart(), end: node.end };
    this.list.push(gap);
    if (!inside) return `<${name}/>`;
    const e = node as ts.JsxElement;
    gap.open = [e.openingElement.getStart(), e.openingElement.end]; gap.close = [e.closingElement.getStart(), e.closingElement.end];
    return `<${name}>${inside()}</${name}>`;
  }
}

const tagOf = (n: ts.JsxElement | ts.JsxSelfClosingElement, sf: ts.SourceFile) => (ts.isJsxElement(n) ? n.openingElement : n).tagName.getText(sf);
/** A `{…}` between tags that is only a string of its own: `{" "}`, `{"Yes"}`. */
const plainInside = (c: ts.JsxChild): string | null => (ts.isJsxExpression(c) && c.expression && ts.isStringLiteralLike(c.expression) ? c.expression.text : null);
const isComment = (c: ts.JsxChild) => ts.isJsxExpression(c) && !c.expression;

/** An icon, a spinner or any other thing drawn that says nothing in the sentence beside it. */
const drawn = (c: ts.JsxChild): boolean => {
  if (ts.isJsxText(c)) return !/\S/.test(c.text);
  if (plainInside(c) !== null) return !/\S/.test(plainInside(c)!);
  if (!ts.isJsxExpression(c)) return !ts.isJsxElement(c) || !c.children.some((x) => (ts.isJsxText(x) && hasAWord(shown(x.text))) || (ts.isJsxExpression(x) && x.expression !== undefined));
  let has = false;
  const look = (x: ts.Node): void => { if (ts.isJsxElement(x) || ts.isJsxSelfClosingElement(x) || ts.isJsxFragment(x)) has = true; else ts.forEachChild(x, look); };
  if (c.expression) look(c.expression);
  return !c.expression || has;
};
/** The first and the last child of a sentence, past what is only drawn before and after it. */
function ends(children: readonly ts.JsxChild[]): [number, number] {
  let a = 0; let b = children.length - 1;
  while (a < b && drawn(children[a])) a++;
  while (b > a && drawn(children[b])) b--;
  return [a, b];
}

/** The words between two tags, or null where there are none of its own there. */
function between(children: readonly ts.JsxChild[], sf: ts.SourceFile, gaps: Gaps): string {
  return children.map((c) => {
    if (ts.isJsxText(c)) return shown(c.text);
    const plain = plainInside(c);
    if (plain !== null) return plain;
    if (ts.isJsxExpression(c)) return c.expression ? gaps.value(c.expression) : "";
    const inline = ts.isJsxElement(c) && IN_A_SENTENCE.has(tagOf(c, sf)) && c.children.some((x) => ts.isJsxText(x) ? hasAWord(shown(x.text)) : hasAWord(plainInside(x) ?? ""));
    return gaps.element(c, inline ? () => between((c as ts.JsxElement).children, sf, gaps) : null);
  }).join("");
}

/** A string, a template or a sum of them, as one message. Null where the expression is something else. */
function spoken(e: ts.Expression, gaps: Gaps): string | null {
  if (ts.isStringLiteralLike(e)) return e.text;
  if (ts.isTemplateExpression(e)) return e.head.text + e.templateSpans.map((s) => gaps.value(s.expression) + s.literal.text).join("");
  if (ts.isParenthesizedExpression(e)) return spoken(e.expression, gaps);
  if (ts.isBinaryExpression(e) && e.operatorToken.kind === ts.SyntaxKind.PlusToken && someString(e)) {
    const side = (x: ts.Expression) => spoken(x, gaps) ?? gaps.value(x);
    return side(e.left) + side(e.right);
  }
  return null;
}
const someString = (e: ts.Expression): boolean => { const x = unwrapped(e); return ts.isStringLiteralLike(x) || ts.isTemplateExpression(x) || (ts.isBinaryExpression(x) && x.operatorToken.kind === ts.SyntaxKind.PlusToken && (someString(x.left) || someString(x.right))); };

const COMPARES = new Set([ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken, ts.SyntaxKind.InKeyword]);

/** Where a string stands: read by a person whatever it says, read by a program, or neither for certain. */
function placeOf(node: ts.Node, sf: ts.SourceFile, stored: ReadonlySet<string>): "person" | "program" | "either" {
  /** A stored word is a program's wherever it does not stand as the words for one. */
  const isStored = ts.isStringLiteralLike(node) && stored.has(node.text);
  const list = listOf(node);
  if (list !== null && !isStored) return stored.has(`[${list}]`) ? "program" : /day|month|head|title|label|column/i.test(list) ? "person" : "either";
  let from = node; let at = node.parent;
  for (;;) {
    if (ts.isParenthesizedExpression(at) || ts.isAsExpression(at) || ts.isNonNullExpression(at) || ts.isSatisfiesExpression(at) || ts.isArrayLiteralExpression(at) || ts.isSpreadElement(at)) { /* through */ }
    else if (ts.isConditionalExpression(at)) { if (at.condition === from) return "program"; }
    else if (ts.isBinaryExpression(at)) { if (COMPARES.has(at.operatorToken.kind)) return "program"; }
    else if (ts.isTemplateSpan(at) || ts.isTemplateExpression(at)) { /* a piece inside a longer sentence stands where that sentence does */ }
    else if (ts.isJsxExpression(at)) { if (ts.isJsxElement(at.parent) || ts.isJsxFragment(at.parent)) return "person"; }
    else break;
    from = at; at = at.parent;
  }
  if (ts.isJsxAttribute(at)) { const n = at.name.getText(sf); if (isStored && !ONLY_EVER_READ.test(n)) return "program"; return READ_BY_A_PERSON.test(n) ? "person" : READ_BY_A_PROGRAM.attribute.test(n) ? "program" : "either"; }
  if (ts.isPropertyAssignment(at)) {
    if (at.name === from) return "program";
    const n = at.name.getText(sf); const own = n.replace(/^["']|["']$/g, "");
    if (isStored && !ONLY_EVER_READ.test(own) && !labelled(at)) return "program";
    return READ_BY_A_PERSON.test(own) ? "person" : READ_BY_A_PROGRAM.property.test(own) ? "program" : labelled(at) ? "person" : "either";
  }
  if (isStored) return "program";
  if (ts.isCallExpression(at) || ts.isNewExpression(at)) {
    if (at.expression === from) return "program";
    const n = ts.isPropertyAccessExpression(at.expression) ? `.${at.expression.name.text}` : at.expression.getText(sf);
    return READ_BY_A_PROGRAM.call.test(n) ? "program" : "either";
  }
  if (ts.isCaseClause(at) || ts.isElementAccessExpression(at) || ts.isExpressionStatement(at) || ts.isTaggedTemplateExpression(at) || ts.isLiteralTypeNode(at) || ts.isImportDeclaration(at) || ts.isExternalModuleReference(at) || ts.isEnumMember(at) || ts.isPropertyDeclaration(at)) return "program";
  if (ts.isVariableDeclaration(at) && /class|cls|key|path|url|route|style|columns|select/i.test(at.name.getText(sf)) && !/heading|label|title/i.test(at.name.getText(sf))) return "program";
  return "either";
}
/** The name of the list a string is an entry of: `const STATES = ["Assam", …]`. */
function listOf(node: ts.Node): string | null {
  if (!ts.isArrayLiteralExpression(node.parent)) return null;
  let at = node.parent.parent;
  while (ts.isAsExpression(at) || ts.isSatisfiesExpression(at) || ts.isConditionalExpression(at) || ts.isParenthesizedExpression(at)) at = at.parent;
  return ts.isVariableDeclaration(at) && ts.isIdentifier(at.name) && ts.isArrayLiteralExpression(at.initializer ?? at) ? at.name.text : null;
}
/** A value of a table kept to turn a stored word into words: `STATUS_LABELS = { paid: "Paid" }`. */
function labelled(p: ts.PropertyAssignment): boolean {
  if (ts.isArrayLiteralExpression(unwrapped(p.initializer))) return false;
  let at: ts.Node = p.parent;
  while (ts.isObjectLiteralExpression(at) || ts.isPropertyAssignment(at) || ts.isAsExpression(at) || ts.isSatisfiesExpression(at)) at = at.parent;
  return ts.isVariableDeclaration(at) && /label|title|name|word|says|heading|caption|text|copy/i.test(at.name.getText());
}

const trimmed = (s: string) => { const [, before, words, after] = /^(\s*)([\s\S]*?)(\s*)$/.exec(s)!; return { before, words, after }; };

const parsed = (file: string, text: string) => ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);

/** The list whose entries are what a choice stores and not only what it shows: `STATES.map((s) => <option value={s}>{s}</option>)`. */
function chosenFrom(n: ts.Node): string | null {
  if (!ts.isCallExpression(n) || !ts.isPropertyAccessExpression(n.expression) || n.expression.name.text !== "map") return null;
  const [each] = n.arguments; const list = n.expression.expression;
  if (!each || !ts.isArrowFunction(each) || !each.parameters[0] || !ts.isIdentifier(each.parameters[0].name) || !ts.isIdentifier(list)) return null;
  const entry = each.parameters[0].name.text; let is = false;
  const look = (x: ts.Node): void => {
    const own = ts.isJsxAttribute(x) && x.initializer && ts.isJsxExpression(x.initializer) ? x.initializer.expression
      : ts.isPropertyAssignment(x) && /^(value|id)$/.test(x.name.getText()) ? x.initializer : ts.isArrowFunction(x) && x !== each ? x.body : undefined;
    if (own && ts.isJsxAttribute(x) && x.name.getText() === "value" && ts.isIdentifier(own) && own.text === entry) is = true;
    if (own && ts.isPropertyAssignment(x) && ts.isIdentifier(own) && own.text === entry) is = true;
    if (own && ts.isArrowFunction(x) && ts.isCallExpression(own) && own.arguments.some((a) => ts.isIdentifier(a) && a.text === entry)) is = true;
    ts.forEachChild(x, look);
  };
  look(each.body);
  return is ? list.text : null;
}

/** The words the code stores and compares: a member of a type (`"Filed" | "Overdue"`) or of a list kept as one (`["Advance Tax", "ITR Status"] as const`). */
function storedWords(sf: ts.SourceFile, compared: boolean): string[] {
  const out: string[] = [];
  const look = (n: ts.Node, typed: boolean): void => {
    const here = typed || ts.isTypeNode(n) || (ts.isAsExpression(n) && n.type.getText(sf) === "const");
    const chosen = chosenFrom(n);
    if (chosen) out.push(`[${chosen}]`);
    if (ts.isStringLiteralLike(n) && (here || (compared && ((ts.isBinaryExpression(n.parent) && COMPARES.has(n.parent.operatorToken.kind)) || ts.isCaseClause(n.parent))))) out.push(n.text);
    ts.forEachChild(n, (c) => look(c, here && !ts.isFunctionLike(n)));
  };
  look(sf, false);
  return out;
}
/** The words stored anywhere in the product, for `messagesOf` to know one by. */
export const storedIn = (files: Iterable<[string, string]>): Set<string> => new Set([...files].flatMap(([file, text]) => storedWords(parsed(file, text), false)));

/** Every piece of wording in one file, in the order it stands there. `stored` is what `storedIn` found in the whole product. */
export function messagesOf(file: string, text: string, stored: ReadonlySet<string> = new Set()): Message[] {
  const sf = parsed(file, text);
  const kept = new Set([...stored, ...storedWords(sf, true)]);
  const found: Message[] = [];
  const inATag = new Set<ts.Node>();
  const keep = (m: Omit<Message, "before" | "after" | "words">, said: string) => { const t = trimmed(said); found.push({ ...m, ...t }); };
  const words = (n: ts.Node): void => {
    if (ts.isImportDeclaration(n) || ts.isExportDeclaration(n) || ts.isTypeNode(n) || ts.isInterfaceDeclaration(n) || ts.isTypeAliasDeclaration(n) || ending(n) !== null) return;
    if ((ts.isJsxElement(n) || ts.isJsxFragment(n)) && !inATag.has(n)) {
      const own = n.children.filter((c) => !isComment(c));
      const speaks = own.some((c) => ts.isJsxText(c) && hasAWord(shown(c.text)) || hasAWord(plainInside(c) ?? "") && !writtenForAProgram(plainInside(c) ?? ""));
      if (speaks) {
        const [first, last] = ends(n.children);
        const gaps = new Gaps();
        const said = between(n.children.slice(first, last + 1), sf, gaps);
        for (const g of gaps.list) if (g.open) n.forEachChild(function mark(c: ts.Node): void { if (c.getStart(sf) === g.start && c.end === g.end) inATag.add(c); else c.forEachChild(mark); });
        keep({ start: n.children[first].getFullStart(), end: n.children[last].end, as: "tags", gaps: gaps.list }, said);
      }
    } else if (ts.isExpression(n) && (ts.isStringLiteralLike(n) || ts.isTemplateExpression(n) || (ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.PlusToken && someString(n)))) {
      const place = ts.isJsxExpression(n.parent) && plainInside(n.parent) !== null && !ts.isJsxAttribute(n.parent.parent) ? "program" : placeOf(n, sf, kept);   // `{"Yes"}` was said with the words round it
      const gaps = new Gaps();
      const said = place === "program" ? null : spoken(n, gaps);
      const plain = said?.replace(/\{\w+\}/g, "") ?? "";
      if (said !== null && !looksLikeClasses(plain) && !isCode(plain) && !writtenForAProgram(said) && (place === "person" ? hasAWord(said) : hasTwoWords(said)))
        keep({ start: n.getStart(sf), end: n.end, as: ts.isJsxAttribute(n.parent) ? "attribute" : "string", gaps: gaps.list }, said);
      if (ts.isStringLiteralLike(n)) return;
      if (ts.isBinaryExpression(n)) { pieces(n); return; }
    }
    ts.forEachChild(n, words);
  };
  /** The sides of a sum already said as one message: only what stands in its gaps is looked into. */
  const pieces = (n: ts.Expression): void => {
    const e = ts.isParenthesizedExpression(n) ? n.expression : n;
    if (ts.isBinaryExpression(e) && e.operatorToken.kind === ts.SyntaxKind.PlusToken && someString(e)) { pieces(e.left); pieces(e.right); }
    else if (ts.isTemplateExpression(e)) e.templateSpans.forEach((s) => words(s.expression));
    else if (!ts.isStringLiteralLike(e)) words(e);
  };
  words(sf);
  return found.sort((a, b) => a.start - b.start || b.end - a.end);
}

/** `file` written with other words: `say` gives them, or null to leave a message as it stands. Everything that is not wording is kept to the letter. */
export function withWords(file: string, text: string, say: (words: string) => string | null, stored: ReadonlySet<string> = new Set()): string {
  const all = messagesOf(file, text, stored);
  const write = (start: number, end: number, skip: Message | null): string => {
    let out = ""; let at = start;
    for (const m of all) {
      if (m === skip || m.start < at || m.end > end) continue;
      if (m.start === start && m.end === end && skip && skip.start === start && skip.end === end) continue;
      const said = say(m.words);
      out += text.slice(at, m.start);
      out += said === null ? inner(m) : spokenIn(m, said);
      at = m.end;
    }
    return out + text.slice(at, end);
  };
  /** A message left as it stands, with what is inside its gaps written again. */
  const inner = (m: Message): string => {
    let out = ""; let at = m.start;
    for (const g of [...m.gaps].filter((x) => !x.open).sort((a, b) => a.start - b.start)) { if (g.start < at) continue; out += text.slice(at, g.start) + write(g.start, g.end, m); at = g.end; }
    return out + text.slice(at, m.end);
  };
  const spokenIn = (m: Message, said: string): string => {
    const gap = (name: string, element: boolean) => { const g = m.gaps.find((x) => x.name === name && element === isElement(x)); if (!g) throw new Error(`${file}: "${said}" has a gap <${name}> that "${m.words}" does not`); return g; };
    const isElement = (g: Gap) => text[g.start] === "<" && m.as === "tags";
    if (m.as === "tags") {
      const piece = (s: string): string => {
        let out = ""; let rest = s;
        for (;;) {
          const hit = /\{(\w+)\}|<(\d+)\/>|<(\d+)>/.exec(rest);
          if (!hit) return out + literal(rest);
          out += literal(rest.slice(0, hit.index)); rest = rest.slice(hit.index + hit[0].length);
          if (hit[1]) { const g = gap(hit[1], false); out += `{${write(g.start, g.end, m)}}`; }
          else if (hit[2]) { const g = gap(hit[2], true); out += write(g.start, g.end, m); }
          else {
            const g = gap(hit[3], true); const close = `</${hit[3]}>`; const upTo = rest.indexOf(close);
            if (upTo < 0 || !g.open || !g.close) throw new Error(`${file}: "${said}" does not close <${hit[3]}>`);
            out += write(g.open[0], g.open[1], m) + piece(rest.slice(0, upTo)) + text.slice(...g.close); rest = rest.slice(upTo + close.length);
          }
        }
      };
      const literal = (s: string) => (s === "" ? "" : `{${JSON.stringify(s)}}`);
      return literal(m.before) + piece(said) + literal(m.after);
    }
    const whole = m.before + said + m.after;
    if (m.gaps.length === 0) return m.as === "attribute" ? `{${JSON.stringify(whole)}}` : JSON.stringify(whole);
    const parts = whole.split(/(\{\w+\})/).map((p) => { const name = /^\{(\w+)\}$/.exec(p)?.[1]; if (!name) return p.replace(/[\\`]|\$\{/g, (c) => `\\${c}`); const g = gap(name, false); return `\${${write(g.start, g.end, m)}}`; });
    return `\`${parts.join("")}\``;
  };
  return write(0, text.length, null);
}

/** The files a screen is made of. */
export function screenFiles(web: string): string[] {
  const inside = (dir: string): string[] => readdirSync(join(web, dir), { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? inside(`${dir}/${e.name}`) : /\.tsx?$/.test(e.name) && !/\.test\.tsx?$|\.d\.ts$/.test(e.name) ? [`${dir}/${e.name}`] : []);
  return ["app", "components", "lib"].flatMap(inside).sort();
}

/** The catalogue: every message once, with the files it stands in. */
export function catalogue(web: string): Map<string, string[]> {
  const out = new Map<string, string[]>();
  const files = screenFiles(web).map((file): [string, string] => [file, readFileSync(join(web, file), "utf8")]);
  const stored = storedIn(files);
  for (const [file, text] of files) for (const m of messagesOf(file, text, stored)) {
    const where = out.get(m.words) ?? [];
    if (where[where.length - 1] !== file) where.push(file);
    out.set(m.words, where);
  }
  return new Map([...out].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
}
