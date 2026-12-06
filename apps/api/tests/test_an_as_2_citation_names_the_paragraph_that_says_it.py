"""Every AS 2 paragraph the product cites is the one that says what the sentence claims (read 6-12-2026).

WHAT WAS WRONG
    The product cited AS 2 from memory, and the numbers were wrong in the places that matter most: "AS-2 paragraph 14" for the
    FIFO and weighted-average formulas, printed in the year-end significant accounting policies note a CA signs and on the
    cost-formula screen, when paragraph 14 is specific identification and the two formulas are paragraph 16; paragraph 17 for
    standard cost (it is 18); paragraph 24 for writing obsolete stock down (the rule is paragraphs 5 and 20); paragraph 21 for
    what net realisable value is (it is defined in 3.2 and estimated under 22); and paragraph 13 for specific identification
    (13 is the exclusions). One note quoted "the same cost formula shall be used for all inventories having a similar nature
    and use", which is Ind AS 2's wording and not in AS 2 at all.

THE SOURCE
    docs/compliance/sources/accounting-standards/as-1-and-as-2-from-the-2021-rules.txt: AS 1 and AS 2 as the Companies
    (Accounting Standards) Rules, 2021 (G.S.R. 432(E) of 23-06-2021) print them, from the Gazette copy India Code holds.

WHAT IS HELD
    * every paragraph number the topic table allows for a subject says that subject in the stored text, so the table is the
      Standard's and not a second memory;
    * every "AS-2 paragraph N" in the API and the web app's own code that sits beside a subject the table knows cites a
      paragraph the table allows for it, and every cited paragraph exists;
    * the Ind AS 2 sentence is not quoted as AS 2's anywhere.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
REPO = API.parents[1]
SOURCE = REPO / "docs" / "compliance" / "sources" / "accounting-standards" / "as-1-and-as-2-from-the-2021-rules.txt"

#: (what a sentence is about, the AS 2 paragraphs that say it). A citation beside one of these subjects must cite one of them.
TOPICS: tuple[tuple[str, str, frozenset[str]], ...] = (
    ("the two cost formulas", r"first-in|\bFIFO\b|weighted.average|cost formula", frozenset({"16", "17", "26"})),
    ("standard cost", r"standard cost", frozenset({"18"})),
    ("specific identification", r"specific identification", frozenset({"14", "15"})),
    ("writing stock down to net realisable value", r"net realisable|\bNRV\b|write.down|obsolesc",
     frozenset({"3.2", "5", "20", "21", "22", "23", "24", "25"})),
    ("the cost of purchase", r"freight|costs? of purchase|directly attributable", frozenset({"6", "7"})),
    ("what is excluded from cost", r"selling and distribution", frozenset({"13"})),
    ("by-products, joint products and scrap", r"by-product|joint product|\bscrap\b", frozenset({"10"})),
    ("the costs of conversion", r"conversion|labour|overhead", frozenset({"6", "8", "9", "10", "13"})),
)

#: What each allowed paragraph has to say in the stored text, so the table above is grounded in the Standard.
GROUNDS: dict[str, str] = {
    "16": "first-in, first-out (FIFO), or weighted average cost formula",
    "18": "standard cost method",
    "14": "specific identification of their individual costs",
    "5": "lower of cost and net realisable value",
    "20": "partially obsolete",  # the Gazette's watermark falls between "wholly or" and "partially"
    "3.2": "Net realisable value is the estimated selling price",
    "22": "Estimates of net realisable value",
    "6": "costs of purchase, costs of conversion",
    "13": "selling and distribution costs",
    "10": "joint products are produced",
    "8": "costs of conversion of inventories include costs directly related to the units of production",
    "9": "normal capacity of the production facilities",
}

#: "AS-2 paragraph 16", "AS 2, paragraphs 5 and 20", "AS-2 par. 16", "AS-2 para 6", and a list: "paragraphs 6, 8, 9 and 16",
#: "paragraphs 8 to 10" (the short spellings were missed by the first version of this test, 6-12-2026, and three wrong ones hid
#: behind them; a list was read for its first number only until the production run's own notes cited one).
_NUM = r"\d+(?:\.\d+)?(?:\([a-z]\))?"
_CITATION = re.compile(rf"AS[- ]2,? (?:paragraphs?|paras?\.?|par\.) ?({_NUM}(?:(?:, | and | to ){_NUM})*)")


def _cited(text: str) -> list[str]:
    """The paragraphs a citation names, a range ("8 to 10") read as every paragraph in it."""
    out: list[str] = []
    parts = re.split(r"(, | and | to )", text)
    nums = [re.sub(r"\([a-z]\)$", "", p) for p in parts[::2]]
    seps = parts[1::2]
    for i, n in enumerate(nums):
        if i and seps[i - 1] == " to " and out and "." not in n and "." not in out[-1]:
            out.extend(str(k) for k in range(int(out[-1]) + 1, int(n) + 1))
        else:
            out.append(n)
    return out


def _as2() -> str:
    text = SOURCE.read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", text[text.index("Accounting Standard (AS) 2"):])


def _paragraph(n: str) -> str:
    """The text of AS 2 paragraph `n`, up to the next numbered paragraph."""
    text = _as2()
    m = re.search(rf"(?<![\d.]){re.escape(n)}\.? (?=\S)", text)
    assert m, f"AS 2 has no paragraph {n}"
    nxt = re.search(r" \d{1,2}(?:\.\d)?\.? {1,4}(?=[A-Z])", text[m.end() + 5:])
    return text[m.start(): m.end() + 5 + (nxt.start() if nxt else 2000)]


def _sentence(text: str, start: int, end: int) -> str:
    """The sentence a citation sits in: from the full stop before it to the full stop after it, across the string pieces and
    comment lines a sentence in code is written over."""
    stops = (". ", ".\n", '."', ".'")
    before = max(text.rfind(s, 0, start) for s in stops)
    after = [i for i in (text.find(s, end) for s in stops) if i >= 0]
    return text[before + 1: (min(after) + 1) if after else len(text)]


def _sources() -> list[Path]:
    out = [p for p in API.rglob("*.py") if "tests" not in p.parts and ".venv" not in p.parts and "venv" not in p.parts]
    for top in ("app", "components", "lib"):
        out += [p for p in (REPO / "apps" / "web" / top).rglob("*") if p.suffix in (".ts", ".tsx")
                and "node_modules" not in p.parts and not re.search(r"\.test\.tsx?$", p.name)]
    return out


@pytest.mark.parametrize("n,words", sorted(GROUNDS.items()))
def test_each_paragraph_the_table_relies_on_says_its_subject_in_the_standard(n, words):
    assert words in _paragraph(n), (n, words)


def test_every_allowed_paragraph_is_grounded():
    allowed = set().union(*(paras for _name, _rx, paras in TOPICS))
    for n in allowed:
        _paragraph(n)  # exists


def _wrong_citations(text: str, where) -> tuple[int, list[str]]:
    """(how many AS 2 citations `text` holds, each one that cites a paragraph not saying what its sentence is about)."""
    wrong, seen = [], 0
    for m in _CITATION.finditer(text):
        seen += 1
        cited = _cited(m.group(1))
        for n in cited:
            _paragraph(n)
        # A sentence in code is wrapped over lines and comment markers: "cost" ends one line and "formula" starts the next.
        window = re.sub(r"\s+(?:#|//|\*)?\s*", " ", _sentence(text, m.start(), m.end()))
        topics = [(name, paras) for name, rx, paras in TOPICS if re.search(rx, window, re.I)]
        if not topics:
            continue
        allowed = set().union(*(paras for _name, paras in topics))
        if not set(cited) & allowed:
            wrong.append(f"{where(m.start())} cites {m.group(0)!r} beside "
                         f"{', '.join(name for name, _p in topics)} (AS 2 says it in {sorted(allowed)})")
    return seen, wrong


def test_every_as_2_citation_names_a_paragraph_that_says_what_its_sentence_is_about():
    wrong, seen = [], 0
    for path in _sources():
        text = path.read_text(encoding="utf-8", errors="replace")
        n, bad = _wrong_citations(text, lambda at, path=path, text=text: f"{path.relative_to(REPO)}:{text[:at].count(chr(10)) + 1}")
        seen += n
        wrong += bad
    assert seen >= 40, seen  # the scan sees the citations
    assert not wrong, "\n".join(wrong)


MIGRATIONS = API / "migrations"
_COMMENT = re.compile(r"COMMENT ON (\w+) ([\w.]+(?:\([^)]*\))?) IS\s+((?:'(?:[^']|'')*'\s*)+);")


def _live_comments() -> dict[str, tuple[str, str]]:
    """Each database object's comment as a database built from the migrations holds it: the LAST `COMMENT ON` any migration
    wrote for it, by number. An applied migration is never edited, so a wrong citation in a comment is put right by a later
    migration restating it (812 did for 394, 398 and 408), and only the restated one is the comment the database carries."""
    def number(path: Path) -> int:
        return int(re.match(r"\d+", path.name).group(0))
    out: dict[str, tuple[str, str]] = {}
    for path in sorted((p for p in MIGRATIONS.glob("[0-9]*.sql") if not p.name.endswith("_rollback.sql")), key=number):
        for m in _COMMENT.finditer(path.read_text(encoding="utf-8")):
            body = "".join(re.findall(r"'((?:[^']|'')*)'", m.group(3))).replace("''", "'")
            name = re.sub(r"\s+", " ", m.group(2))
            out[f"{m.group(1)} {name}"] = (path.name, body)
    return out


def test_every_database_comment_as_the_database_holds_it_cites_the_paragraph_that_says_it():
    wrong, seen = [], 0
    for obj, (migration, body) in _live_comments().items():
        n, bad = _wrong_citations(body, lambda _at, obj=obj, migration=migration: f"{obj} (last written by {migration})")
        seen += n
        wrong += bad
    assert seen >= 5, seen  # the reader sees the comments that cite AS 2
    assert not wrong, "\n".join(wrong)


def test_the_ind_as_2_sentence_is_not_quoted_as_as_2():
    for path in _sources():
        text = re.sub(r"\s+", " ", path.read_text(encoding="utf-8", errors="replace"))
        for m in re.finditer(r"same cost formula shall be used for all inventories having a similar nature", text):
            assert "Ind AS 2" in text[max(0, m.start() - 300): m.end() + 300], path
