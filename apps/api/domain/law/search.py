"""
Finding the passages of the stored law that bear on a question (POST-C-025).

THE SEARCH IS THE PRODUCT'S AND NOT A MODEL'S. It is a word index over the passages, so a passage it gives exists, word for word, in a text this product keeps; there is nothing here that could
write one. What it cannot do is understand a question, so it offers a handful and says nothing where too few of the question's own words are met.

A PROVISION THAT IS NAMED IS LOOKED UP and not searched for: "section 16(4)" of the CGST Act is section 16 of it, whatever else the question says.

AN EVERYDAY WORD IS LOOKED UP IN `subjects.tsv`, which is the index at the back of a law book: "late fee" is section 47 of the CGST Act, though that section does not say "GSTR-9" or "how much". A line there
only points, so a wrong one offers a passage that does not help and never a sentence no text holds; a test opens every one.

THE LIST OF TEXTS IS `catalogue.tsv`, each with the date of the copy. The passages are cut from `docs/compliance/sources` by `scripts/build_law_texts.py` and kept beside it, and a test holds the two
together. A text read off a scan by a machine, or typed from a picture, is not in the list: its letters and figures can be wrong, and a quotation may not be. Nor is a print whose notes set out the old
wording of a rule in the middle of the page with nothing to tell the two apart (the State's print of the Maharashtra GST Rules): the old would be quoted as the new.
"""
from __future__ import annotations

import functools
import hashlib
import json
import lzma
import os
import re
import sqlite3
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

HERE = Path(__file__).resolve().parent
CATALOGUE = HERE / "catalogue.tsv"
SUBJECTS = HERE / "subjects.tsv"
TEXTS = HERE / "texts"
#: Written when the server's image is built, so a server that has just woken does not build it while somebody waits. Never committed.
BUILT = HERE / "index.sqlite"

AT_MOST = 6
#: The least share of a question's own words a passage must hold to be offered.
LEAST_MET = 0.5


@dataclass(frozen=True)
class Document:
    path: str
    kind: str
    law: str
    title: str
    date: str
    date_word: str
    note: str
    about: str

    @property
    def slug(self) -> str:
        return self.path.removesuffix(".txt").replace("-*", "").replace("/", "--")

    def files(self, sources: Path) -> list[Path]:
        """The stored files this text is in, in order. A long one is in several, and its path in the list has a star for their numbers."""
        folder, name = (sources / self.path).parent, (sources / self.path).name
        return sorted(folder.glob(name)) if "*" in name else [folder / name]


@dataclass(frozen=True)
class Found:
    id: int
    title: str
    kind: str
    law: str
    date: str
    date_word: str
    note: str
    where: str
    heading: str
    text: str
    table: bool


@dataclass(frozen=True)
class Subject:
    """What is asked, as a pattern, and the text (by the start of its title) and the provision to open. No provision: the whole of a short text."""
    asked: re.Pattern[str]
    title: str
    number: str
    heading_holds: str


@functools.lru_cache(maxsize=1)
def subjects() -> tuple[Subject, ...]:
    rows = [(line.split("\t") + ["", ""])[:4] for line in SUBJECTS.read_text(encoding="utf-8").splitlines()[1:] if line.strip()]
    # A paragraph of a schedule is named in full; a section, a rule or an article by its number.
    return tuple(Subject(re.compile(asked, re.I), title, number if "," in number else number.split()[-1].upper() if number else "", holds) for asked, title, number, holds in rows)


def catalogue() -> list[Document]:
    rows = CATALOGUE.read_text(encoding="utf-8").splitlines()
    return [Document(*line.split("\t")) for line in rows[1:] if line.strip()]


def stored_passages(document: Document) -> list[list]:
    """[[where, heading, text, is a table]] as `scripts/build_law_texts.py` cut them."""
    return json.loads(lzma.decompress((TEXTS / f"{document.slug}.json.xz").read_bytes()).decode("utf-8"))["passages"]


# ── the index ────────────────────────────────────────────────────────────────

def stamp() -> str:
    """Changes when the list or any text does, so an index of other texts is never read as this one's."""
    h = hashlib.sha256(CATALOGUE.read_bytes())
    for f in sorted(TEXTS.glob("*.json.xz")):
        h.update(f"{f.name}:{f.stat().st_size};".encode())
    return h.hexdigest()


def build(to: Path) -> int:
    """Write the index; how many passages it holds. Written beside and moved into place, so a half-written one is never opened."""
    part = to.with_suffix(f".{os.getpid()}.part")
    part.unlink(missing_ok=True)
    db = sqlite3.connect(part)
    db.executescript("""
        PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;
        CREATE TABLE stamp (said TEXT);
        CREATE TABLE document (id INTEGER PRIMARY KEY, title TEXT, kind TEXT, law TEXT, date TEXT, date_word TEXT, note TEXT);
        CREATE TABLE passage (id INTEGER PRIMARY KEY, document INTEGER, place TEXT, number TEXT, heading TEXT, body TEXT, is_table INTEGER);
        CREATE INDEX passage_number ON passage (number);
        CREATE VIRTUAL TABLE words USING fts5 (heading, body, title, content='', tokenize='porter unicode61');
    """)
    n = 0
    for d, document in enumerate(catalogue(), 1):
        db.execute("INSERT INTO document VALUES (?, ?, ?, ?, ?, ?, ?)", (d, document.title, document.kind, document.law, document.date, document.date_word, document.note))
        for where, heading, text, table in stored_passages(document):
            n += 1
            number = where.split()[-1].upper() if where and "," not in where else ""
            db.execute("INSERT INTO passage VALUES (?, ?, ?, ?, ?, ?, ?)", (n, d, where, number, heading, text, int(table)))
            db.execute("INSERT INTO words (rowid, heading, body, title) VALUES (?, ?, ?, ?)", (n, f"{where} {heading}", text, f"{document.title} {document.about}"))
    db.execute("INSERT INTO stamp VALUES (?)", (stamp(),))
    db.commit()
    db.close()
    part.replace(to)
    return n


_opened: Optional[sqlite3.Connection] = None
_lock = threading.RLock()


def _reads(path: Path) -> Optional[sqlite3.Connection]:
    if not path.exists():
        return None
    db = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True, check_same_thread=False)
    try:
        said = db.execute("SELECT said FROM stamp").fetchone()[0]
    except sqlite3.DatabaseError:
        # Another version's file, or a broken one: it says nothing we know, so the caller builds it again.
        said = None
    if said == stamp():
        return db
    db.close()
    return None


def _index() -> sqlite3.Connection:
    """The index, opened once: the one built into the image, else one built now in this machine's temporary folder."""
    global _opened
    with _lock:
        if _opened is None:
            mine = Path(tempfile.gettempdir()) / f"law-index-{stamp()[:16]}.sqlite"
            _opened = _reads(BUILT) or _reads(mine)
            if _opened is None:
                build(mine)
                _opened = _reads(mine)
            if _opened is None:
                raise RuntimeError("the index of the stored law could not be opened")
        return _opened


# ── the question ─────────────────────────────────────────────────────────────

_LITTLE = set("""a an the of and or to in on at by for from with without is are was were be been being do does did done can could may might must shall should will would what which who whom whose when where why how
i we you he she it they my our your his her its their me us him them this that these those there here if then than as so not no nor any all some each every other such only also too very just much many more
most less least about into over under again give tell say please explain know want need get got make made go going per vs there's what's client client's clients case rule section act law legal provision under
years year month today now new old rate rates applicable apply applies allowed say says""".split())

#: What a CA types, and the words the law uses for it.
_ALSO = {
    "itc": "input tax credit", "tds": "deduction tax source deduct", "tcs": "collection tax source collect", "hra": "house rent allowance", "lta": "leave travel concession", "pf": "provident fund", "epf": "provident fund",
    "esi": "state insurance", "esic": "state insurance", "eps": "pension", "nps": "pension scheme", "rcm": "reverse charge", "agm": "annual general meeting", "huf": "hindu undivided family", "msme": "micro small enterprise",
    "ltcg": "long-term capital gain", "stcg": "short-term capital gain", "mat": "minimum alternate tax book profit", "amt": "alternate minimum tax", "dsc": "digital signature", "poS": "place supply", "pos": "place of supply",
    "roc": "registrar", "vat": "tax", "cii": "cost inflation index", "ptec": "profession", "pt": "profession tax", "lut": "letter undertaking", "ewb": "e-way bill", "eway": "e-way bill", "einvoice": "invoice reference number",
    "irn": "invoice reference number", "qrmp": "quarter furnish", "rebate": "rebate", "surcharge": "surcharge", "dpdp": "personal data", "din": "director identification number", "kyc": "know customer", "sbi": "state bank",
    "deadline": "on or before period", "due": "on or before within", "salary": "salaries", "firm": "firm", "penalty": "penalty", "fine": "penalty", "interest": "interest", "mapping": "", "refund": "refund", "bonus": "bonus",
    "gratuity": "gratuity", "invoice": "invoice", "limit": "exceed", "threshold": "exceed", "minimum": "minimum", "maximum": "exceed", "late": "delay", "deposit": "paid credit", "form": "form",
}

#: Which law a question is about, by its words.
_LAWS = (
    ("gst", r"\b(c?i?s?gst\w*|gstr\w*|itc|input tax|e-?invoic\w*|e-?way|irn|reverse charge|rcm|composition (?:dealer|scheme|levy)|place of supply|hsn|credit note|debit note|qrmp|cess|isd|lut|tax invoice|job.?work\w*)\b"),
    ("it", r"\b(income.?tax|tds|tcs|itr|deduct\w*|assessee|assessment year|tax year|hra|huf|capital gains?|advance tax|slab|rebate|depreciation|presumptive|tax audit|80[a-z]+|115bac|44a[a-z]+|19[2-6][a-z]*|form 1[0-9]\w*|pan|book profit|regime|inflation index|house rent|revised return|belated return)\b"),
    ("company", r"\b(compan(?:y|ies)|directors?|agm|annual general|aoc|mgt|roc|caro|csr|useful li(?:fe|ves)|schedule iii?|auditor'?s report|registrar|din|board)\b"),
    ("firm", r"\b(llp|limited liability|partnership|partners?)\b"),
    ("labour", r"\b(epf|pf|provident|esi\w*|gratuity|bonus|wages?|overtime|leave|labour|employees?|employer|pension|retrench\w*|maternity|contract labour)\b"),
    ("msme", r"\b(msmed?|udyam|micro|small enterprise)\b"),
    ("data", r"\b(dpdp|personal data|data (?:fiduciary|principal|breach)|privacy|consent)\b"),
    ("customs", r"\b(customs?|bill of entry|import duty|imported?)\b"),
    ("as", r"\b(accounting standards?|as[ -]?\d+|inventories|cash flow statement)\b"),
    ("pmla", r"\b(pmla|money.?laundering|beneficial owner)\b"),
    ("treaty", r"\b(dtaa|treaty|singapore|uae|emirates|permanent establishment|double tax)\b"),
    ("pt", r"\b(profession(?:al)? tax|pt)\b"),
)
_NAMED = re.compile(r"\b(?:sections?|sec\.?|s\.|ss\.|rules?|article|regulation|u/s|para(?:graph)?)\s*(\d{1,3}(?:-?[A-Z]{1,5})?)\b|(?<![\w/.-])(\d{2,3}-?[A-Z]{1,5})\b", re.I)


def words_of(question: str) -> list[list[str]]:
    """The question's own words, each with the words the law uses for it."""
    out, seen = [], set()
    for word in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", question.lower()):
        if word in _LITTLE or word in seen or (len(word) < 2 and not word.isdigit()):
            continue
        seen.add(word)
        out.append([word, *[w for w in _ALSO.get(word, "").split() if w != word]])
    return out


def laws_of(question: str) -> set[str]:
    said = question.lower()
    return {law for law, pattern in _LAWS if re.search(pattern, said)}


def named_in(question: str) -> list[str]:
    """The provisions a question names, as the index writes them: "16(4)" is 16, "194c" is 194C."""
    found = [(a or b).upper() for a, b in _NAMED.findall(question)]
    return list(dict.fromkeys(f for f in found if a_number(f)))


def a_number(said: str) -> bool:
    return bool(re.fullmatch(r"\d{1,3}(?:-?[A-Z]{1,5})?", said)) and not re.fullmatch(r"\d{2,3}(ST|ND|RD|TH|CR|K|L|LAKH|MM|KG|DAYS?)", said)


def _about(law: str, asked: set[str]) -> bool:
    return law in asked or law in ("it61", "it25") and "it" in asked


def _met(words: list[list[str]], text: str) -> float:
    """The share of the question's words the passage holds, in either form."""
    if not words:
        return 0.0
    said = f" {text.lower()} "
    return sum(1 for group in words if any(re.search(rf"\W{re.escape(_stem(w))}", said) for w in group)) / len(words)


def _stem(word: str) -> str:
    return re.sub(r"(?:ing|ed|es|s|ion|ions)$", "", word) if len(word) > 5 else word


#: A question about the practice's own work or this software, which no law answers.
_NOT_THE_LAW = re.compile(
    r"\b(this|the) (software|app|application|screen|product|platform)\b|\bpracticesync\b|\bhow (do|can|to) (i |we )?(add|create|open|find|see|delete|import|export|upload|download|change|edit|print|invite)\b"
    r"|\b(my|our|which|all|among|across) (the )?clients?\b", re.I)


#: What somebody asks a law for, and not a client's books: a rate, a limit, a day, a duty or a consequence.
_ASKS_A_RULE = re.compile(
    r"\b(section|rule|act|law|legal|notification|circular|rate|rates|limit|threshold|penalt\w*|late fee|fine|exempt\w*|deductib\w*|deduction|allowed|allowable|applicable|applicability|eligib\w*|mandatory|compulsory"
    r"|payable|liable|taxable|taxed|chargeable|levied|leviable|charged|must|need|needs|required|requirement|conditions?|valid\w*|definition|define|meaning|treatment|valuation|valued|recogni[sz]\w*|useful li(?:fe|ves)|schedule|standards?|as[ -]?\d{1,2}|provisions?|due dates?|last date|time limit|due by|how (?:many|long|soon)|when (?:is|are|must|should|do|does)|can|who|which)\b", re.I)
#: Its own figures, which the books answer.
_ASKS_THE_BOOKS = re.compile(r"\b(this client|their|its)\b.*\b(profit|sales|turnover|balance|liabilit\w*|payable|receivables?|outstanding|dues|owes?|paid|pending|filed|status)\b"
                             r"|\b(profit|sales|turnover|balance|liabilit\w*|receivables?|outstanding|dues|pending|status)\b.*\b(this client|this month|this quarter|this year|last month|last quarter|so far|to date)\b", re.I)


def is_a_question_of_law(question: str) -> bool:
    """Whether an answer to it should have a law's words under it. A provision named, or a subject of the index at the back, is enough; else a law's own words AND a rule asked for."""
    if named_in(question):
        return True
    if _NOT_THE_LAW.search(question) or _ASKS_THE_BOOKS.search(question):
        return False
    return any(s.asked.search(question) for s in subjects()) or bool(laws_of(question) and _ASKS_A_RULE.search(question))


def find(question: str, at_most: int = AT_MOST) -> list[Found]:
    """The passages that bear on the question, the nearest first, or none."""
    words, asked, named = words_of(question), laws_of(question), named_in(question)
    if not is_a_question_of_law(question):
        return []
    fits = [s for s in subjects() if s.asked.search(question)]
    with _lock:
        ranked = _ranked(_index(), question, words, asked, named, fits)
    return _a_few(ranked, at_most)


def _ranked(db: sqlite3.Connection, question: str, words: list[list[str]], asked: set[str], named: list[str], fits: list[Subject]) -> list[tuple[float, Found]]:
    scores: dict[int, float] = {}
    if words:
        quoted = " OR ".join(f'"{w}"' for w in dict.fromkeys(w for group in words for w in group))
        for rowid, rank in db.execute("SELECT rowid, bm25(words, 3.0, 1.0, 1.5) FROM words WHERE words MATCH ? ORDER BY bm25(words, 3.0, 1.0, 1.5) LIMIT 400", (quoted,)):
            scores[rowid] = -rank
    ids = {row[0] for number in named for row in db.execute("SELECT id FROM passage WHERE number = ?", (number,))}
    pointed = _pointed_at(db, fits)
    if not scores and not ids and not pointed:
        return []
    top = max(scores.values(), default=1.0)
    ranked = []
    for rowid in scores.keys() | ids | pointed.keys():
        found, about = _read(db, rowid)
        met = _met(words, f"{found.where} {found.heading} {found.text} {about}")
        is_named = rowid in ids and (not asked or _about(found.law, asked))
        if met < LEAST_MET and not is_named and rowid not in pointed:
            continue
        score = (scores.get(rowid, 0.0) / top) * (0.4 + met)
        score *= 1.0 if not asked else 1.35 if _about(found.law, asked) else 0.45
        score *= 0.8 if found.note.startswith("Replaced") else 0.9 if found.law == "it61" else 1.0
        ranked.append((score + (1.2 if is_named else 0.0) + pointed.get(rowid, 0.0), found))
    ranked.sort(key=lambda r: (-r[0], r[1].id))
    return ranked


def _pointed_at(db: sqlite3.Connection, fits: list[Subject]) -> dict[int, float]:
    """{passage: how much it is worth that the index at the back points at it}. The first line that fits is the nearest."""
    out: dict[int, float] = {}
    for n, subject in enumerate(fits):
        for (rowid,) in db.execute("SELECT p.id FROM passage p JOIN document d ON d.id = p.document WHERE substr(d.title, 1, ?) = ? AND (? = '' OR p.number = ? OR p.place = ?)",
                                   (len(subject.title), subject.title, subject.number, subject.number, subject.number)):
            out.setdefault(rowid, max(1.3 - 0.05 * n, 0.9))
    return out


def _read(db: sqlite3.Connection, rowid: int) -> tuple[Found, str]:
    id_, title, kind, law, day, word, note, place, heading, body, table = db.execute(
        "SELECT p.id, d.title, d.kind, d.law, d.date, d.date_word, d.note, p.place, p.heading, p.body, p.is_table FROM passage p JOIN document d ON d.id = p.document WHERE p.id = ?", (rowid,)).fetchone()
    return Found(id_, title, kind, law, day, word, note, place, heading, body, bool(table)), title


def _a_few(ranked: Iterable[tuple[float, Found]], at_most: int) -> list[Found]:
    """The best, with at most two of one provision, so one long section does not fill the answer. The rules of the Centre and of a State say one thing in one numbering, so they are one provision here."""
    out: list[Found] = []
    of_one: dict[tuple[str, str], int] = {}
    for _score, found in ranked:
        key = (re.sub(r"^(Central|Maharashtra) ", "", found.title), found.where or found.heading)
        if of_one.get(key, 0) >= 2:
            continue
        of_one[key] = of_one.get(key, 0) + 1
        out.append(found)
        if len(out) == at_most:
            break
    return out
