"""
A stored statutory text cut into passages that can be quoted (POST-C-025).

A PASSAGE IS THE DOCUMENT'S OWN WORDS, in its own order, with only the page taken off: running heads, page numbers, a watermark's stray letters, the margin's section headings (which are kept as the
heading) and the line breaks of the page. Nothing is corrected, nothing is summarised, and nothing somebody here wrote at the top of a stored file is ever part of one.

WHERE IT IS FROM travels with it: the section, rule or paragraph it starts in and that provision's own heading. A number is read as a section only where it follows on from the last one, so a row of a
table numbered 3 inside section 44 is not section 3. A text with no numbered provisions is cut at its paragraphs and says no number.

A TABLE KEEPS ITS LINES, because a rate moved out of its column is a wrong rate.

Pure: text in, passages out.
"""
from __future__ import annotations

import re
import statistics
from bisect import bisect_left
from dataclasses import dataclass, replace
from typing import Callable, Optional

#: About what one screen of a quotation holds; a passage ends at a paragraph, so it runs a little over or under.
TARGET_CHARS = 1300
LEAST_CHARS = 60

#: What the numbered provisions of a text are called, by the kind the catalogue gives it.
CALLED = {"Act": "Section", "Rules": "Rule", "Accounting standard": "Paragraph", "Circular": "Paragraph", "Order": "Paragraph", "Notification": "Paragraph", "Treaty": "Article"}

_WRITTEN_HERE = re.compile(r"Claude|by the owner|^\s*SOURCE\b|^\s*Source:|SHA-?256|dc\.identifier|markup removed|Item handles|^\s*EXTRACT:|pdftotext|^\s*NOTE:|India Code('s| item|, item)|as the portal|as the page shows it")
_RULED_OFF = re.compile(r"^\s*(={3,}.*|-{10,}|_{4,}|\*{3,})\s*$")
_NUMBERED = re.compile(r"^\s*(?:\d{0,3}\s?\[\s?)?\*{0,3}\s*(?:(?:Section|SECTION|Rule|RULE|Article|ARTICLE)\s+)?(\d{1,3})(?:\s?-?([A-Z]{1,5}))?(?:\s?[.:]\s*|\s+(?=\(1\)\s))(?=\S)(.*)$")
_FOOTNOTE = re.compile(r"^\s*(?:\d{1,3}|\*)[.)]?\s*(?:Subs?\.|Substituted|Ins\.|Inserted|Omitted?\.?|Omitt\.|Added|Amended|Renumbered|The (?:words?|brackets|figures?|proviso|letters?)\b.{0,80}(?:omitted|ins\.|subs\.|inserted|substituted)|Cls?\. |Certain words|Prior to its|(?:Section|Rule)s? [\dA-Z() -]{1,14}(?:renumbered|re-numbered|omitted|inserted|substituted))")
_MARGIN_THEN_NUMBER = re.compile(r"^\s?(\S.{2,30}?|[A-Z][^.\d]{3,70}\.)\s{2,}(\d{1,3}[A-Z]{0,3}\.\s.*)$")
_ARTICLE = re.compile(r"^\s*ARTICLE\s+(\d{1,2})([A-Z]?)\s*$")
_BODY_STARTS = re.compile(r"^(?:\d*\s?\[)?\s*(?:\(1\)|\(a\)|[A-Z“\"‘'\[*])")
_SCHEDULE = re.compile(
    r"^\W*(?:\d?\[)?\W*((?:(?:THE|NEW|OLD) )?(?:[A-Z]+ )?SCHEDULE(?:[ –-]*[IVXL]+)?|(?:(?:NEW|OLD) )?APPENDIX(?:[ –-]*(?:[IVXL]+[A-Z]?|[A-D]))?|ANNEXURE(?:[ –-]*[A-Z\d]{1,3})?"
    r"|FORM(?:[ –-]*(?:NO\. ?|GST[ -])?[A-Z\d]{1,5}(?: ?[–-] ?[A-Z\d]{1,4})?)?)\s*\]?\s?\.?\s*$")
#: The same in small letters is as often the end of a sentence, so it must stand between blank lines.
_SCHEDULE_IN_SMALL = re.compile(r"^\s*((?:Appendix|Annexure)[ –-]*(?:[IVXL]+[A-Z]?|[A-D])|Form[ –-]*(?:\d{1,3}[A-Z]{0,2}|[IVXL]+(?:[ –-]*[A-Z])?))\s*$")
_NEW_PARAGRAPH = re.compile(r"^\s*(?:[“\"‘]?\((?:\d{1,2}|[a-zA-Z]{1,4}|[ivxlc]{1,5})\)|Provided|Explanation|PROVIDED|EXPLANATION|Note|Q\.? ?\d|Ans|\d{1,2}\.\d|[•])")
_ENGLISH = {"the", "of", "and", "to", "in", "or", "for", "be", "shall", "any", "by", "such", "as", "is", "a", "on", "under", "section", "that", "with", "not", "from", "which", "may"}


#: "92. Annual return.—(1) Every company": the heading ends at a full stop and a dash. "In this Act, unless the context otherwise requires,—" is the section itself.
_RUN_IN = re.compile(r"^(\W{0,3}[A-Z][^—–−]{3,300}?)\s*(?:\.\s*[—–−-]{1,3}|[—–−-]{1,2}\s*(?=\(1\)))\s*(.*)$")


@dataclass(frozen=True)
class Passage:
    where: str
    heading: str
    text: str
    table: bool = False


# ── the page taken off the words ─────────────────────────────────────────────

def without_what_was_written_here(lines: list[str]) -> list[str]:
    """The text from below the note a stored file opens with, and with no line of ours further down."""
    last = max((i for i, line in enumerate(lines[:30]) if _WRITTEN_HERE.search(line)), default=-1)
    return [line for line in lines[last + 1:] if not _RULED_OFF.match(line) and not _WRITTEN_HERE.search(line)]


def _ends_of(page: list[str]) -> set[int]:
    """Where a running head or a page number can stand: the first lines of a page and the last."""
    held = [i for i, line in enumerate(page) if line.strip()]
    return {*held[:5], *held[-3:]}


def _head_of(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(line.split()))


def _running_heads(pages: list[list[str]]) -> set[str]:
    seen: dict[str, int] = {}
    for page in pages:
        for i in _ends_of(page):
            key = _head_of(page[i])
            if 3 < len(key) < 140 and not _NEW_PARAGRAPH.match(page[i]):
                seen[key] = seen.get(key, 0) + 1
    return {k for k, n in seen.items() if n >= 4}


def _is_another_script(line: str) -> bool:
    """A line of the Gazette's Hindi, in its own letters or in the font that borrows the English ones."""
    letters = [c for c in line if c.isalpha()]
    if not letters:
        return False
    if sum(1 for c in letters if not c.isascii()) > 0.2 * len(letters):
        return True
    words = re.findall(r"[A-Za-z]+", line.lower())
    return len(words) >= 5 and not any(w in _ENGLISH for w in words) and len(re.findall(r"[]{}~@+¼½;\\]", line)) >= 2


def _the_text_of(page: list[str], heads: set[str]) -> list[str]:
    """The page without its running heads, its number, its watermark's stray letters, the lines in another script and the notes on amendments at its foot."""
    ends = _ends_of(page)
    kept = []
    for i, line in enumerate(page):
        said = " ".join(line.split())
        stray = said and len(said) <= 3 and not re.search(r"\d\.", said) and not said.startswith("(")
        number = re.fullmatch(r"(Page )?\d{1,4}( of \d+)?", said)
        if stray or number or (i in ends and _head_of(line) in heads) or _is_another_script(line):
            continue
        kept.append(line)
    return _without_notes_on_amendments(kept)


def _without_notes_on_amendments(page: list[str]) -> list[str]:
    """The notes that say which Act changed a word: at the foot of a page, or under a rule with the next rule below them. A note runs on to a blank line, the next provision or a new paragraph."""
    out: list[str] = []
    in_a_note = False
    for i, line in enumerate(page):
        starts = bool(_NUMBERED.match(line) or _NEW_PARAGRAPH.match(line))
        if _FOOTNOTE.match(line):
            in_a_note = True
        if _SETS_OUT_THE_OLD.search(" ".join(page[i:i + 4] if in_a_note else page[i:i + 1])):
            return out
        if not _FOOTNOTE.match(line) and in_a_note and (starts or not line.strip()):
            in_a_note = False
        if not in_a_note:
            out.append(line)
    return out


# ── the notes on amendments ──────────────────────────────────────────────────
#
# A consolidated print says under a rule which Act changed it, and often sets out in full WHAT THE RULE USED TO SAY. Read as the rule, that is law which is no longer in force under the name of law which
# is, so where a note is known to run on it is taken off to where it ends. Each publisher ends one differently.

_NOTE = re.compile(r"^\s*(?:\d{1,3}[a-z]?|\*{1,3})\s?[.)]?\s*(?:\[?(?:Subs?|Substituted|Ins|Inserted|Omitted?|Omitt|Added|Amended|Renumbered|Restored)\b|(?:The|Words?|Clauses?|Sub-(?:rules?|sections?|clauses?)|Provisos?|Explanation|Rules?|Sections?|Item|Figures?)\b.{0,90}\b(?:sub\.|ins\.|omitt?\.|(?:substituted|inserted|omitted)\b))")
_ITS_OWN_PROVISION = re.compile(r"^\W*(?:\d{0,3}\s?\[)?\W*(?:Rule|Section)\s+(\d{1,3})\s?([A-Z]{0,3})\s?\.")


_SETS_OUT_THE_OLD = re.compile(r"(?<!be )\b(?:read|stood) as (?:under|follows)|(?:[Pp]rior to|[Bb]efore) (?:(?:its|their|the|such|this) )?(?:omission|substitution),? .{0,200}?\bread as\b", re.S)


#: What is left of such a note where the page was too broken to know its beginning: the passage it stands in is not kept.
_A_PIECE_OF_THE_OLD = re.compile(r"\b(?:Rule|Section) \d{1,3}[A-Z]*, before (?:its )?(?:substitution|omission) by|\b\d{1,3} ?\. ?(?:Omitted|Substituted)\b.{0,160}\bfor\s*[\"“]", re.S)


def _without_the_notes(pages: list[list[str]], text: str) -> list[list[str]]:
    """The pages without their notes on amendments, for the two publishers whose notes run on; the others' are taken off a page at a time below."""
    if text.count("Income Tax Department") > 20:
        return _until(pages, lambda line, _held: bool(_NOTE.match(line)), lambda line, _held: line.strip() == "Income Tax Department")
    if "Last Updated:" in text[:3000] and len(re.findall(r"vide Notification No\.", text)) > 20:
        return _until(pages, lambda line, _held: bool(_NOTE.match(line)), _a_later_one)
    return pages


def _until(pages: list[list[str]], begins: Callable[[str, tuple[int, str]], bool], ends: Callable[[str, tuple[int, str]], bool]) -> list[list[str]]:
    out, in_a_note, at = [], False, (0, "")
    for page in pages:
        kept = []
        for line in page:
            if in_a_note and ends(line, at):
                in_a_note = False
            elif not in_a_note and begins(line, at):
                in_a_note = True
            m = _ITS_OWN_PROVISION.match(line)
            if m and not in_a_note:
                at = _key(m.group(1), m.group(2))
            if not in_a_note:
                kept.append(line)
        out.append(kept)
    return out


def _a_later_one(line: str, at: tuple[int, str]) -> bool:
    """The next rule or a schedule, and not the old wording of this one, which is printed with its number and most often in quotation marks."""
    if _SCHEDULE.match(line) and "SCHEDULE" in line:
        return True
    m = _ITS_OWN_PROVISION.match(line)
    return m is not None and not line.lstrip(" *[0123456789").startswith(('"', "“")) and at < _key(m.group(1), m.group(2)) and int(m.group(1)) <= at[0] + 12


def _off_the_margin(page: list[str]) -> list[tuple[str, str]]:
    """[(the line's own words, what stood in the margin beside it)] for a Gazette page, whose section headings are printed outside the text, on the right of one page and the left of the next."""
    prose = [line.rstrip() for line in page if len(line.strip()) > 55 and not re.search(r"\S\s{3,}\S", line)]
    indents = sorted(len(line) - len(line.lstrip()) for line in prose)
    indent = indents[len(indents) // 5] if indents else 0
    # A table's last column stands inside the text's own width and the margin does not.
    edge = int(statistics.median(len(line) for line in prose)) if prose else 10_000
    out = []
    for line in page:
        right = re.match(r"^(.*?\S)\s{4,}(\S.{0,27})$", line)
        alone = re.match(r"^\s{70,}(\S.{0,27})$", line)
        numbered = _MARGIN_THEN_NUMBER.match(line)
        left = re.match(r"^(\S.{0,24}?)\s{2,}(\S.*)$", line) if indent >= 12 else None
        if numbered:
            out.append((" " * numbered.start(2) + numbered.group(2), numbered.group(1)))
        elif alone and alone.start(1) >= edge - 2:
            out.append(("", alone.group(1).strip()))
        elif right and right.start(2) >= edge - 2:
            out.append((right.group(1), right.group(2).strip()))
        elif left and left.start(2) >= indent - 5:
            out.append((" " * left.start(2) + left.group(2), left.group(1).strip()))
        elif indent >= 12 and line.strip() and len(line.rstrip()) < indent + 3 and not line.startswith("    "):
            out.append(("", line.strip()))
        else:
            out.append((line, ""))
    return out


# ── the numbered provisions ──────────────────────────────────────────────────

def _key(number: str, letters: Optional[str]) -> tuple[int, str]:
    return int(number), letters or ""


def _segments(lines: list[tuple[str, str]]) -> list[tuple[str, int, int]]:
    """[(schedule or "", first line, end)]: the numbering begins again at a schedule, an appendix or a form."""
    opens = next((_SCHEDULE.match(line) for line, _m in lines if line.strip()), None)
    marks = [(0, _schedule_named(opens.group(1)) if opens else "")]
    held, read = 0, 0
    for i, (line, _m) in enumerate(lines):
        if _NUMBERED.match(line):
            read, held = read + (held > 400), 0
        held += len(line.strip())
        alone_above = i == 0 or not lines[i - 1][0].strip()
        m = _SCHEDULE.match(line)
        if m and line.lstrip().startswith(("FORM", "ANNEXURE")) and (not alone_above or line.rstrip().endswith(".")):
            m = None  # "…a notice in FORM GST REG-17." is the end of a sentence
        if not m and not any(lines[k][0].strip() for k in (i - 1, i + 1) if 0 <= k < len(lines)):
            m = _SCHEDULE_IN_SMALL.match(line)
        # A schedule named before anything has been said is a line of the table of contents.
        if m and any(line.strip() for line, _m in lines[:i]) and (read >= 3 or marks[-1][1] or i < 5):
            marks.append((i, _schedule_named(m.group(1))))
    return [(name, at, marks[k + 1][0] if k + 1 < len(marks) else len(lines)) for k, (at, name) in enumerate(marks)]


def _schedule_named(said: str) -> str:
    """"THE FIRST SCHEDULE" is First Schedule, "FORM – XX" is Form XX, "FORM GST REG-01" is itself."""
    name = " ".join(said.split()).removeprefix("THE ")
    if name.startswith("FORM GST"):
        return name
    name = re.sub(r"\b(SCHEDULE|APPENDIX)([IVXL]+)\b", r"\1 \2", re.sub(r"^([A-Za-z]+) ?[–-] ?", r"\1 ", name))
    return " ".join(w if w not in ("NEW", "OLD") and re.fullmatch(r"[IVXL]+[A-Z]?|[A-Z\d]{1,3}([–-][A-Z\d]+)?", w) else w.capitalize() for w in name.split())


def _provisions(lines: list[tuple[str, str]], notes: dict[int, str]) -> list[tuple[int, str, str]]:
    """[(line, number, schedule)] of the provisions. Of all the numbers a line could begin with, the ones kept are those that count upwards, hold text, and look like a provision: a table of contents holds
    none, and a row of a table or a line that happens to break before "139." would stop the count going on."""
    out: list[tuple[int, str, str]] = []
    for part, first, end in _segments(lines):
        chain = _counting_up(lines, first, end, notes)
        # A print may give a provision or two ahead of section 1. A table of contents there holds no text and is not one.
        ahead = _counting_up(lines, first, chain[0][0], notes) if chain and not part else []
        out += [(first, "", part)] if part else []
        kept = [(i, said) for i, said, size in ahead if size >= 400 and _looks_like_one(lines, i, notes) > 0] + [(i, said) for i, said, _size in chain]
        out += [(i, said, part) for i, said in sorted(kept + (_out_of_turn(lines, end, notes, kept) if kept and not part else []))]
    return out


def _out_of_turn(lines: list[tuple[str, str]], end: int, notes: dict[int, str], kept: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """A provision printed one place late, as section 149 is after section 150 in the 1961 Act's print: plainly a provision, of a number nothing kept has, beside its neighbours."""
    have = {said for _i, said in kept}
    found = []
    for (at, said), (upto, _next) in zip(kept, [*kept[1:], (end, "")], strict=True):
        near = _key(re.sub(r"\D.*", "", said), None)[0]
        for i in range(at + 1, upto):
            m = _NUMBERED.match(lines[i][0])
            if m and not m.group(2) and m.group(1) not in have and 0 < near - int(m.group(1)) <= 2 and m.group(3).startswith("(1)") and _heading_and_first(lines[i][0], "", _just_above(lines, i))[0]:
                have.add(m.group(1))
                found.append((i, m.group(1)))
    return found


def _looks_like_one(lines: list[tuple[str, str]], i: int, notes: dict[int, str]) -> float:
    """How far a numbered line is a provision and not a row, an item of a list or a line of the contents: it has a heading beside it, above it or run into it, or begins "(1)"."""
    line = lines[i][0]
    if re.search(r"\S\s{4,}\S", line.strip()[4:]):
        return -0.3
    m = _NUMBERED.match(line)
    if m is None or m.group(3).startswith("(1)") or any(n in notes for n in range(i - 3, i + 5)):
        return 0.4
    joined = _with_its_heading_on_one_line([b for b, _m in lines[i:i + 5]])[0]
    return 0.4 if _runs_in(joined) or _heading_and_first(line, "", _just_above(lines, i))[0] else 0.0


def _counting_up(lines: list[tuple[str, str]], first: int, end: int, notes: dict[int, str]) -> list[tuple[int, str, int]]:
    """[(line, number, how much text it holds)]."""
    found = []
    for i in range(first, end):
        line = lines[i][0]
        m = _ARTICLE.match(line) or _NUMBERED.match(line)
        if m and (m.re is _ARTICLE or _BODY_STARTS.match(m.group(3)) and not _FOOTNOTE.match(line)):
            dash = "-" if m.group(2) and re.match(rf"\s*\S*?{m.group(1)}\s?-", line) else ""
            found.append((i, _key(m.group(1), m.group(2)), m.group(1) + dash + (m.group(2) or "")))
    if not found:
        return []
    held = [sum(len(lines[k][0].strip()) for k in range(a[0], b)) for a, b in zip(found, [*(f[0] for f in found[1:]), end], strict=True)]
    best: list[float] = []
    before: list[int] = []
    for n, (i, key, _said) in enumerate(found):
        score, back = 0.0, -1
        for k in range(n):
            if found[k][1] < key and key[0] - found[k][1][0] <= 80 and best[k] > score:
                score, back = best[k], k
        best.append(score + (1.0 if held[n] >= 150 else 0.1) + _looks_like_one(lines, i, notes))
        before.append(back)
    chain, at = [], max(range(len(best)), key=best.__getitem__)
    while at >= 0:
        chain.append((found[at][0], found[at][2], held[at]))
        at = before[at]
    return chain[::-1]


def _runs_in(line: str) -> bool:
    """Whether a numbered line has its own heading run into it."""
    m = _NUMBERED.match(line)
    return m is not None and _RUN_IN.match(m.group(3)) is not None


def _with_its_heading_on_one_line(lines: list[str]) -> list[str]:
    """"13. Place of supply of services where the location of" and "supplier is outside India.—(1) The provisions": a run-in heading that wraps is put on the provision's first line."""
    m = _NUMBERED.match(lines[0])
    if not m or not m.group(3)[:1].isupper():
        return lines
    for n in range(2, 5):
        joined = " ".join(" ".join(line.split()) for line in lines[:n])
        if len(joined) > 420:
            break
        if _runs_in(joined):
            return [joined, *lines[n:]]
    return lines


def _margin_notes(lines: list[tuple[str, str]]) -> dict[int, str]:
    """{the line it begins at: a heading printed in the margin}. A heading ends at its full stop; another Act's number is printed there too and is no part of one."""
    out: dict[int, str] = {}
    begun, last = -1, -10
    for i, (line, beside) in enumerate(lines):
        if not beside or re.fullmatch(r"\d{1,3} of \d{4}\.?", beside):
            continue
        if begun < 0 or i - last > 4 or out[begun].endswith(".") or (last >= 0 and _NUMBERED.match(line)):
            begun = i
            out[i] = beside
        else:
            out[begun] += " " + beside
        last = i
    return {i: " ".join(said.split()).strip(" .[]") for i, said in out.items()}


def _heading_and_first(line: str, beside: str, above: list[str]) -> tuple[str, str]:
    """(the provision's own heading, the rest of its first line)."""
    m = _NUMBERED.match(line)
    rest = m.group(3) if m else line
    if beside:
        return beside, rest
    run_in = _RUN_IN.match(rest)
    if run_in and not rest.startswith("(") and not run_in.group(1).rstrip().endswith(","):
        return run_in.group(1).strip(" .*[]"), run_in.group(2)
    said = " ".join(" ".join(above).split())
    is_one = said.endswith((".", ".]", "]")) and len(said) < 220 and said.lstrip("[“\"0123456789 ")[:1].isupper() and not _NEW_PARAGRAPH.match(said) and not _NUMBERED.match(said) and not any(re.search(r"\S\s{3,}\S", a.strip()) for a in above)
    return (said.strip(" .[]"), rest) if is_one else ("", rest)


#: "Amendment of", where the number of the section fell on another line: half a heading says something else.
_HALF = re.compile(r"\b(?:of|in|to|and|or|for|by|with|under|the|a|an|on|from)$|^\W*$", re.I)


def _whole_heading_and_first(line: str, beside: str, above: list[str]) -> tuple[str, str]:
    heading, first = _heading_and_first(line, beside, above)
    return ("" if _HALF.search(heading) else heading), first


def _just_above(lines: list[tuple[str, str]], at: int) -> list[str]:
    """The line or two that stand by themselves above a provision, which is where some prints put its heading. The end of the paragraph before it is not one."""
    out: list[str] = []
    for k in range(at - 1, max(-1, at - 4), -1):
        line = lines[k][0]
        if not line.strip():
            if out:
                return out
            continue
        if out and out[0].strip()[:1].isupper() and (line.rstrip().endswith((".", ";", ":", "—", "]", "–")) or line.strip().isupper()):
            return out
        out.insert(0, line)
    return out if out and out[0].strip()[:1].isupper() and len(out) < 3 else []


# ── a provision cut into passages ────────────────────────────────────────────

def _tables_apart(lines: list[str]) -> list[tuple[list[str], bool]]:
    """The lines as stretches of prose and of table. A table is a stretch where three lines in any six stand in columns; its rows wrap inside their columns, so it is never joined up."""
    held = [line for line in lines if line.strip()]
    column = [bool(re.search(r"\S\s{3,}\S", line.strip())) for line in held]
    inside = [False] * len(held)
    for i in range(len(held)):
        window = range(i, min(len(held), i + 6))
        if sum(column[k] for k in window) >= 3:
            last = max(k for k in window if column[k])
            for k in range(next(k for k in window if column[k]), last + 1):
                inside[k] = True
    out: list[tuple[list[str], bool]] = []
    for line, table in zip(held, inside, strict=True):
        if out and out[-1][1] == table:
            out[-1][0].append(line)
        else:
            out.append(([line], table))
    # A cell's text wraps inside its column, so short lines between two stretches of a table are the table's.
    joined: list[tuple[list[str], bool]] = []
    for k, (block, table) in enumerate(out):
        between = not table and 0 < k < len(out) - 1 and all(len(line.strip()) < 52 for line in block)
        if joined and (joined[-1][1] == table or between) and (joined[-1][1] or not table):
            joined[-1][0].extend(block)
        else:
            joined.append((block, table))
    return joined


def _paragraphs(lines: list[str]) -> list[str]:
    out: list[str] = []
    fresh = True
    for line in lines:
        said = " ".join(line.split())
        if not said:
            fresh = bool(out) and out[-1].endswith((".", ":", ";", "—", "-", "?"))
            continue
        if not out or fresh or _NEW_PARAGRAPH.match(line):
            out.append(said)
        elif re.search(r"[a-z]-$", out[-1]) and said[0].islower():
            out[-1] += said
        else:
            out[-1] += " " + said
        fresh = False
    return out


def _cut(lines: list[str], table: bool) -> list[tuple[str, bool]]:
    """[(text, is a table)] of about `TARGET_CHARS` each."""
    if table:
        held = [line.rstrip() for line in lines if line.strip()]
        inset = min((len(line) - len(line.lstrip()) for line in held), default=0)
        rows, out = [line[inset:] for line in held], []
        while rows:
            n, size = 0, 0
            while n < len(rows) and (size < TARGET_CHARS or n < 6):
                size, n = size + len(" ".join(rows[n].split())) + 1, n + 1
            out.append(("\n".join(rows[:n]), True))
            rows = rows[n:]
        return out
    pieces: list[str] = []
    for paragraph in _paragraphs(lines):
        while len(paragraph) > 2 * TARGET_CHARS:
            at = paragraph.rfind(". ", 0, TARGET_CHARS) + 1 or paragraph.rfind(" ", 0, TARGET_CHARS)
            pieces.append(paragraph[:at].strip())
            paragraph = paragraph[at:].strip()
        if pieces and len(pieces[-1]) + len(paragraph) < TARGET_CHARS:
            pieces[-1] += "\n" + paragraph
        else:
            pieces.append(paragraph)
    return [(p, False) for p in pieces]


def reads_as_english(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 25 or sum(1 for c in letters if c.isascii()) < 0.97 * len(letters):
        return False
    words = re.findall(r"[A-Za-z]+", text.lower())
    return len({w for w in words if w in _ENGLISH}) >= 3 and sum(1 for w in words if w in _ENGLISH) >= 0.1 * len(words)


def called(kind: str, title: str) -> str:
    """What a numbered provision of this text is called."""
    return "Paragraph" if "Scheme" in title else "Article" if title.startswith("Constitution") else "Regulation" if "Regulations" in title else CALLED.get(kind, "")


# ── nothing is written ───────────────────────────────────────────────────────

_WORD = re.compile(r"[A-Za-z0-9]+")
#: How far on, in words, the text may go on after a piece was taken out: a page's notes, at the most.
_FAR = 2_500


class _Source:
    """The words of the stored text, in order, and where each one stands."""

    def __init__(self, files: list[str]):
        self.words = _WORD.findall("\f".join(files))
        self.at: dict[str, list[int]] = {}
        for n, word in enumerate(self.words):
            self.at.setdefault(word, []).append(n)

    def next(self, said: list[str], first: int, last: int) -> Optional[int]:
        """The first place from `first` where these words stand together."""
        places = self.at.get(said[0], []) if said else []
        for p in places[bisect_left(places, first):]:
            if p > last:
                return None
            if self.words[p:p + len(said)] == said:
                return p
        return None


def _as_it_stands(cut: list[Passage], files: list[str]) -> list[Passage]:
    """Only the passages whose words are the text's own, in its own order. The page is taken off by rules, and on a form drawn as narrow columns they can take a piece of a word with it: what is left is then
    not what the form says, so it is not kept. Asked of every passage, word by word."""
    source = _Source(files)
    kept, at = [], 0
    for p in cut:
        ends = _follow(_WORD.findall(p.text), source, at)
        if ends is not None:
            at = ends
            kept.append(p)
    return kept


def _follow(said: list[str], source: _Source, at: int) -> Optional[int]:
    """Where the words end in the source when they stand there in order with only whole words between them taken out (a page's head, a margin heading, a note), else None."""
    for first in (max(0, at - 1_500), 0):
        start = source.next(said[:4], first, len(source.words))
        for _try in range(40):
            if start is None:
                break
            ends = _follow_from(said, source, start)
            if ends is not None:
                return ends
            start = source.next(said[:4], start + 1, len(source.words))
    return None


def _follow_from(said: list[str], source: _Source, pos: int) -> Optional[int]:
    k = alone = 0
    while k < len(said):
        run = 0
        while k + run < len(said) and pos + run < len(source.words) and said[k + run] == source.words[pos + run]:
            run += 1
        k, pos = k + run, pos + run
        if k >= len(said):
            break
        # The word after a piece taken out may happen to be the word that followed, so one or two are given back before looking on; the nearest place the words go on is the one.
        on = min(((p, back) for back in range(min(run, 3)) if (p := source.next(said[k - back:k - back + 3], pos - back, pos + _FAR)) is not None), default=None)
        if on is None or on[0] > pos + 60:
            # "engaged | Time limit for | on | payment of wages. | (i) daily": a word or two of the text stands between two lines of the heading beside it.
            near = next((p for m in (2, 1) if (p := source.next(said[k:k + m], pos, pos + 60)) is not None and source.next(said[k + m:k + m + 3], p + m, p + 120) is not None), None)
            if near is not None:
                on, alone = (near, 0), alone + 1
        if on is None or alone > 3 + len(said) // 40:
            return None
        pos, k = on[0], k - on[1]
    return pos


# ── only a number that is sure ───────────────────────────────────────────────

_A_STANDARD = re.compile(r"^[ ]*Accounting Standard \(AS\) (\d{1,2})\W{0,4}$", re.M)
_PLAIN_NUMBER = re.compile(r"^(?:Section|Rule|Regulation|Article|Paragraph) (\d+)-?([A-Z]*)$")
_ONLY_THESE = re.compile(r", (?:sections?|rules?|article) (\d+[A-Z]*)((?:(?: to |, | and )\d+[A-Z]*)*)$")


def _number_of(where: str) -> Optional[tuple[int, str]]:
    m = _PLAIN_NUMBER.match(where)
    return (int(m.group(1)), m.group(2)) if m else None


def _held_to(title: str) -> Callable[[int], bool]:
    """What a text that is a piece of a law may number: "sections 73 to 95" holds no section 3, so a 3 there is an amending Act's own words or a row."""
    m = _ONLY_THESE.search(title)
    if m is None:
        return lambda _n: True
    held = [int(n) for n in re.findall(r"\d+", m.group())]
    return (lambda n: held[0] <= n <= held[-1]) if " to " in m.group() else (lambda n: n in held)


def _only_what_is_sure(cut: list[Passage], kind: str, title: str) -> list[Passage]:
    """The passages, with a number taken off wherever it may be a row's, a list's or a form's. A quotation that says no number is found by its title and its words; one that says a wrong number is a wrong
    citation. An Act's sections were chosen above by how they read; a circular's paragraphs follow one another, so the first that does not ends the numbering (the addressees, the annexed form)."""
    mine = _held_to(title)
    numbers = [n if n and mine(n[0]) else None for n in (_number_of(p.where) for p in cut)]
    if kind in ("Act", "Rules", "Regulations", "Scheme"):
        # A number that stands before section 1 is a statement of objects' or a list's, unless it opens as a section does.
        first = next((i for i, n in enumerate(numbers) if n and n[0] == 1), 0)
        numbers = [None if n and i < first and not re.match(r"\(1\) [A-Z]", cut[i].text) else n for i, n in enumerate(numbers)]
        last = max((i for i, n in enumerate(numbers) if n), default=-1)
        before = next((n for n in reversed(numbers[:last]) if n and n != numbers[last]), None) if last >= 0 else None
        if before and before[0] < 10 and (n := numbers[last]) and n[0] > before[0] + 1 and len({m for m in numbers if m}) < 20:
            numbers = [None if m == n else m for m in numbers]
    elif kind != "Treaty":
        # A standard counts to over a hundred, and a paragraph of one short line is not kept, so one or two may be missing.
        step = 3 if kind == "Accounting standard" else 1
        at, sure = 0, True
        for i, n in enumerate(numbers):
            if n is None:
                continue
            sure = sure and (at <= n[0] <= at + step or (at == 0 and n[0] == 2))
            at = n[0]
            numbers[i] = n if sure else None
    return [p if n or _number_of(p.where) is None else replace(p, where="", heading="") for p, n in zip(cut, numbers, strict=True)]


def passages_of(files: list[str], kind: str, title: str = "") -> list[Passage]:
    """The passages of one text, in order. A file of several accounting standards is read a standard at a time, because each numbers its paragraphs from 1."""
    if kind != "Accounting standard":
        return _only_what_is_sure(_passages_of_one(files, kind, title), kind, title)
    text = "\f".join(files)
    begins = [*_A_STANDARD.finditer(text)]
    out = []
    for m, end in zip(begins, [*(b.start() for b in begins[1:]), len(text)], strict=True):
        for p in _only_what_is_sure(_passages_of_one([text[m.start():end]], kind, title), kind, title):
            number = _number_of(p.where)
            out.append(replace(p, where=f"AS {m.group(1)}, paragraph {number[0]}{number[1]}" if number else f"AS {m.group(1)}", heading=p.heading if number else ""))
    return out


def _passages_of_one(files: list[str], kind: str, title: str) -> list[Passage]:
    """A long text is stored as several files, which are read as the one text they are: a section runs over from one to the next, and a schedule begins in one and ends in another."""
    pages = [without_what_was_written_here(p.splitlines()) if n == 0 else [ln for ln in p.splitlines() if not _WRITTEN_HERE.search(ln) and not _RULED_OFF.match(ln)]
             for text in files for n, p in enumerate(text.split("\f"))]
    pages = _without_the_notes(pages, "\f".join(files))
    heads = _running_heads(pages)
    margins = "THE GAZETTE OF INDIA" in files[0][:200_000] and kind == "Act"
    lines: list[tuple[str, str]] = []
    for page in pages:
        kept = _the_text_of(page, heads)
        lines += _off_the_margin(kept) if margins else [(line, "") for line in kept]
    notes = _margin_notes(lines)
    found = _provisions(lines, notes)
    name = called(kind, title)
    out: list[Passage] = []

    def add(block: list[tuple[str, str]], where: str, heading: str, first: Optional[str] = None) -> None:
        body = [first, *(b for b, _m in block[1:])] if first is not None else [b for b, _m in block]
        # A Gazette page of prose has its blank lines kept, because they say where a paragraph ends.
        for stretch, is_table in (_tables_apart(body) if any(re.search(r"\S\s{3,}\S", b.strip()) for b in body) else [(body, False)]):
            for piece, table in _cut(stretch, is_table):
                if len(piece) >= LEAST_CHARS and reads_as_english(piece) and not _A_PIECE_OF_THE_OLD.search(piece):
                    out.append(Passage(where, heading, piece, table))

    if not found:
        add(lines, "", "")
        return _as_it_stands(out, files)
    add(lines[:found[0][0]], "", "")
    for at, (i, number, part) in enumerate(found):
        end = found[at + 1][0] if at + 1 < len(found) else len(lines)
        first_lines = _with_its_heading_on_one_line([b for b, _m in lines[i:end]]) if not part else [b for b, _m in lines[i:end]]
        block = [(first_lines[0], ""), *((b, "") for b in first_lines[1:])]
        beside = min((n for n in range(i - 3, i + 5) if n in notes), key=lambda n: abs(n - i), default=None)
        heading, first = _whole_heading_and_first(first_lines[0], notes.get(beside, "") if beside is not None else "", [] if part or kind not in ("Act", "Rules") else _just_above(lines, i))
        add(block, (f"{part}, paragraph {number}" if part and number else part or (f"{name} {number}" if name else "")), heading, first)
    return _as_it_stands(out, files)
