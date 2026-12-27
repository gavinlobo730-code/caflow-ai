"""
Reading many IRNs out of one file, and finding the document each belongs to (POST-B-117).

THE OWNER'S DECISION (5-12-2026): a CA who generates IRNs in another tool may bring them in from its file in one step.

WHY THE MATCH IS NOT A GUESS
    An IRN is the SHA-256 hash of the supplier's GSTIN, the financial year of the document's date, the document type (INV, CRN, DBN) and
    its number (docs/compliance/sources/e-invoice/generate-irn-api-and-validations.txt names the four). The text gives them in another
    order than they are joined in, so the order was settled against the portal's own sample (sample-signed-invoice-decoded.json): the
    four joined as GSTIN, year ("2020-21"), type, number give that invoice's IRN exactly, and no other order of them does. So the IRN
    of every document in the books can be worked out, and one in a file belongs to a document only if it IS that document's IRN. A
    number that is the same on two clients, or a typing slip, cannot attach it to the wrong one.

    A document number is tried as it is written and in capitals.

WHAT IT READS, AND WHY NO LAYOUT IS NEEDED
    * JSON: every object, however deep, that carries `Irn`, with `AckNo`, `AckDt`, `Status` and `SignedQRCode` beside it (the response
      the same source documents).
    * CSV and Excel: one row per IRN. The column of IRNs is found by what is in it (64 hexadecimal characters); the acknowledgement
      number and date by their headings, or as the CA points. The bulk tool's own layout is not among the stored texts, so nothing here
      claims to know it: a column that was not found is asked for, never assumed.

WHAT IT DOES NOT DO
    It checks no digital signature and reaches no portal: the file is what the CA's own tool gave. A self-invoice under section 31(3)(f)
    is not matched, because whose GSTIN is the supplier's there (the client buys from an unregistered person) is not settled by a text.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from core.ist_clock import ist_fy_label, portal_day
from domain.spreadsheet_cells import parse_cell_date

#: The IRP's document types for the documents this product issues to a customer.
DOCUMENT_TYPES = {"invoice": "INV", "credit_note": "CRN", "debit_note": "DBN"}
#: One file's IRNs. A month of a client above the e-invoice limit is well inside it, and a preview has to be read by a person.
MAX_ROWS = 2000

_IRN = re.compile(r"[0-9a-f]{64}")
_ACK = re.compile(r"[0-9]{6,20}")


class UnreadableFile(ValueError):
    """The file holds no IRN this can read, in a sentence for the CA."""


@dataclass
class Imported:
    """One IRN as the file gave it. `problem` says why it cannot be recorded as it stands."""
    irn: str
    ack_number: str = ""
    ack_date: str = ""                 # the day, ISO
    cancelled: bool = False
    qr_data: Optional[str] = None
    value_paise: Optional[int] = None  # the invoice value in the signed QR, where the file carries one
    where: str = ""                    # "row 4", or "item 2" in a JSON file

    @property
    def problem(self) -> Optional[str]:
        missing = [w for w, v in (("acknowledgement number", self.ack_number), ("acknowledgement date", self.ack_date)) if not v]
        return f"The file gives no {' or '.join(missing)} for this IRN." if missing else None


@dataclass
class FileRead:
    rows: list = field(default_factory=list)
    #: For a table: its headings and which column each fact was read from (an index, or None where it was not found).
    headings: list = field(default_factory=list)
    columns: Optional[dict] = None


def irn_of(gstin: str, day: Any, document_type: str, number: str) -> str:
    """The IRN the portal gives a document: see the module's note for the order and where it comes from."""
    joined = f"{(gstin or '').strip()}{ist_fy_label(str(day)[:10])}{document_type}{(number or '').strip()}"
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def irns_of(gstins: Iterable[str], day: Any, kind: str, number: str) -> set:
    """Every IRN a document of the books could carry: under each registration the client holds, its number as written and in capitals."""
    return {irn_of(g, day, DOCUMENT_TYPES[kind], n) for g in gstins if g for n in {number or "", (number or "").upper()} if n.strip()}


# ── Reading ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def read_file(name: str, content: bytes, columns: Optional[dict] = None) -> FileRead:
    """Every IRN in the file. `columns` is the CA's answer for a table: {"ack_number": 3, "ack_date": 4}."""
    kind = (name or "").lower().rsplit(".", 1)[-1]
    if kind == "json":
        out = _from_json(content)
    else:
        out = _from_table(_table(kind, content), columns or {})
    if not out.rows:
        raise UnreadableFile("No IRN was found in this file. An IRN is 64 letters and digits, 0 to 9 and a to f.")
    if len(out.rows) > MAX_ROWS:
        raise UnreadableFile(f"This file holds {len(out.rows)} IRNs and one import takes {MAX_ROWS}. Split the file and import each part.")
    return out


def _from_json(content: bytes) -> FileRead:
    try:
        data = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as e:
        raise UnreadableFile("This file is not readable as JSON.") from e
    out = FileRead()
    for i, item in enumerate(_objects_with_an_irn(data), start=1):
        out.rows.append(_from_object(item, f"item {i}"))
    return out


def _objects_with_an_irn(data: Any) -> Iterable[dict]:
    """Every object that carries an Irn of its own, outermost first; what is inside one of them is its detail and is not another."""
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            low = {str(k).lower(): v for k, v in node.items()}
            if _IRN.fullmatch(str(low.get("irn") or "").strip().lower()):
                yield low
                continue
            stack.extend(reversed(list(node.values())))
        elif isinstance(node, list):
            stack.extend(reversed(node))


def _from_object(low: dict, where: str) -> Imported:
    qr = str(low.get("signedqrcode") or "").strip() or None
    return Imported(irn=str(low["irn"]).strip().lower(), ack_number=_ack(low.get("ackno")), ack_date=_day(low.get("ackdt")),
                    cancelled=str(low.get("status") or "").strip().upper() == "CNL", qr_data=qr,
                    value_paise=value_in_qr(qr), where=where)


def _table(kind: str, content: bytes) -> list:
    if kind in ("xlsx", "xlsm"):
        from openpyxl import load_workbook
        try:
            rows = [list(r) for r in load_workbook(io.BytesIO(content), read_only=True, data_only=True).active.iter_rows(values_only=True)]
        except Exception as e:
            raise UnreadableFile("This file is not a readable Excel workbook.") from e
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("latin-1", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))
    return [r for r in rows if any(c is not None and str(c).strip() for c in r)]


def _from_table(rows: list, chosen: dict) -> FileRead:
    irn_at = _column_of_irns(rows)
    if irn_at is None:
        return FileRead()
    first = next(i for i, r in enumerate(rows) if _is_irn(r, irn_at))
    head = rows[first - 1] if first else []
    width = max(len(r) for r in rows)
    headings = [str(head[c]).strip() if c < len(head) and head[c] is not None else "" for c in range(width)]
    at = {"irn": irn_at,
          "ack_number": _chosen(chosen, "ack_number", width, _heading(headings, "ack", "no")),
          "ack_date": _chosen(chosen, "ack_date", width, _heading(headings, "ack", "da", "dt")),
          "qr": _heading(headings, "qr"), "status": _heading(headings, "status")}
    out = FileRead(headings=[h or f"Column {c + 1}" for c, h in enumerate(headings)], columns=at)
    for n, row in enumerate(rows[first:], start=first + 1):
        if not _is_irn(row, irn_at):
            continue
        qr = str(_cell(row, at["qr"]) or "").strip() or None
        out.rows.append(Imported(
            irn=str(row[irn_at]).strip().lower(), ack_number=_ack(_cell(row, at["ack_number"])), ack_date=_day(_cell(row, at["ack_date"])),
            cancelled=str(_cell(row, at["status"]) or "").strip().upper() in ("CNL", "CANCELLED"), qr_data=qr if qr and qr.count(".") == 2 else None,
            value_paise=value_in_qr(qr), where=f"row {n}"))
    return out


def _cell(row: list, at: Optional[int]) -> Any:
    return row[at] if at is not None and at < len(row) else None


def _is_irn(row: list, at: int) -> bool:
    return bool(_IRN.fullmatch(str(_cell(row, at) or "").strip().lower()))


def _column_of_irns(rows: list) -> Optional[int]:
    counts: dict = {}
    for r in rows:
        for c in range(len(r)):
            if _is_irn(r, c):
                counts[c] = counts.get(c, 0) + 1
    return max(sorted(counts), key=lambda c: counts[c]) if counts else None


def _heading(headings: list, first: str, *then: str) -> Optional[int]:
    """The one column whose heading holds `first` and, where given, any of `then`. Two such columns are no answer: the CA is asked."""
    words = [re.sub(r"[^a-z]", "", h.lower().replace("acknowledgement", "ack").replace("acknowledgment", "ack")) for h in headings]
    hits = [c for c, w in enumerate(words) if first in w and (not then or any(t in w.replace(first, "", 1) for t in then))]
    return hits[0] if len(hits) == 1 else None


def _chosen(chosen: dict, key: str, width: int, found: Optional[int]) -> Optional[int]:
    at = chosen.get(key)
    return at if isinstance(at, int) and 0 <= at < width else found


def _ack(value: Any) -> str:
    """The acknowledgement number as digits. Excel keeps fifteen digits of a number, which is what these have; a value it rewrote as
    1.12E+14 is not one and is left empty, which the row then says."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value if value is not None else "").strip().lstrip("'")
    return text if _ACK.fullmatch(text) else ""


def _day(value: Any) -> str:
    """The day the portal printed, ISO. Its response writes yyyy-MM-dd HH:mm:ss; a spreadsheet's cell is read by the one reader of a
    typed date (day first, a two-digit year refused)."""
    if isinstance(value, str):
        parts = value.split()
        value = value.strip() if portal_day(value) else (parts[0] if parts else "")
    day = portal_day(value) or parse_cell_date(value)
    return day.isoformat() if day else ""


def value_in_qr(qr: Optional[str]) -> Optional[int]:
    """The invoice value inside a signed QR (a JSON Web Token whose middle part holds it), in paise; None where it cannot be read.
    The signature is not checked, so this is what the file says and not a proof."""
    parts = (qr or "").split(".")
    if len(parts) != 3:
        return None
    try:
        body = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        inner = body.get("data", body)
        inner = json.loads(inner) if isinstance(inner, str) else inner
        from decimal import Decimal
        return int((Decimal(str(inner["TotInvVal"])) * 100).to_integral_value())
    except Exception:                                                       # noqa: BLE001 - a QR that cannot be read is no value
        return None


# ── Deciding ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

WORDS = {"invoice": "invoice", "credit_note": "credit note", "debit_note": "debit note"}

NO_DOCUMENT = ("No issued invoice, credit note or debit note of this client gives this IRN. It is worked out from the GSTIN, the financial year, "
               "the document type and the number, so check those four, or whether the document is in another client's books.")
CANCELLED_IN_FILE = "The file says this IRN was cancelled, so it is not recorded as live."
CANCELLED_HERE = "This IRN is recorded here as cancelled, so it is not recorded as live again. If it was not cancelled on the portal, correct that record first."
TWICE = "This IRN is in the file more than once. The first is used."


def decide(imported: Imported, document: Optional[dict], record: Optional[dict], seen: bool) -> tuple[str, str]:
    """(state, sentence) for one IRN: "ready" is the only state that is recorded.

    `document` is the one whose IRN this is, `record` its live e-invoice record (a draft, or one with an IRN), or where it has none the one whose IRN was
    cancelled: a document has one IRN for ever, so a file made before the cancellation would bring it back to life (POST-A-932)."""
    if seen:
        return "repeated", TWICE
    if document is None:
        return "no_document", NO_DOCUMENT
    word = WORDS[document["kind"]]
    if imported.cancelled:
        return "cancelled", CANCELLED_IN_FILE
    if document["status"] in ("draft", "cancelled"):
        return "not_issued", f"This {word} is {'a draft' if document['status'] == 'draft' else 'cancelled'} in the books, so no IRN is recorded for it."
    if record and record.get("irn"):
        if record.get("status") == "cancelled":
            return "cancelled", CANCELLED_HERE
        if str(record["irn"]).strip().lower() == imported.irn:
            return "already", f"This IRN is already recorded on the {word}."
        return "other_irn", f"The {word} already carries a different IRN. Look at it before anything is changed."
    if imported.problem:
        return "incomplete", imported.problem
    return "ready", f"Will be recorded on the {word}."


def value_note(imported: Imported, document: Optional[dict]) -> Optional[str]:
    """Where the file carries the value the IRN was taken for and it is not the document's, say both."""
    if document is None or imported.value_paise is None or imported.value_paise == int(document["total_paise"] or 0):
        return None
    from domain.money_sentence import rupee_text
    return (f"The IRN was taken for {rupee_text(imported.value_paise)} and the {WORDS[document['kind']]} in the books is for "
            f"{rupee_text(int(document['total_paise'] or 0))}.")
