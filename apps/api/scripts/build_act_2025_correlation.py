"""Build the income-tax side's map from the Income-tax Act 1961's sections to the Income-tax Act 2025's (POST-B-119).

WHAT IT READS, and only that
    * docs/compliance/sources/income-tax/income-tax-act-2025-navigator.txt — the Income Tax Department's own table of old to
      new sections, as the owner fetched it on 05-12-2026. Its column calls the new number "Section number as per latest
      draft", so the table alone is not trusted to have survived enactment;
    * docs/compliance/sources/income-tax/income-tax-act-2025.txt — the Act as published in the Gazette (Act 30 of 2025).

WHAT IT WRITES
    domain/income_tax/act_2025_correlation.json: one row per table row that maps a 1961 section (or a sub-section of one) to a
    numbered 2025 section, with the 1961 heading the table gives, the 2025 heading read from the Act's own margin note, how
    far the two agree, and `confirmed` where they agree enough that the number is taken to have survived enactment. A row
    whose new place is a schedule, a table entry or a clause the table spells some other way is not written: nothing reads a
    row that cannot be confirmed against a section heading.

    `tests/test_the_income_tax_side_names_the_2025_act_by_its_own_sections.py` runs this builder over the two files and
    compares the answer with the committed file, so the committed table is provably what the two documents say.

Run from apps/api:  python3 scripts/build_act_2025_correlation.py
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

API = Path(__file__).resolve().parents[1]
SOURCES = API.parents[1] / "docs" / "compliance" / "sources" / "income-tax"
NAVIGATOR = SOURCES / "income-tax-act-2025-navigator.txt"
ACT = SOURCES / "income-tax-act-2025.txt"
OUT = API / "domain" / "income_tax" / "act_2025_correlation.json"

#: The share of the shorter heading's significant words both headings carry, at or above which a row is confirmed. Half: the
#: 2025 Act rewords most headings ("Deduction for insurance premia" became "Deduction for life insurance premia") and keeps the
#: subject; a renumbered row that landed on the wrong section shares almost nothing.
CONFIRMING_SHARE = 0.5

#: Rows whose headings share too few words for the rule above and that were confirmed by reading the 2025 section itself,
#: each with why. Kept small: a row belongs here only when the section was read and the reason is one a person would accept.
READ_CONFIRMED: dict[tuple[str, str], str] = {
    ("115JB", "206"): "the 2025 Act puts minimum alternate tax and alternate minimum tax in one section, 206, whose sub-section "
                      "(1) charges a company on its book profit (read 6-12-2026)",
    ("115JC", "206"): "the same section 206 carries alternate minimum tax for a person other than a company (read 6-12-2026)",
}

_ROW = re.compile(r"^\s*(\d{1,3}[A-Z]{0,4}(?:\([0-9A-Za-z]+\))*)\s{2,}(.*?)\s{2,}(\d{1,3}(?:\(\d+\))*)\s*$")
_STOP = set("a an the of in to for and or by on from with under as at certain cases case other any be is".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower().replace("-", "")) if w not in _STOP and len(w) > 2}


_SECTION_START = re.compile(r"(?:^|\s)(\d{1,3}[A-Z]{0,3})\.\s?(?:\(\d+\)|[A-Z(“\"‘'])")


def section_starts(act_lines: list[str], body_end: int) -> dict[str, tuple[int, int, int]]:
    """Where each section of the Act's body begins: its number, to (line, start column, end of the match). The first line
    that opens with the number wins, as a reader leafing from the front would find it. "111.(1)(a)" is printed with no space
    after the full stop, so the space is optional."""
    out: dict[str, tuple[int, int, int]] = {}
    for i in range(body_end):
        for m in _SECTION_START.finditer(act_lines[i]):
            out.setdefault(m.group(1), (i, m.start(1), m.end()))
    return out


def _left_margin(s: str) -> str:
    # a left margin starts at column 0; a body line is indented
    m = re.match(r"^(\S(?:\S| (?=\S))*)", s)
    return m.group(1) if m and "GAZETTE" not in s and not s.startswith("Sec.") else ""


def act_heading(act_lines: list[str], starts: dict[str, tuple[int, int, int]], section: str) -> str | None:
    """The margin note the Act prints beside the first line of `section`, or None where it cannot be read.

    The Gazette prints a section's heading in the margin, on the left or the right of the body column, over several lines,
    and the note ends with a full stop."""
    if section not in starts:
        return None
    i, start, end = starts[section]
    line = act_lines[i]
    before = line[:start]
    frags: list[str] = []
    right_col: int | None = None
    if before.strip():
        frags.append(before.strip())
    else:
        t = re.search(r"\s{3,}(\S(?:\S| (?=\S))*)\s*$", line[end:])
        nxt = act_lines[i + 1] if i + 1 < len(act_lines) else ""
        if t:
            right_col = end + t.start(1)
            frags.append(t.group(1).strip())
        elif re.match(r"^\S", nxt):
            # a left margin that starts on the line BELOW the section's first line ("112. (1) Where ..." then "Carry")
            frags.append(_left_margin(nxt))
            i += 1
        else:
            return None
    j = i + 1
    while j < min(i + 10, len(act_lines)) and not frags[-1].endswith("."):
        s = act_lines[j]
        if right_col is None:
            f = _left_margin(s)
        else:
            f = s[right_col - 3:].strip() if len(s) > right_col - 3 else ""
        if f:
            frags.append(f)
        j += 1
    heading = re.sub(r"\s+", " ", " ".join(frags))
    return re.sub(r"(\w)- (\w)", r"\1-\2", heading)


def build(navigator_text: str, act_text: str) -> list[dict]:
    nav = navigator_text.splitlines()
    act = act_text.splitlines()
    body_end = next(i for i, l in enumerate(act) if re.search(r"^\s*SCHEDULE I\b|THE FIRST SCHEDULE", l))
    matched = {i for i, l in enumerate(nav) if _ROW.match(l)}
    starts = section_starts(act, body_end)

    def wrapped(i: int) -> str:
        """A 1961 heading the table wrapped: the text lines just above and below the row that are not rows themselves."""
        parts = [nav[j].strip() for j in (i - 1, i + 1)
                 if 0 <= j < len(nav) and j not in matched and nav[j].strip() and not re.search(r"Page \d+ of", nav[j])]
        return " ".join(parts)

    rows: list[dict] = []
    for i, line in enumerate(nav):
        m = _ROW.match(line)
        if not m:
            continue
        old, h1961, new = m.groups()
        h1961 = h1961.strip() or wrapped(i)
        h2025 = act_heading(act, starts, re.match(r"\d+", new).group(0))
        w1, w2 = _words(h1961), _words(h2025 or "")
        share = round(len(w1 & w2) / min(len(w1), len(w2)), 2) if w1 and w2 else 0.0
        read = READ_CONFIRMED.get((old, new))
        rows.append({"s1961": old, "heading_1961": h1961, "s2025": new, "heading_2025": h2025,
                     "agreement": share, "confirmed": share >= CONFIRMING_SHARE or read is not None,
                     "confirmed_by": "heading" if share >= CONFIRMING_SHARE else ("reading: " + read if read else None)})
    return rows


def document() -> dict:
    nav_text = NAVIGATOR.read_text(encoding="utf-8")
    act_text = ACT.read_text(encoding="utf-8")
    return {
        "_what": ("The Income Tax Department's table of 1961 to 2025 sections, each numbered 2025 section checked against the "
                  "heading the Income-tax Act 2025 itself prints for it. Written by scripts/build_act_2025_correlation.py; "
                  "do not edit by hand."),
        "sources": {
            NAVIGATOR.name: hashlib.sha256(nav_text.encode("utf-8")).hexdigest(),
            ACT.name: hashlib.sha256(act_text.encode("utf-8")).hexdigest(),
        },
        "confirming_share": CONFIRMING_SHARE,
        "rows": build(nav_text, act_text),
    }


def main() -> None:
    OUT.write_text(json.dumps(document(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    doc = json.loads(OUT.read_text(encoding="utf-8"))
    confirmed = sum(r["confirmed"] for r in doc["rows"])
    print(f"wrote {OUT.relative_to(API)}: {len(doc['rows'])} rows, {confirmed} confirmed against the Act's headings")


if __name__ == "__main__":
    main()
