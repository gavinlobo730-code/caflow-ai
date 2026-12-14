"""The marketing site's COPY, as sentences — shared by the claims ledger's guard.

What the public site says is checked from here, on the Python side, because the
facts it is held to are the backend's (the Schedule III caption lesson: a guard
inside the thing it guards passes whenever the thing and its copy drift together).
`apps/marketing` has a runner of its own since 16-11-2026 and it cannot import the
backend; `_marketing_claims.py` says which guards live where and what neither sees.

WHAT COUNTS AS COPY. Every string literal and every run of JSX text in the site's
`.ts`/`.tsx` under `app/`, `components/` and `lib/`, comments blanked first (a
comment explaining why a claim was removed must not read as the claim), split
into sentences. A fragment of fewer than four words is not a sentence a visitor
would read as a claim and is dropped, and so is anything that is plainly a CSS
class list or an import.

TEXT ASSEMBLED AT RUN TIME IS READ JOINED as well as in fragments (POST-A-119). JSX
text broken by an expression (`Used by {n} firms`) and a `+` join of string literals
with values (`"Used by " + n + " firms"`) are each read once more as one sentence with
`…` where the value goes ("Used by … firms"), so a capability sentence written that way
reaches the claims ledger like any other. A template with a `${}` hole was always read
whole. A hole at either END is dropped, so a sentence that merely follows an expression
reads as it did. What it still cannot see: a sentence built in a function from pieces in
different places, and copy that lives in an image or a PDF, which is not text at all;
the ledger's own header asks for the sentence to be written out whole.
"""
from __future__ import annotations

import re
from pathlib import Path
from core.brand import as_read

MARKETING = Path(__file__).resolve().parents[2] / "marketing"
SOURCE_DIRS = ("app", "components", "lib")

# A single quote only OPENS a string where it is not part of a word: an apostrophe in
# "firm's" or "clients'" in JSX text is not a string delimiter.
_STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"|(?<!\w)\'((?:[^\'\\\n]|\\.)*)\'(?!\w)|`((?:[^`\\]|\\.)*)`')
# JSX text runs from a `>` to the next `<`, across lines (a paragraph is formatted onto its
# own line, so the character after the `>` is very often a newline), and holds a letter.
_JSX_TEXT = re.compile(r">([^<>{}]*[A-Za-z][^<>{}]*)<")
# An inline element does not end a sentence: `a <strong>never</strong> b` is one.
_INLINE_TAG = re.compile(r"</?(?:strong|b|em|i|span|a|code|u|mark|sup|sub|br)\b[^<>{}]*>")
_SPACE_EXPR = re.compile(r"\{\s*(?:\" \"|' '|`\s*`)\s*\}")
_ENTITIES = {"&apos;": "'", "&#39;": "'", "&amp;": "&", "&quot;": '"', "&nbsp;": " ",
             "&mdash;": "—", "&ndash;": "–", "&rsquo;": "'", "&lsquo;": "'"}


def sources() -> list[Path]:
    # A test file beside the code (`lib/demoRequestWait.test.ts`) is read by the marketing runner, never by a visitor.
    return sorted(p for d in SOURCE_DIRS for p in (MARKETING / d).rglob("*")
                  if p.suffix in (".tsx", ".ts") and p.is_file() and ".test." not in p.name)


def blank_comments(src: str) -> str:
    """Comment characters replaced with spaces (a `://` is not a comment)."""
    out = list(src)
    i, n = 0, len(src)
    block = line = False
    while i < n:
        if block:
            if src.startswith("*/", i):
                out[i] = out[i + 1] = " "
                i += 2
                block = False
                continue
            if src[i] != "\n":
                out[i] = " "
            i += 1
            continue
        if line:
            if src[i] == "\n":
                line = False
            else:
                out[i] = " "
            i += 1
            continue
        if src.startswith("//", i) and not (i and src[i - 1] == ":"):
            line = True
            out[i] = out[i + 1] = " "
            i += 2
            continue
        if src.startswith("/*", i):
            block = True
            out[i] = out[i + 1] = " "
            i += 2
            continue
        i += 1
    return "".join(out)


def normalise(text: str) -> str:
    for k, v in _ENTITIES.items():
        text = text.replace(k, v)
    text = text.replace("\\'", "'").replace('\\"', '"').replace("\\n", " ")
    return re.sub(r"\s+", " ", text).strip()


def _looks_like_copy(unit: str) -> bool:
    if not re.search(r"[A-Za-z]{3,} [A-Za-z]{3,}", unit):
        return False
    # a class list, an import, a CSS declaration, an inline image — not something a visitor reads
    return not re.search(
        r"className|=>|\bimport\b.*\bfrom\b|^\s*[#.\w-]+\s*:\s*[\w-]+;|data:image|<svg|\burl\(", unit)


# Where a run-time value goes in a sentence read joined.
HOLE = "…"
_BRACE = r"\{[^{}<>]*\}"
# JSX text with at least one `{expression}` in it, between a `>` and the next `<`.
_JSX_BROKEN = re.compile(r">((?:[^<>{}]|" + _BRACE + r")*" + _BRACE + r"(?:[^<>{}]|" + _BRACE + r")*)<")
_LITERAL = r'"(?:[^"\\\n]|\\.)*"|`(?:[^`\\$]|\\.)*`'
_OPERAND = r"(?:" + _LITERAL + r"|[A-Za-z_$][\w$.?]*(?:\([^()\n]*\))?)"
# A `+` chain with at least one string literal in it.
_CONCAT = re.compile(r"(?:" + _OPERAND + r"\s*\+\s*)+" + _OPERAND)


def _strip_end_holes(text: str) -> str:
    return re.sub(rf"^(?:\s*{HOLE}\s*)+|(?:\s*{HOLE}\s*)+$", "", text)


def _joined_units(src: str):
    """Sentences broken by a run-time value, read whole with HOLE where the value goes. `src` is already blanked."""
    for m in _JSX_BROKEN.finditer(src):
        outside = re.sub(_BRACE, " ", m.group(1))
        # Code between a `>` and a `<` (an arrow, a comparison, a generic) is not JSX text.
        if re.search(r"[;=()]", outside) or not re.search(r"[A-Za-z]", outside):
            continue
        yield _strip_end_holes(re.sub(_BRACE, f" {HOLE} ", m.group(1)))
    for m in _CONCAT.finditer(src):
        parts = re.split(r"\s*\+\s*", m.group(0))
        if not any(p[:1] in "\"`" for p in parts):
            continue
        yield _strip_end_holes("".join(p[1:-1] if p[:1] in "\"`" else f" {HOLE} " for p in parts))


def _units(src: str):
    src = _SPACE_EXPR.sub(" ", _INLINE_TAG.sub(" ", blank_comments(src)))
    for m in _STRING.finditer(src):
        yield next(g for g in m.groups() if g is not None)
    for m in _JSX_TEXT.finditer(src):
        yield m.group(1)
    yield from _joined_units(src)


# A full stop that ends an abbreviation does not end a sentence.
_ABBREVIATION = re.compile(r"\b(e\.g|i\.e|vs|etc|no|approx)\.$", re.I)


def sentences_of(text: str, min_words: int = 4):
    text = normalise(text)
    pieces: list[str] = []
    for part in re.split(r"(?<=[.!?])\s+", text):
        if pieces and _ABBREVIATION.search(pieces[-1]):
            pieces[-1] = f"{pieces[-1]} {part}"
        else:
            pieces.append(part)
    for s in pieces:
        if len(s.split()) >= min_words:
            yield s


def sentences_in_source(src: str, min_words: int = 4) -> set[str]:
    """The sentences ONE source file's text carries, by the rule `copy_sentences` applies to every file."""
    src = as_read(src)  # a page names the product through its brand constant; read it as a visitor does (POST-A-508)
    found: set[str] = set()
    for unit in _units(src):
        if _looks_like_copy(unit):
            found.update(sentences_of(unit, min_words))
    return found


def copy_sentences(min_words: int = 4) -> dict[str, set[str]]:
    """{sentence: {site-relative files it appears in}}.

    `min_words` is 4 for "a sentence a visitor reads as a claim". A feature BULLET
    ("Single sign-on (SSO)", "SLA & account manager") is two or three words and is
    exactly where a plan's promises live, so the claims ledger asks for 2 and lets
    its own vocabulary do the choosing."""
    found: dict[str, set[str]] = {}
    for path in sources():
        rel = path.relative_to(MARKETING).as_posix()
        for s in sentences_in_source(path.read_text(encoding="utf-8"), min_words):
            found.setdefault(s, set()).add(rel)
    return found


# ── a class list is told from prose by WHERE it sits, never by what it looks like ─────────────────────────────

# `className="…"`, `className={…}` and an object's `className: …`. The lookahead keeps a type annotation
# (`className?: string`, `className: string`) and a sentence that merely mentions the word out of it.
_CLASS_NAME = re.compile(r"\bclassName\s*[=:]\s*(?=[\"'`{])")


def _end_of_quoted(src: str, i: int) -> int:
    """Index just past the string that opens at `src[i]` (an unterminated one ends at its line)."""
    quote = src[i]
    i += 1
    while i < len(src):
        c = src[i]
        if c == "\\":
            i += 2
        elif c == quote:
            return i + 1
        elif c == "\n":
            return i
        else:
            i += 1
    return len(src)


def _end_of_template(src: str, i: int) -> int:
    """Index just past the template literal that opens at `src[i]`, `${…}` holes included."""
    i += 1
    while i < len(src):
        c = src[i]
        if c == "\\":
            i += 2
        elif c == "`":
            return i + 1
        elif src.startswith("${", i):
            i = _end_of_braces(src, i + 1)
        else:
            i += 1
    return len(src)


def _end_of_braces(src: str, i: int) -> int:
    """Index just past the `{…}` that opens at `src[i]`: a brace inside a string or a template is not counted."""
    depth = 0
    while i < len(src):
        c = src[i]
        if c in "\"'":
            i = _end_of_quoted(src, i)
            continue
        if c == "`":
            i = _end_of_template(src, i)
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(src)


def blank_class_names(src: str) -> str:
    """`src` with the value of every `className` attribute (and `className:` property) replaced by spaces.

    A Tailwind class list is a string literal and the extractor reads it as copy. Telling one from a sentence by its
    SHAPE (a word, a dash, a digit: `text-[15px]`, `gap-x-12`) drops a real sentence that happens to hold `tier-1`,
    `ap-south-1` or `aes-256`, and a guard that looks past such a sentence is blind exactly where a page about data is
    most likely to promise something. WHERE a string sits does not have that problem: the value of a `className` is
    styling whatever it says and a visitor never reads it, and a string anywhere else is read, whatever it looks like.
    Comments are blanked first, so a commented-out element is not scanned."""
    src = blank_comments(src)
    out = list(src)
    pos = 0
    for m in _CLASS_NAME.finditer(src):
        if m.start() < pos:
            continue
        start = m.end()
        opener = src[start]
        if opener in "\"'":
            end = _end_of_quoted(src, start)
        elif opener == "`":
            end = _end_of_template(src, start)
        else:
            end = _end_of_braces(src, start)
        for k in range(start, end):
            if out[k] != "\n":
                out[k] = " "
        pos = end
    return "".join(out)
