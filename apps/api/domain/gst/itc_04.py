"""
FORM GST ITC-04 — goods sent to a job worker and received back (GST-30).

WHAT WAS MISSING

    `delivery_challan.py` has tracked job-work challans, and the CGST §143 clock
    on them, since migration 392 — and named ITC-04 without building it: its
    `itc_04_period` returns a refusal and a pair of sentences. A manufacturer
    client who sends material out for job work therefore had the challans
    entered and the statement Rule 45(3) requires the principal to furnish typed
    out again by hand from them.

    A SECOND GAP SAT UNDERNEATH THE FIRST. A challan recorded ONE fact about the
    goods coming back — `received_back_on`, a single date for the whole challan.
    Job work is routinely returned in lots, and the ITC-04 form itself is built
    around that (a row per return, against the original challan), so "one
    challan sent, part returned" could not be recorded at all. Migration 462
    adds the returns; this module reads them.

WHAT THIS DOES

    It derives, from challans already entered, the rows the statement asks for
    and what is still with the job worker, and shows what the §143 clock says
    about the BALANCE. It reports. Nothing is filed and nothing is posted —
    ITC-04 is furnished on the GST portal by the principal.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.

        Table 4   goods sent to a job worker: one row per challan line
        Table 5A  goods received back from a job worker: one row per return
        Table 5B  goods received back from another job worker (POST-C-043)
        Table 5C  goods supplied from a job worker's premises (POST-C-043)
        balance   per challan line: sent, returned, still outstanding, and the
                  s.143 date the outstanding part is running towards

WHICH PERIOD APPLIES IS THE SERVICE'S, FROM THE RULE AND THE TURNOVER RECORDED

    Rule 45(3) was read on 05-12-2026 (POST-A-631) with its Explanation and
    Notification 35/2021-Central Tax: from 01-10-2021 the "specified period" is six
    months where the principal's aggregate turnover in the preceding financial year
    exceeds five crore rupees and the financial year otherwise, due on the 25th of
    the month after it; before that the text said "a quarter".
    `delivery_challan.itc_04_period` holds that reading and
    `services/itc_04_service` asks it with the turnover recorded on
    `client_gst_turnover`, refusing to choose while none is recorded (an unrecorded
    turnover is not nil). `windows_for` lays out the windows of every cadence the
    rule has had — quarterly (the 2017 text), half-yearly and annual — each with its
    own due date, so a period under any of them can be opened.

⚠️  GRADING. The cadences and the due date are read (above; the consolidated
    Rules run to 26-12-2022 and later amendments have not all been read, which the
    answer says). The form, as substituted by Notification 39/2018-Central Tax, and
    GSTN's ITC-04 Offline Tool v2.15 were read on 22-12-2026 (POST-A-432,
    POST-A-765), so `VERIFIED` is True. The two letter the parts of Table 5
    differently: the printed form leaves the first part unlettered and calls the
    next two (A) and (B), while its own instructions name (A), (B) and (C), and
    the portal and the tool say 5A, 5B and 5C. This module uses the portal's and
    `FORM_NUMBERING` says so on every answer.
    `tests/test_itc_04_is_derived_from_the_challans_already_entered.py` pins
    each so a later correction is deliberate. The arithmetic is not `[S]`.

WHAT IS REFUSED, AND NAMED ON THE ANSWER
    * Which cadence applies (above).
    * Goods passing from one job worker to the next. A lot says which worker the
      goods came back from (Table 5B), and the form has no table for the passage
      itself; the product records none and says so.
    * Moulds, dies, jigs, fixtures and tools. §143(1)(a) and (b) and §143(4)
      take them out of the capital goods' three years ("other than moulds and
      dies, jigs and fixtures, or tools"; read 30-11-2026; the second proviso is
      the Commissioner's extension); the form's own two types of goods do not name them,
      so which the CA reports them as is not guessed here.
    * Whether goods lost or wasted count as "received back" for §143. They are
      recorded, shown and NEVER subtracted from the balance — the larger balance
      is the direction that cannot hide a deemed supply.
    * The VALUE of a deemed supply. §143(3) and (4) fix the DAY it is deemed
      made; its value is a §15 question. The tax is worked (POST-C-043) on the
      challan's own taxable value and rate, and the answer says that is what it
      is. Which month's GSTR-1 declares it is not in Rule 45(4) and is not chosen.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from typing import Iterable, Optional

from domain.compliance import dates_in_force
from domain.compliance.due_date_extensions import CLOCK_INTEREST
from domain.day_text import day_text
from domain.gst import delivery_challan as dc
from domain.gst import late_filing
from domain.gst import uqc as _uqc
from domain.sales.line_tax import compute_line_gst

#: The form, its instructions and GSTN's own offline tool are read, and so are the cadences and due date (Rule 45(3)); see the
#: module docstring for what was read and how the parts of Table 5 are lettered.
VERIFIED = True

#: The State codes GSTN's ITC-04 Offline Tool v2.15 offers for a job worker with no GSTIN (the hidden 'master' sheet, stored as
#: gst-offline-utilities/itc-04-offline-utility-v2.15-states-tables-and-instructions.txt). It holds 97 (Other Territory) and the
#: old 25 (Daman & Diu), and has neither 96 (outside India) nor 28 (Andhra Pradesh before its division).
FORM_STATE_CODES = frozenset(f"{n:02d}" for n in range(1, 39) if n != 28) | {"97"}

#: The two job-work statuses a challan can be in once it has actually left.
#: A draft has not been issued and a cancelled one never moved goods.
SENT_STATUSES = ("issued", "received_back")

QUARTERLY = "quarterly"
HALF_YEARLY = "half_yearly"
ANNUAL = "annual"

#: The readings, in the order they are shown. Half-yearly and annual are the two
#: `delivery_challan.ITC_04_READINGS` already holds. Quarterly is the cadence of
#: Rule 45(3)'s 2017 text and is shown because a statement for a period under it
#: is still furnished on it — the fork shape, and the PERIOD (with the turnover recorded) decides which applies, in
#: `delivery_challan.itc_04_period`. Read in Rule 45(3) and Notification 35/2021-Central Tax.
CADENCES = (
    (QUARTERLY, "Quarterly — the 2017 text of Rule 45(3)"),
    (HALF_YEARLY, "Half-yearly — where the preceding year's turnover is above the limit"),
    (ANNUAL, "Annually — where it is at or below the limit"),
)

#: The form's tables, named as the portal and its offline tool name them.
TABLE_4 = "Table 4 — goods sent to a job worker"
TABLE_5A = "Table 5A — goods received back from a job worker"

TABLE_5B = "Table 5B — goods received back from another job worker"
TABLE_5C = "Table 5C — goods supplied from a job worker's premises"

#: What a lot records about goods sent for job work (migration 914), and the table of the form it belongs in.
LOT_SAME_WORKER = "back_from_the_same_worker"
LOT_OTHER_WORKER = "back_from_another_worker"
LOT_SUPPLIED = "supplied_from_the_premises"
LOT_KINDS = (LOT_SAME_WORKER, LOT_OTHER_WORKER, LOT_SUPPLIED)

BETWEEN_JOB_WORKERS = (
    "Goods passing from one job worker to another are not recorded here, and the "
    "form has no table for them. Table 5B has a row only where a lot says the "
    "goods came back from another job worker."
)
#: CGST s.143(1), first proviso, read 26-12-2026 in the stored Act.
SUPPLY_FROM_AN_UNREGISTERED_WORKERS_PREMISES = (
    "The job worker has no GSTIN recorded. CGST s.143(1) lets goods be supplied from a job worker's place of business only where "
    "the principal has declared that place as an additional place of business, unless the job worker is registered or the goods are "
    "ones the Commissioner has notified. Check the client's registration."
)
FORM_NUMBERING = (
    "The tables are named as the GST portal and its ITC-04 offline tool name "
    "them. The printed form letters the parts of Table 5 differently: it leaves "
    "the first part (goods received back from the same job worker) without a "
    "letter and calls the next two (A) and (B), where the portal says 5B and 5C. "
    "The tool takes a quantity to two decimal places."
)
WASTE_IS_NOT_SUBTRACTED = (
    "Losses and wastes are recorded and shown, but are NOT subtracted from what "
    "is outstanding. Whether scrap counts as 'received back' for CGST s.143 is a "
    "judgement this product does not take, and the larger balance is the "
    "direction that cannot hide a deemed supply."
)
#: CGST s.143(3) and (4) with Rule 45(4), read 26-12-2026 in the stored Act and Rules.
TAX_ON_DEEMED_SUPPLY_BASIS = (
    "Goods not back, and not supplied, within the period are treated as supplied to the job worker on the day they were sent out "
    "(CGST s.143(3) and (4)), and Rule 45(4) has that supply declared in GSTR-1 and the tax paid with interest. The tax here is "
    "worked on the challan's own taxable value and GST rate. The value of the supply is a question for s.15 and may differ. The "
    "rule does not say which month's GSTR-1 declares it, so that is not chosen, and the GSTR-1 and GSTR-3B built here do not carry it."
)
RATE_NOT_HELD = (
    "The challan holds no GST rate for {what}. Table 4 asks for one, so type the rate in when the statement is keyed. "
    "A challan entered before the product kept the rate shows none, whatever was typed on it."
)
MOULDS_NOT_NAMED_BY_THE_FORM = (
    "Moulds, dies, jigs, fixtures and tools are outside the three-year period "
    "CGST s.143(1)(a) and (b) and s.143(4) set for capital goods, and the "
    "form's two types of goods do not name them. Which type the CA reports "
    "them as is not guessed here."
)
NOTHING_IS_FILED = (
    "ITC-04 is furnished on the GST portal by the principal. This reports the "
    "figures from the challans entered; it files nothing and posts nothing."
)


def _d(value) -> Decimal:
    try:
        return Decimal(str(value if value is not None else 0))
    except (InvalidOperation, ValueError):
        return Decimal(0)


def _iso(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        # Not a date. A DATE or timestamp column always reads back as ISO text, so a stored one never lands here: this is an absent value or text that
        # was never a date, and None says there is none.
        return None


def _qty(value: Decimal) -> str:
    """A quantity as the column keeps it — three decimals, as TEXT, never a
    float: a quantity turned into one is how a register stops footing."""
    return f"{value:.3f}"


# ── The windows ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Window:
    cadence: str
    key: str
    label: str
    start: str
    end: str
    due_date: str

    def as_dict(self) -> dict:
        return {"cadence": self.cadence, "key": self.key, "label": self.label,
                "start": self.start, "end": self.end, "due_date": self.due_date}

    def contains(self, day: Optional[str]) -> bool:
        return bool(day) and self.start <= str(day)[:10] <= self.end


def _due_after(end: str) -> str:
    """The 25th of the month AFTER the window's last month (Rule 45(3): "on or before the twenty-fifth day of the month
    succeeding the said period"; read 05-12-2026).

    One rule for all three readings: the half-year ending 30 September is due on
    25 October, the one ending 31 March on 25 April, the year on 25 April, and
    each quarter on the 25th after it closes (25 Jul, 25 Oct, 25 Jan, 25 Apr).
    """
    y, m = int(end[:4]), int(end[5:7])
    y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y:04d}-{m:02d}-25"


def windows_for(financial_year: str) -> dict[str, list[Window]]:
    """Every window of every reading for one financial year, none chosen."""
    from core.ist_clock import fy_bounds, fy_quarters
    start, end = fy_bounds(financial_year)
    quarters = fy_quarters(financial_year)
    out: dict[str, list[Window]] = {
        QUARTERLY: [Window(QUARTERLY, f"{financial_year}:{q}", f"{q} {financial_year}",
                           s, e, _due_after(e)) for q, s, e in quarters],
        HALF_YEARLY: [],
        ANNUAL: [Window(ANNUAL, f"{financial_year}:FY", f"FY {financial_year}",
                        start, end, _due_after(end))],
    }
    # A half-year is two whole quarters, so its bounds are read off the quarters
    # rather than restating September.
    out[HALF_YEARLY] = [
        Window(HALF_YEARLY, f"{financial_year}:H1", f"April to September {financial_year}",
               quarters[0][1], quarters[1][2], _due_after(quarters[1][2])),
        Window(HALF_YEARLY, f"{financial_year}:H2", f"October to March {financial_year}",
               quarters[2][1], quarters[3][2], _due_after(quarters[3][2])),
    ]
    return out


def find_window(financial_year: str, key: str) -> Optional[Window]:
    for ws in windows_for(financial_year).values():
        for w in ws:
            if w.key == key:
                return w
    return None


# ── Reading a challan ────────────────────────────────────────────────────────

def is_job_work_sent(ch: dict) -> bool:
    return (str(ch.get("reason")) == dc.REASON_JOB_WORK
            and str(ch.get("status")) in SENT_STATUSES)


def _job_worker(ch: dict) -> dict:
    gstin = (ch.get("consignee_gstin") or "").strip().upper() or None
    state = (ch.get("place_of_supply") or "").strip() or (gstin[:2] if gstin else None)
    return {"name": ch.get("consignee_name"), "gstin": gstin,
            "state_code": None if gstin else state,
            "identified": bool(gstin or state)}


def _state_the_form_does_not_offer(worker: dict) -> Optional[str]:
    """Why the recorded State cannot be keyed as it stands, or None (POST-A-432).

    The form's column asks for "GSTIN / State in case of unregistered job worker" and its instructions say nothing more, so
    what it takes is what GSTN's own tool offers. CGST s.143 speaks of sending goods to "a job worker" and does not say
    whether one outside India is meant; that is said to the CA and not decided here."""
    code = worker["state_code"]
    if worker["gstin"] or not code or code in FORM_STATE_CODES:
        return None
    if code == "96":
        return ("The place recorded for the job worker is outside India (96), and GSTN's ITC-04 tool offers no such entry: its list "
                "holds the States, the Union Territories and Other Territory. CGST s.143 does not say whether goods sent to a job "
                "worker outside India come under it. Decide whether this movement belongs on the statement before keying it.")
    if code == "28":
        return ("The State recorded for the job worker is the old code for Andhra Pradesh (28), which GSTN's ITC-04 tool does not "
                "offer. Record 37 on the challan's panel on the Delivery Challans tab.")
    return f"GSTN's ITC-04 tool offers no State with the code recorded for the job worker ({code}). Record their State on the challan's panel."


def _type_of_goods(kind: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """(the form's type, why there is none)."""
    if kind == dc.GOODS_KIND_INPUTS:
        return "Inputs", None
    if kind == dc.GOODS_KIND_CAPITAL_GOODS:
        return "Capital goods", None
    if kind == dc.GOODS_KIND_EXCLUDED:
        return None, MOULDS_NOT_NAMED_BY_THE_FORM
    return None, ("The kind of goods (inputs or capital goods) is not recorded on "
                  "this challan, and the form asks for it. Record it — it also "
                  "decides which s.143 period runs.")


def _rates(rate_percent, is_inter_state: bool) -> dict:
    """The line's rate split the way the form lays it out. The GST rate is
    carried as stored; an intra-State supply halves it between CGST and SGST
    and an inter-State one is all IGST. Strings, never floats."""
    rate = _d(rate_percent)
    if is_inter_state:
        return {"igst_rate": _rate_text(rate), "cgst_rate": "0", "sgst_rate": "0"}
    half = _rate_text(rate / 2)
    return {"igst_rate": "0", "cgst_rate": half, "sgst_rate": half}


def _rate_text(rate: Decimal) -> str:
    """A rate with no trailing zeros, so NUMERIC(5,2)'s '18.00', a driver's
    '18.0' and a fixture's '18' all read '18' and 7.5% halves to '3.75'."""
    if rate == 0:
        return "0"
    return format(rate.normalize(), "f")


def _uqc_gap(unit) -> Optional[str]:
    return _uqc.problem_with(unit)


def _lines_by_challan(lines: Iterable[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for ln in lines or []:
        out.setdefault(str(ln.get("challan_id")), []).append(ln)
    for rows in out.values():
        rows.sort(key=lambda r: (int(r.get("line_order") or 0), str(r.get("id"))))
    return out


def _returns_by_line(returns: Iterable[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in returns or []:
        out.setdefault(str(r.get("challan_line_id")), []).append(r)
    return out


# ── Table 4 ──────────────────────────────────────────────────────────────────

def table_4(challans: list[dict], lines: list[dict], window: Window) -> dict:
    """Goods sent in the window, one row per challan line."""
    by_challan = _lines_by_challan(lines)
    rows: list[dict] = []
    gaps: list[dict] = []
    for ch in sorted(challans, key=lambda c: (str(c.get("document_date")),
                                              str(c.get("document_no")))):
        if not is_job_work_sent(ch) or not window.contains(ch.get("document_date")):
            continue
        worker = _job_worker(ch)
        kind, kind_gap = _type_of_goods(ch.get("goods_kind"))
        if not worker["identified"]:
            gaps.append({"challan_no": ch.get("document_no"), "kind": "job_worker_not_identified",
                         "reason": ("Neither the job worker's GSTIN nor their State is "
                                    "recorded, and the form asks for one of them. Record the State on the "
                                    "challan's panel on the Delivery Challans tab.")})
        state_gap = _state_the_form_does_not_offer(worker)
        if state_gap:
            gaps.append({"challan_no": ch.get("document_no"), "kind": "job_worker_state_not_on_the_form",
                         "reason": state_gap})
        if kind_gap:
            gaps.append({"challan_no": ch.get("document_no"), "kind": "type_of_goods",
                         "reason": kind_gap})
        for ln in by_challan.get(str(ch.get("id")), []):
            problem = _uqc_gap(ln.get("unit"))
            if problem:
                gaps.append({"challan_no": ch.get("document_no"), "kind": "uqc",
                             "reason": problem})
            if _d(ln.get("gst_rate_percent")) <= 0:
                gaps.append({"challan_no": ch.get("document_no"), "kind": "tax_rate",
                             "reason": RATE_NOT_HELD.format(what=ln.get("description") or "a line")})
            rows.append({
                "challan_id": ch.get("id"),
                "challan_line_id": ln.get("id"),
                "job_worker": worker,
                "challan_no": ch.get("document_no"),
                "challan_date": str(ch.get("document_date"))[:10],
                "type_of_goods": kind,
                "description": ln.get("description"),
                "hsn_sac": ln.get("hsn_sac"),
                "uqc": _uqc.normalise(ln.get("unit")),
                "quantity": _qty(_d(ln.get("quantity"))),
                "taxable_value_paise": int(ln.get("taxable_amount_paise") or 0),
                **_rates(ln.get("gst_rate_percent"), bool(ch.get("is_inter_state"))),
            })
    return {"title": TABLE_4, "rows": rows, "count": len(rows),
            "taxable_value_paise": sum(r["taxable_value_paise"] for r in rows),
            "gaps": gaps}


# ── Table 5 ──────────────────────────────────────────────────────────────────

def lot_kind(r: dict) -> str:
    """Which way the lot accounts for the goods. A row with no word (a mock double, or one from before migration 914) is what every lot was then."""
    return str(r.get("lot_kind") or LOT_SAME_WORKER)


def _worker_of_the_lot(ch: dict, r: dict) -> dict:
    """The job worker a Table 5 row names: the one the lot names where it names another, and otherwise the one the goods were sent to."""
    gstin = (r.get("other_worker_gstin") or "").strip().upper() or None
    state = (r.get("other_worker_state_code") or "").strip() or None
    if not gstin and not state:
        return _job_worker(ch)
    return {"name": r.get("other_worker_name"), "gstin": gstin, "state_code": None if gstin else state, "identified": True}


def _lot_gaps(ch: dict, ln: dict, r: dict, worker: dict) -> list[dict]:
    """What the form asks of this lot and the record does not hold."""
    out: list[tuple[str, str]] = []
    state_gap = _state_the_form_does_not_offer(worker)
    if state_gap:
        out.append(("job_worker_state_not_on_the_form", state_gap))
    if lot_kind(r) == LOT_SUPPLIED:
        if not worker["gstin"]:
            out.append(("supplied_from_an_unregistered_worker", SUPPLY_FROM_AN_UNREGISTERED_WORKERS_PREMISES))
    elif not r.get("job_worker_challan_no"):
        out.append(("job_worker_challan", "The challan the job worker issued when the goods came "
                                          "back is not recorded. The form asks for its number "
                                          "and date where the job worker had to issue a fresh "
                                          "challan; otherwise the original challan's is enough."))
    if not (r.get("nature_of_job_work") or "").strip():
        out.append(("nature_of_job_work", "The nature of the job work done is not recorded."))
    problem = _uqc_gap(ln.get("unit"))
    if problem:
        out.append(("uqc", problem))
    return [{"challan_no": ch.get("document_no"), "kind": kind, "reason": reason} for kind, reason in out]


def _lot_rows(kind: str, challans: list[dict], lines: list[dict], returns: list[dict], window: Window) -> tuple[list[dict], list[dict]]:
    """The rows of one part of Table 5 and what they are missing: one row per lot of `kind` whose day falls in the window, against
    the ORIGINAL challan, which may belong to an earlier period."""
    ch_by_id = {str(c.get("id")): c for c in challans if is_job_work_sent(c)}
    ln_by_id = {str(ln.get("id")): ln for ln in lines}
    rows: list[dict] = []
    gaps: list[dict] = []
    for r in sorted(returns, key=lambda x: (str(x.get("returned_on")), str(x.get("id")))):
        ch = ch_by_id.get(str(r.get("challan_id")))
        ln = ln_by_id.get(str(r.get("challan_line_id")))
        if lot_kind(r) != kind or ch is None or ln is None or not window.contains(r.get("returned_on")):
            continue
        worker = _worker_of_the_lot(ch, r)
        gaps += _lot_gaps(ch, ln, r, worker)
        rows.append({
            "challan_id": ch.get("id"), "challan_line_id": ln.get("id"),
            # The lot's own id: the one thing a retraction names (POST-A-418). A row derived from a whole-challan return below has none.
            "lot_id": r.get("id"),
            "job_worker": worker,
            "original_challan_no": ch.get("document_no"),
            "original_challan_date": str(ch.get("document_date"))[:10],
            "job_worker_challan_no": r.get("job_worker_challan_no"),
            "job_worker_challan_date": _day_or_none(r.get("job_worker_challan_date")),
            "supply_invoice_no": r.get("supply_invoice_no"),
            "supply_invoice_date": _day_or_none(r.get("supply_invoice_date")),
            "nature_of_job_work": r.get("nature_of_job_work"),
            "returned_on": str(r.get("returned_on"))[:10],
            "description": ln.get("description"),
            "uqc": _uqc.normalise(ln.get("unit")),
            "quantity": _qty(_d(r.get("quantity_returned"))),
            "lost_or_wasted_quantity": _qty(_d(r.get("quantity_lost_or_wasted"))),
            "derived_from_whole_challan_return": False,
        })
    return rows, gaps


def _day_or_none(value) -> Optional[str]:
    return str(value)[:10] if value else None


def table_5b(challans: list[dict], lines: list[dict], returns: list[dict], window: Window) -> dict:
    """Goods received back in the window from a job worker other than the one they were sent to. The row names THAT worker."""
    rows, gaps = _lot_rows(LOT_OTHER_WORKER, challans, lines, returns, window)
    return {"title": TABLE_5B, "rows": rows, "count": len(rows), "gaps": gaps}


def table_5c(challans: list[dict], lines: list[dict], returns: list[dict], window: Window,
             invoices: Optional[Iterable[dict]] = None) -> dict:
    """Goods supplied in the window from a job worker's premises, on the principal's own invoice.

    `invoices` are the client's sales invoices carrying the numbers the lots name (`invoice_no`, `invoice_date`), or None where they
    were not read. The supply is the principal's and has to be on their GSTR-1, so a number the books do not hold is named."""
    rows, gaps = _lot_rows(LOT_SUPPLIED, challans, lines, returns, window)
    if invoices is not None:
        held = {str(i.get("invoice_no") or "").strip().upper(): _day_or_none(i.get("invoice_date")) for i in invoices}
        for r in rows:
            number = str(r["supply_invoice_no"] or "").strip()
            on = held.get(number.upper())
            if number.upper() not in held:
                gaps.append({"challan_no": r["original_challan_no"], "kind": "supply_invoice_not_in_the_books",
                             "reason": (f"No issued sales invoice numbered {number} is in this client's books. A supply from a job worker's premises is "
                                        "the client's own sale, so its invoice has to be there for GSTR-1 to carry it.")})
            elif on and r["supply_invoice_date"] and on != r["supply_invoice_date"]:
                gaps.append({"challan_no": r["original_challan_no"], "kind": "supply_invoice_date",
                             "reason": (f"Invoice {number} is dated {day_text(_iso(on))} in the books and {day_text(_iso(r['supply_invoice_date']))} on this lot.")})
    return {"title": TABLE_5C, "rows": rows, "count": len(rows), "gaps": gaps}


def table_5a(challans: list[dict], lines: list[dict], returns: list[dict],
             window: Window) -> dict:
    """Goods received back in the window from the job worker they were sent to, one row per return — against the
    ORIGINAL challan, which may belong to an earlier period."""
    ch_by_id = {str(c.get("id")): c for c in challans if is_job_work_sent(c)}
    by_challan = _lines_by_challan(lines)
    returns_by_line = _returns_by_line(returns)
    rows, gaps = _lot_rows(LOT_SAME_WORKER, challans, lines, returns, window)

    # A challan the CA marked as wholly back with `received_back_on` and no (or
    # fewer) per-line returns: the date and the fact are stated, the particulars
    # the form asks for are not. Reported, flagged and never silently dropped.
    for cid, ch in ch_by_id.items():
        back_on = ch.get("received_back_on")
        if not back_on or not window.contains(back_on):
            continue
        for ln in by_challan.get(cid, []):
            itemised = sum((_d(x.get("quantity_returned"))
                            for x in returns_by_line.get(str(ln.get("id")), [])),
                           Decimal(0))
            rest = _d(ln.get("quantity")) - itemised
            if rest <= 0:
                continue
            gaps.append({"challan_no": ch.get("document_no"),
                         "kind": "whole_challan_return",
                         "reason": ("This challan was marked wholly received back without "
                                    "recording the return line by line, so the job worker's "
                                    "own challan and the nature of the job work are not held.")})
            rows.append({
                "challan_id": ch.get("id"), "challan_line_id": ln.get("id"),
                "job_worker": _job_worker(ch),
                "original_challan_no": ch.get("document_no"),
                "original_challan_date": str(ch.get("document_date"))[:10],
                "job_worker_challan_no": None, "job_worker_challan_date": None,
                "supply_invoice_no": None, "supply_invoice_date": None,
                "nature_of_job_work": None,
                "returned_on": str(back_on)[:10],
                "description": ln.get("description"),
                "uqc": _uqc.normalise(ln.get("unit")),
                "quantity": _qty(rest), "lost_or_wasted_quantity": _qty(Decimal(0)),
                "derived_from_whole_challan_return": True,
                "lot_id": None,
            })
    rows.sort(key=lambda x: (x["returned_on"], str(x["original_challan_no"])))
    return {"title": TABLE_5A, "rows": rows, "count": len(rows), "gaps": gaps}


# ── What is still with the job worker, and the s.143 date for it ─────────────

def _share_of_the_value(ln: dict, quantity: Decimal) -> int:
    """The part of the line's taxable value that belongs to `quantity` of it, rounded UP: a figure at stake is never understated."""
    sent = _d(ln.get("quantity"))
    if sent <= 0:
        return 0
    return int((Decimal(int(ln.get("taxable_amount_paise") or 0)) * quantity / sent).to_integral_value(rounding=ROUND_CEILING))


def balances(challans: list[dict], lines: list[dict], returns: list[dict],
             as_at: str) -> list[dict]:
    """Per challan line: sent, returned, supplied from the job worker's premises, still
    outstanding — and the §143 clock that outstanding part is running against.

    Goods supplied from the premises are accounted for as goods back are (s.143(1)(b)
    beside (a)), so both come off the balance.

    THE CLOCK IS THE CHALLAN'S AND THE AMOUNT AT STAKE IS THE BALANCE'S. A part
    return does not move the day the goods were sent out, which is the day
    s.143(3) deems the supply made; it reduces only what is left to be deemed
    supplied. So `deemed_supply_clock` is asked with NO `received_back_on` for a
    challan that still has a balance, and the figure beside it is the balance's
    share of the line's taxable value, rounded UP.
    """
    by_challan = _lines_by_challan(lines)
    returns_by_line = _returns_by_line(returns)
    out: list[dict] = []
    for ch in sorted(challans, key=lambda c: (str(c.get("document_date")),
                                              str(c.get("document_no")))):
        if (not is_job_work_sent(ch) or ch.get("received_back_on")
                or str(ch.get("status")) == "received_back"):
            continue                    # the CA said all of it came back
        challan_lines = []
        outstanding_any = False
        for ln in by_challan.get(str(ch.get("id")), []):
            sent = _d(ln.get("quantity"))
            got = [x for x in returns_by_line.get(str(ln.get("id")), [])
                   if not x.get("returned_on") or str(x.get("returned_on"))[:10] <= as_at]
            returned = sum((_d(x.get("quantity_returned")) for x in got if lot_kind(x) != LOT_SUPPLIED), Decimal(0))
            supplied = sum((_d(x.get("quantity_returned")) for x in got if lot_kind(x) == LOT_SUPPLIED), Decimal(0))
            wasted = sum((_d(x.get("quantity_lost_or_wasted")) for x in got), Decimal(0))
            balance = sent - returned - supplied
            if balance <= 0:
                continue
            outstanding_any = True
            at_stake = _share_of_the_value(ln, balance)
            challan_lines.append({
                "challan_line_id": ln.get("id"),
                "description": ln.get("description"),
                "uqc": _uqc.normalise(ln.get("unit")),
                "sent": _qty(sent), "returned": _qty(returned), "supplied": _qty(supplied),
                "lost_or_wasted": _qty(wasted), "outstanding": _qty(balance),
                "taxable_value_at_stake_paise": at_stake,
            })
        if not outstanding_any:
            continue
        clock = dc.deemed_supply_clock(
            reason=str(ch.get("reason")), challan_date=ch.get("document_date"),
            as_at=as_at, goods_kind=ch.get("goods_kind"),
            received_back_on=None, extended_to=ch.get("extended_to"))
        out.append({
            "challan_id": ch.get("id"),
            "challan_no": ch.get("document_no"),
            "challan_date": str(ch.get("document_date"))[:10],
            "job_worker": _job_worker(ch),
            "goods_kind": ch.get("goods_kind"),
            "lines": challan_lines,
            "taxable_value_at_stake_paise": sum(
                l["taxable_value_at_stake_paise"] for l in challan_lines),
            "clock": clock.as_dict(),
        })
    return out


# ── Goods that did not come back in time ─────────────────────────────────────

def ran_out(ch: dict, as_at: str) -> Optional[dc.Clock]:
    """The challan's s.143 clock where its period has ended before `as_at`, or None: goods with no period (moulds, dies, jigs, fixtures,
    tools), a kind nobody recorded, a challan that is no job-work movement, and a period still running all answer None."""
    if not is_job_work_sent(ch) or is_received_back_without_a_day(ch):
        return None
    clock = dc.deemed_supply_clock(
        reason=str(ch.get("reason")), challan_date=ch.get("document_date"), as_at=as_at,
        goods_kind=ch.get("goods_kind"), received_back_on=None, extended_to=ch.get("extended_to"))
    return clock if clock.applies and clock.due_back_by and clock.due_back_by < as_at else None


def deemed_supplies(challans: list[dict], lines: list[dict], returns: list[dict], as_at: str) -> list[dict]:
    """The goods CGST s.143(3) and (4) treat as supplied on the day they were sent out, with the tax and interest Rule 45(4) asks for.

    WHAT WAS NOT IN TIME, NOT WHAT IS STILL OUT. Goods that came back the day after the period ended were deemed supplied all the same,
    so a lot counts only where its day is on or before the last day of the period. Goods supplied from the premises in time count as
    goods back in time do (s.143(1)(b)). A challan marked wholly back puts what no lot accounts for on the day it was marked with.

    LOSSES AND WASTES ARE NOT TAKEN OFF (`WASTE_IS_NOT_SUBTRACTED`), so the tax is the most it can be.

    `returns` must hold EVERY lot of a challan whose period has ended, whatever year it is dated in.
    """
    by_challan = _lines_by_challan(lines)
    returns_by_line = _returns_by_line(returns)
    out: list[dict] = []
    for ch in sorted(challans, key=lambda c: (str(c.get("document_date")), str(c.get("document_no")))):
        clock = ran_out(ch, as_at)
        if clock is None or not clock.due_back_by:
            continue
        last_day = clock.due_back_by
        back_on = _day_or_none(ch.get("received_back_on"))
        rows = []
        for ln in by_challan.get(str(ch.get("id")), []):
            row = _late_part_of_a_line(ch, ln, returns_by_line.get(str(ln.get("id")), []), last_day, back_on)
            if row:
                rows.append(row)
        if not rows:
            continue
        sent_on = _iso(ch.get("document_date"))
        assert sent_on is not None                 # a clock with a last day has a day to count from
        tax = sum(r["cgst_paise"] + r["sgst_paise"] + r["igst_paise"] for r in rows)
        tax_due_on = dates_in_force.gstr3b(sent_on.year, sent_on.month, clock=CLOCK_INTEREST)
        interest = late_filing.interest_on_undeclared_tax(due_date=tax_due_on, paid_on=date.fromisoformat(as_at), tax_paise=tax)
        no_rate = [str(r["description"] or "a line") for r in rows if r["rate_not_held"]]
        out.append({
            "challan_id": ch.get("id"), "challan_no": ch.get("document_no"), "supplied_on": sent_on.isoformat(),
            "last_day_of_the_period": last_day, "job_worker": _job_worker(ch), "goods_kind": ch.get("goods_kind"),
            "lines": rows,
            "taxable_value_paise": sum(r["taxable_value_paise"] for r in rows),
            "cgst_paise": sum(r["cgst_paise"] for r in rows), "sgst_paise": sum(r["sgst_paise"] for r in rows),
            "igst_paise": sum(r["igst_paise"] for r in rows), "tax_paise": tax,
            "interest_paise": interest.interest_paise, "interest_days": interest.days, "interest_from_due_date": tax_due_on.isoformat(),
            "interest_note": (f"{interest.basis} Counted to {day_text(date.fromisoformat(as_at))} from {day_text(tax_due_on)}, the "
                              "GSTR-3B date of the month the goods were sent, for a client that files monthly."),
            "gaps": [f"No GST rate is held for {', '.join(no_rate)}, so no tax is worked out on it."] if no_rate else [],
        })
    return out


def _late_part_of_a_line(ch: dict, ln: dict, lots: list[dict], last_day: str, back_on: Optional[str]) -> Optional[dict]:
    """The quantity of the line that was neither back nor supplied by `last_day`, with the tax on its share of the value, or None."""
    sent = _d(ln.get("quantity"))
    in_time = sum((_d(x.get("quantity_returned")) for x in lots if str(x.get("returned_on"))[:10] <= last_day), Decimal(0))
    if back_on and back_on <= last_day:
        in_time = sent                              # the challan says all of it was back by then
    late = sent - in_time
    if late <= 0:
        return None
    value = _share_of_the_value(ln, late)
    rate = _d(ln.get("gst_rate_percent"))
    cgst, sgst, igst = compute_line_gst(value, int((rate * 100).to_integral_value()), bool(ch.get("is_inter_state")))
    return {"challan_line_id": ln.get("id"), "description": ln.get("description"), "uqc": _uqc.normalise(ln.get("unit")),
            "quantity": _qty(late), "taxable_value_paise": value, "gst_rate": _rate_text(rate), "rate_not_held": rate <= 0,
            "cgst_paise": cgst, "sgst_paise": sgst, "igst_paise": igst}


# ── The statement ────────────────────────────────────────────────────────────

def window_counts(challans: list[dict], lines: list[dict], returns: list[dict],
                  financial_year: str, chosen: Optional[str] = None) -> list[dict]:
    """Every reading, every window, with how many rows it would carry — so the
    CA can see which windows have anything in them before opening one."""
    ch_by_id = {str(c.get("id")): c for c in challans if is_job_work_sent(c)}
    # Grouped once: a count per window must not rescan every line per challan.
    line_count = {cid: len(rows) for cid, rows in _lines_by_challan(lines).items()}
    all_windows = windows_for(financial_year)
    out = []
    for cadence, label in CADENCES:
        wins = []
        for w in all_windows[cadence]:
            sent = sum(line_count.get(cid, 0) for cid, c in ch_by_id.items()
                       if w.contains(c.get("document_date")))
            lots = [lot_kind(r) for r in returns
                    if str(r.get("challan_id")) in ch_by_id
                    and w.contains(r.get("returned_on"))]
            wins.append({**w.as_dict(), "table_4_rows": sent, "table_5a_rows": lots.count(LOT_SAME_WORKER),
                         "table_5b_rows": lots.count(LOT_OTHER_WORKER), "table_5c_rows": lots.count(LOT_SUPPLIED)})
        out.append({"cadence": cadence, "label": label, "chosen": cadence == chosen,
                    "windows": wins})
    return out


def is_received_back_without_a_day(ch: dict) -> bool:
    """A job-work challan whose STATUS says the goods are back and which records no day for it (a row written before POST-A-383 refused that)."""
    return is_job_work_sent(ch) and str(ch.get("status")) == "received_back" and not ch.get("received_back_on")


def received_back_without_a_day(challans: list[dict], lines: list[dict],
                                returns: list[dict]) -> list[dict]:
    """Job-work challans whose STATUS says the goods are back, which record no day, and which leave a quantity no return line accounts for (POST-A-422).

    Such a row (it takes a status-only amendment from before POST-A-383, which now refuses one) has its unaccounted goods on none of the statement's lists: `balances` skips a challan whose
    status says it is back, Table 5A needs the day, and nothing else listed it. It is the challan's own record that says the goods are back, so the quantity is not guessed here; it is NAMED.
    A challan whose every line is itemised by return lines is not one: Table 5A carries those lots with their own days. Lots count by `quantity_returned` alone, as `balances` and the whole-challan
    branch of Table 5A do (waste is never subtracted), so a challan whose only lot is waste is named, and that lot is still a Table 5A row. A challan with no lines is not one (nothing was sent
    that could be missing). `returns` must hold EVERY lot recorded against these challans, whatever year it is dated in: the statement's own read is the year's, and judging by it would name a
    challan whose lots fall in another year (`itc_04_service.statement` reads these challans' lots whole). Pure, and ordered by the day the goods left and the number.
    """
    by_challan = _lines_by_challan(lines)
    returns_by_line = _returns_by_line(returns)
    out: list[dict] = []
    for ch in sorted(challans, key=lambda c: (str(c.get("document_date")), str(c.get("document_no")))):
        if not is_received_back_without_a_day(ch):
            continue
        unaccounted = Decimal(0)
        for ln in by_challan.get(str(ch.get("id")), []):
            itemised = sum((_d(x.get("quantity_returned")) for x in returns_by_line.get(str(ln.get("id")), [])), Decimal(0))
            unaccounted += max(_d(ln.get("quantity")) - itemised, Decimal(0))
        if unaccounted > 0:
            out.append({"challan_id": ch.get("id"), "challan_no": ch.get("document_no"),
                        "challan_date": str(ch.get("document_date"))[:10], "goods_kind": ch.get("goods_kind")})
    return out


def received_back_without_a_day_gap(rows: list[dict], *, named: int = 5) -> Optional[str]:
    """The one sentence for `received_back_without_a_day`, or None when there is no such challan.

    The remedy is the Delivery Challans tab's box that gives a wholly-back challan its day, which `record_return` does not replace (it refuses a challan whose status says it is back). That tab offers
    the box for every challan recorded as back with no day (POST-A-431): it used to offer it only for goods with a period running, and tools, moulds, dies, jigs and fixtures run none
    (`delivery_challan.JOB_WORK_EXCLUSION`), so for those this sentence had to say the day could not be recorded from a screen. It no longer does, so one sentence serves every challan it names.
    """
    if not rows:
        return None
    def numbers(rs: list[dict]) -> str:
        nos = [str(r.get("challan_no") or "no number") for r in rs]
        return ", ".join(nos[:named]) + (f" and {len(nos) - named} more" if len(nos) > named else "")
    many = len(rows) > 1
    text = (f"{len(rows)} job-work challan{'s are' if many else ' is'} recorded as received back with no day ({numbers(rows)}), so the goods "
            f"on {'them' if many else 'it'} that no lot accounts for are on neither the Table 5A rows nor the outstanding list. "
            "Record the day the goods came back on the Delivery Challans tab.")
    return text


def statement_gaps(extra: Iterable[str] = ()) -> list[str]:
    """What the statement cannot say, on every answer, with the sentences about the books in hand (`extra`) before the closing line that nothing is filed."""
    return [FORM_NUMBERING, BETWEEN_JOB_WORKERS,
            WASTE_IS_NOT_SUBTRACTED, TAX_ON_DEEMED_SUPPLY_BASIS,
            *extra, NOTHING_IS_FILED]


def job_worker_challan_problem(challan_on: Optional[date], back_on: date) -> Optional[str]:
    """The sentence for a job worker's challan dated after the day the goods came back, or None (POST-A-393).

    The job worker's own challan travels with the goods it sends back, so the day on it is not later than the day they were received: the plain order of events, with no period, rate or other
    statutory reading added (the same footing as `delivery_challan.goods_back_problem`, which has already judged `back_on` not after today in India, so a challan date that passes this is
    not after today either). The challan is somebody else's document: only its ORDER against the day the goods came back is asked, never the shape of its number. Optional, as the lot door has
    always had it: no date, no question. Pure: no clock.
    """
    if challan_on is not None and challan_on > back_on:
        return (f"The job worker's challan is dated {day_text(challan_on)}, after the day the goods came back ({day_text(back_on)}). "
                "A challan travels with the goods, so it cannot be later than the day they were received.")
    return None
