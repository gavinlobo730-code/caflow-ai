"""An Input Service Distributor's month: read from the books (`isd_books_service`), shared by Rule 39, issued as its documents (POST-B-102).

THE CREDIT OF A REVERSE-CHARGE SERVICE is paid by an ordinary registration in the same State and passed over on a Rule 54(1A) invoice (`isd_records_service`).

WHAT A PERSON SAYS, and nothing assumes: who used each service, and what each recipient turned over in the relevant period. A line with no answer waits and is named.

WHAT IS WRITTEN. The documents of Rule 54(1), by `issue_isd_documents` (migration 1003) in one transaction. The ledger moves only where the books keep input GST by head and some central
and State tax went to another State as integrated tax: the credit is the same rupees under another name, so one entry between those ledgers.

`domain/gst/isd.py` is the rule and `domain/gst/gstr6.py` the return's tables. Every row of the distributor's own tables is read and written on the server's client, naming the firm and
the client.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Optional, Sequence

from fastapi import HTTPException

from core.db_errors import error_code
from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_date_of, ist_fy_label, ist_today, preceding_fy
from core.observability import capture_posting_failure
from domain.day_text import day_text
from domain.gst import correction_window, isd, registrations as reg, return_period
from domain.gst.eway_upload_file import STATES
from domain.gst.gstr6 import gstr6_tables
from domain.purchases import supplier_date
from services import client_gst_registration_service as registrations
from services import period_lock_service
from services.isd_books_service import (
    NOT_REGISTERED, IsdBooks, credit_on_a_document, isd_books, isd_lines_from_the_books, isd_months_filed, isd_old_books_note, isd_papers_issued, isd_recipients, isd_shares_held, isd_years_recorded,
)
from services.period_validation_service import period_validation_service
from services.phase2_journal_service import phase2_journal_service

NOT_A_DISTRIBUTOR = "{gstin} is not registered as an Input Service Distributor, so it has no GSTR-6. Set its type under GST > Registrations if it is one."


def month_named(period: str) -> str:
    mm, yyyy = return_period.parse_month(period)
    return f"{isd._MONTHS[mm - 1]} {yyyy}"


@dataclass
class IsdMonth:
    registration: reg.Registration
    period: str
    start: date
    end: date
    recipients: list[isd.Recipient]
    lines: list[isd.MonthLine]
    documents: list[dict]
    document_lines: dict[str, list[dict]]
    not_shared: list[dict]
    filed: Optional[dict]
    names: dict[str, str]
    legal_name: str = ""


def refused(sentence: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=sentence)


def the_distributor(db, firm_id: str, client_id: str, gstin: Optional[str]) -> reg.Registration:
    registration = registrations.resolve(db, firm_id, client_id, gstin)
    if registration.registration_type != reg.ISD:
        raise refused(NOT_A_DISTRIBUTOR.format(gstin=registration.gstin))
    return registration


# ── The month worked out ─────────────────────────────────────────────────────

def _latest_invoice_of(papers: Sequence[dict]) -> dict[str, str]:
    """Each recipient's last live ISD invoice, for a credit note whose supplier's note names no bill."""
    out: dict[str, tuple[str, str, str]] = {}
    for p in papers:
        if p["kind"] == isd.INVOICE:
            mark = (str(p["document_date"])[:10], str(p["document_no"]), str(p["id"]))
            out[p["recipient"]] = max(out.get(p["recipient"], mark), mark)
    return {r: mark[2] for r, mark in out.items()}


def _went_out_on(raw: Sequence[dict]) -> dict[str, str]:
    """For one bill: recipient -> the first ISD invoice its credit went out on."""
    out: dict[str, str] = {}
    for ln in sorted(raw, key=lambda x: (str(x["paper"]["document_date"])[:10], str(x["paper"]["document_no"]))):
        if ln["paper"]["kind"] == isd.INVOICE:
            out.setdefault(ln["paper"]["recipient"], str(ln["paper"]["id"]))
    return out


def _share_what_comes_in(line: isd.MonthLine, recipients: Sequence[isd.Recipient], state: str, month: date) -> None:
    got = isd.share_a_service(line.brought, recipients, state, month)
    if isinstance(got, str):
        line.why = got
    else:
        line.state, line.shares = isd.READY, got


def _share_what_goes_back(line: isd.MonthLine, given: Mapping[tuple[str, str], list[isd.Share]], raw: Mapping[tuple[str, str], list[dict]], ready: Mapping[tuple[str, str], isd.MonthLine],
                          recipients: Sequence[isd.Recipient], by_key: Mapping[str, isd.Recipient], state: str, month: date, latest: Mapping[str, str]) -> None:
    """A supplier's credit note follows its bill's own ratio (Rule 39(1)(n)); one that names no bill is shared like a service and answers each recipient's last ISD invoice."""
    original = line.brought.original
    if original and given.get(original):
        got = isd.take_away_in_the_same_ratio(line.brought, given[original], by_key, state)
        line.answers = _went_out_on(raw[original])
    elif original and original in ready:
        got = isd.take_away_in_the_same_ratio(line.brought, ready[original].shares, by_key, state)
        line.answers = {}
    elif original:
        got = "The bill this corrects has not been distributed yet. Say who used that service, and this follows it."
    else:
        got = isd.share_a_service(line.brought, recipients, state, month)
        line.answers = dict(latest)
        if not isinstance(got, str) and any(s.recipient not in latest for s in got):
            without = [by_key[s.recipient].name if s.recipient in by_key else s.recipient for s in got if s.recipient not in latest]
            got = f"{isd.named_people(without)} has had no ISD invoice yet, and a credit note answers one. Link this note to its bill instead."
    if isinstance(got, str):
        line.why = got
    else:
        line.state, line.shares = isd.READY, got


def _cancelled_lines(books: IsdBooks, given: Mapping[tuple[str, str], list[isd.Share]], raw: Mapping[tuple[str, str], list[dict]], start: str, end: str) -> list[isd.MonthLine]:
    """A bill cancelled after its credit went out gives back exactly what each recipient holds of it (Rule 39(2))."""
    out = []
    for b in books.cancelled:
        day, key = ist_date_of(b.get("cancelled_at")), (isd.BILL, str(b["id"]))
        held = given.get(key) or []
        if day is None or day.isoformat() > end or not held:
            continue
        v = books.suppliers.get(str(b.get("vendor_id"))) or {}
        taken = [isd.Share(isd.CANCELLED_BILL, key[1], s.recipient, s.eligible, s.ineligible) for s in held]
        line = isd.MonthLine(isd.Brought(isd.CANCELLED_BILL, key[1], *credit_on_a_document(b), original=key),
                       str(b.get("bill_no") or b.get("our_reference") or ""), day.isoformat(), str(v.get("name") or ""), str(v.get("gstin") or ""),
                       int(b.get("taxable_amount_paise") or 0), earlier=day.isoformat() < start, state=isd.READY, shares=taken, answers=_went_out_on(raw[key]))
        out.append(line)
    return out


def _what_became_of(lines: list[isd.MonthLine], given: Mapping[tuple[str, str], list[isd.Share]], raw: Mapping[tuple[str, str], list[dict]], period: str) -> list[isd.MonthLine]:
    """The lines this month shows: what it distributed, what waits in it, and what came earlier and was never distributed. A line another month distributed is that month's."""
    out = []
    for line in lines:
        stored = raw.get(line.key) or []
        line.seen = sorted(str(s["id"]) for s in stored)
        first = min((s["paper"] for s in stored if s["paper"]["form_table"] != "9"), key=lambda p: (str(p["document_date"])[:10], str(p["document_no"])), default=None)
        if first is None:
            out.append(line)
        elif first["period"] == period:
            line.state, line.why, line.earlier, line.in_period = isd.DISTRIBUTED, None, False, period
            line.shares = [isd.Share(line.key[0], line.key[1], s["paper"]["recipient"], isd.Credit.of(s, "eligible_"), isd.Credit.of(s, "ineligible_"), s.get("turnover_paise"),
                                     s.get("turnover_total_paise"), s.get("turnover_of")) for s in stored if s["paper"]["period"] == period and s["paper"]["form_table"] != "9"]
            out.append(line)
    return out


def isd_month_worked_out(db, firm_id: str, client_id: str, gstin: Optional[str], period: str) -> IsdMonth:
    """Everything the distributor's month rests on, with each line shared or saying why it waits. Writes nothing."""
    distributor = the_distributor(db, firm_id, client_id, gstin)
    window = return_period.resolve(period, reg.MONTHLY)
    start, end = date.fromisoformat(window.start), date.fromisoformat(window.end)
    papers, paper_lines = isd_papers_issued(db, firm_id, client_id, distributor.gstin)
    given, raw = isd_shares_held(papers, paper_lines)
    # Section 16(4) bars the credit of a year from 30 November of the next, so nothing older than the year before can still be distributed.
    since = fy_bounds(preceding_fy(ist_fy_label(window.start)))[0]
    books = isd_books(db, firm_id, client_id, distributor, since, window.end, sorted({k[1] for k in raw if k[0] == isd.BILL}))
    answers = {(str(a["source_kind"]), str(a["source_id"])): tuple(a.get("recipients") or ()) for a in fetch_all(
        lambda: privileged_for(db).table("isd_service_users").select("id, source_kind, source_id, to_all, recipients").eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("isd_gstin", distributor.gstin), label="isd_service_users.of_a_distributor")}
    recipients = isd_recipients(registrations.held(db, firm_id, client_id), distributor, isd_years_recorded(db, firm_id, client_id), start, end)
    by_key = {r.key: r for r in recipients}
    lines, not_shared = isd_lines_from_the_books(books, answers, window.start)
    lines = _what_became_of([*lines, *_cancelled_lines(books, given, raw, window.start, window.end)], given, raw, window.key)
    waiting = [ln for ln in lines if ln.state != isd.DISTRIBUTED and ln.key[0] != isd.CANCELLED_BILL]
    for line in (ln for ln in waiting if ln.key[0] not in isd.TAKES_AWAY):
        _share_what_comes_in(line, recipients, distributor.state_code, start)
    ready = {ln.key: ln for ln in waiting if ln.state == isd.READY}
    latest = _latest_invoice_of(papers)
    for line in (ln for ln in waiting if ln.key[0] in isd.TAKES_AWAY):
        _share_what_goes_back(line, given, raw, ready, recipients, by_key, distributor.state_code, start, latest)
    _say_whose_time_is_over(db, firm_id, client_id, [ln for ln in waiting if ln.key[0] not in isd.TAKES_AWAY], end)
    names = {r.key: r.name for r in recipients}
    return IsdMonth(distributor, window.key, start, end, recipients, lines, papers, paper_lines, not_shared,
                    isd_months_filed(db, firm_id, client_id, distributor.gstin).get(window.key), names, legal_name=distributor.trade_name or "")


def _say_whose_time_is_over(db, firm_id: str, client_id: str, lines: Sequence[isd.MonthLine], end: date) -> None:
    """Section 16(4) closes the credit of a financial year's invoices. No text read here says whether the supplier's invoice or the ISD invoice is the one that counts at the recipient,
    so a line whose supplier's year is closed says so and is not held back."""
    if not lines:
        return
    from services.gst_amendment_service import annual_returns_filed_safely
    filed = annual_returns_filed_safely(db, firm_id, client_id)
    for line in lines:
        window = supplier_date.credit_window(line.dated, end.isoformat(), annual_returns_filed=filed)
        if window and window["status"] == correction_window.CLOSED:
            line.caution = (f"The supplier's invoice is of {window['financial_year']}, whose credit could be taken until {day_text(window['closes_on'])} (section 16(4)). Whether the date of "
                            "the Input Service Distributor's own invoice counts instead is in no text read here. Decide before you distribute it.")


# ── Issuing ──────────────────────────────────────────────────────────────────

@dataclass
class IsdRun:
    """What one press of the button writes."""
    documents: list[dict]
    lines: list[dict]
    seen: list[dict]
    #: what left central and State credit for integrated credit in the ledger's terms, signed: {"cgst": .., "sgst": ..}
    moved: dict[str, int]


def _paper_row(paper: isd.Paper, dated: str, paper_id: str, against: Optional[str]) -> dict:
    return {"id": paper_id, "recipient": paper.recipient, "kind": paper.kind, "form_table": paper.form_table, "document_date": dated, "against_id": against,
            **paper.eligible.columns("eligible_"), **paper.ineligible.columns("ineligible_")}


def _run_of(papers: Sequence[isd.Paper], dated: str, lines: Sequence[isd.MonthLine]) -> IsdRun:
    ids = [str(uuid.uuid4()) for _ in papers]
    here: dict[tuple[str, str], str] = {}
    for paper, paper_id in zip(papers, ids, strict=True):
        if paper.kind == isd.INVOICE:
            here.setdefault((paper.recipient, paper.form_table), paper_id)
    documents, rows = [], []
    for paper, paper_id in zip(papers, ids, strict=True):
        against = (paper.against or here.get((paper.recipient, "5")) or here.get((paper.recipient, "8"))) if paper.kind == isd.CREDIT_NOTE else None
        documents.append(_paper_row(paper, dated, paper_id, against))
        rows += [{"document_id": paper_id, "source_kind": s.source_kind, "source_id": s.source_id, "turnover_paise": s.turnover_paise, "turnover_total_paise": s.turnover_total_paise,
                  "turnover_of": s.turnover_of, **s.eligible.columns("eligible_"), **s.ineligible.columns("ineligible_")} for s in paper.shares]
    moved = {"cgst": 0, "sgst": 0}
    for line in lines:
        sign = -1 if line.key[0] in isd.TAKES_AWAY else 1
        went = isd.credit_total(s.eligible for s in line.shares)
        for h in moved:
            moved[h] += sign * (getattr(line.brought.eligible, h) - getattr(went, h))
    return IsdRun(documents, rows, [{"source_kind": ln.key[0], "source_id": ln.key[1], "lines": ln.seen} for ln in lines], moved)


def _checked_paper_date(dated: str, month: IsdMonth) -> str:
    """A document is dated inside the month whose return declares it: "available for distribution in a month shall be distributed in the same month" (Rule 39(1)(a))."""
    if not (month.start.isoformat() <= dated <= month.end.isoformat()):
        raise refused(f"Date these inside {month_named(month.period)}. They are in that month's GSTR-6, and Rule 39(1)(a) has its credit distributed in the same month.")
    if dated > ist_today().isoformat():
        raise refused("These cannot be dated on a day that has not come.")
    return dated


def _refusal(exc: Exception) -> Exception:
    """A refusal of one of migration 1003's functions as the sentence it is, or the exception as it was."""
    code = error_code(exc)
    if code in ("55000", "P0002", "23514"):
        said = str(getattr(exc, "message", None) or exc)
        return refused(said, {"55000": 409, "P0002": 404}.get(code, 422))
    return exc


def _ledger_lines(db, firm_id: str, client_id: str, moved: Mapping[str, int], narration: str) -> list[dict]:
    """The entry that carries central and State credit to the integrated ledger (or back), or nothing where one ledger holds every head."""
    change = {"IGST": moved["cgst"] + moved["sgst"], "CGST": -moved["cgst"], "SGST": -moved["sgst"]}
    into = phase2_journal_service.input_tax_lines(db, firm_id, client_id, {h: v for h, v in change.items() if v > 0}, side="debit_paise", narration=narration)
    out_of = phase2_journal_service.input_tax_lines(db, firm_id, client_id, {h: -v for h, v in change.items() if v < 0}, side="credit_paise", narration=narration)
    return [] if {ln["account_id"] for ln in into} == {ln["account_id"] for ln in out_of} else [*into, *out_of]


def _write_the_run(db, firm_id: str, client_id: str, month: IsdMonth, run: IsdRun, dated: str, by: Optional[str]) -> dict:
    """The documents, and the ledger entry where one is needed, or neither."""
    server = privileged_for(db)
    narration = f"Input Service Distributor credit of {month_named(month.period)} distributed to other States as integrated tax"
    entry = _ledger_lines(db, firm_id, client_id, run.moved, narration)
    if entry:
        # Asked before a number is taken: a document cancelled because its entry was refused would leave a hole in the series Rule 54(1) asks for.
        period_validation_service.validate_posting_date(firm_id, dated)
        period_lock_service.assert_not_closed(db, firm_id, client_id, dated)
    try:
        made = server.rpc("issue_isd_documents", {"p_firm_id": firm_id, "p_client_id": client_id, "p_isd_gstin": month.registration.gstin, "p_period": month.period,
                                                  "p_documents": run.documents, "p_lines": run.lines, "p_seen": run.seen, "p_by": by}).execute().data
    except Exception as exc:  # noqa: BLE001 - a refusal of the function is a sentence, and anything else is raised as it was
        raise _refusal(exc) from exc
    made = made[0] if isinstance(made, list) else made
    if entry:
        try:
            journal_id = phase2_journal_service.journal_for_isd_credit_moved(made["run_id"], made["documents"][0]["document_no"], dated, entry, narration, firm_id, client_id, created_by=by)
            server.table("isd_documents").update({"journal_entry_id": journal_id}).eq("run_id", made["run_id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
        except Exception:
            _cancel_papers(db, firm_id, client_id, month.registration.gstin, month.period, made["run_id"], by)
            raise
    return made


def _cancel_papers(db, firm_id: str, client_id: str, isd_gstin: str, period: str, run_id: Optional[str], by: Optional[str]) -> dict:
    try:
        gone = privileged_for(db).rpc("take_back_isd_documents", {"p_firm_id": firm_id, "p_client_id": client_id, "p_isd_gstin": isd_gstin, "p_period": period, "p_run_id": run_id,
                                                                  "p_by": by}).execute().data
    except Exception as exc:  # noqa: BLE001 - a refusal of the function is a sentence, and anything else is raised as it was
        raise _refusal(exc) from exc
    return gone[0] if isinstance(gone, list) else gone


def issue_isd_month(db, firm_id: str, client_id: str, gstin: Optional[str], period: str, *, dated: str, also: Sequence[str] = (), by: Optional[str]) -> dict:
    """Issue the ISD invoices and credit notes for everything of the month that is ready, and for the earlier lines a person chose."""
    month = isd_month_worked_out(db, firm_id, client_id, gstin, period)
    _refuse_once_filed(month, "nothing more is issued in it")
    _checked_paper_date(dated, month)
    chosen = [ln for ln in month.lines if ln.state == isd.READY and (not ln.earlier or ln.key[1] in set(also))]
    if not chosen:
        raise refused("Nothing of this month is ready to distribute. Each line says what it waits for.", 409)
    answered = {(ln.key[1], r): paper for ln in chosen for r, paper in ln.answers.items()}
    papers = isd.papers_for([s for ln in chosen for s in ln.shares], answered, [r.key for r in month.recipients])
    if not papers:
        raise refused("These come to nil, so there is no credit to distribute.", 409)
    return _write_the_run(db, firm_id, client_id, month, _run_of(papers, dated, chosen), dated, by)


def _refuse_once_filed(month: IsdMonth, so: str) -> None:
    if month.filed:
        raise refused(f"The GSTR-6 of {month_named(month.period)} is recorded as filed on {day_text(month.filed['filed_on'])}, so {so}.", 409)


def take_back_isd_month(db, firm_id: str, client_id: str, gstin: Optional[str], period: str, by: Optional[str]) -> dict:
    """Cancel every document of a month that is not filed, and reverse the entry that went with them, or neither."""
    distributor = the_distributor(db, firm_id, client_id, gstin)
    key = return_period.resolve(period, reg.MONTHLY).key
    gone = _cancel_papers(db, firm_id, client_id, distributor.gstin, key, None, by)
    try:
        for entry_id in gone.get("journals") or []:
            rows = db.table("journal_entries").select("id, entry_date").eq("id", entry_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or []
            if rows:
                phase2_journal_service.reverse_entry(db, firm_id, entry_id, str(rows[0]["entry_date"])[:10], narration=f"ISD distribution of {month_named(key)} taken back", created_by=by)
    except Exception as exc:
        numbers = [str(n) for n in gone.get("documents") or []]
        try:
            privileged_for(db).table("isd_documents").update({"cancelled_at": None, "cancelled_by": None}).eq("firm_id", firm_id).eq("client_id", client_id).eq(
                "isd_gstin", distributor.gstin).eq("period", key).in_("document_no", numbers).execute()
        except Exception as again:
            capture_posting_failure(again, operation="isd_documents.put_on_again", firm_id=firm_id, client_id=client_id, period=key)
            raise refused("The documents were taken back and their ledger entry could not be reversed. Reverse that journal from the ledger.", 502) from exc
        raise
    return {"documents": gone.get("documents") or [], "client_id": client_id, "isd_gstin": distributor.gstin, "period": key}


# ── A service that went to the wrong recipients (Rule 39(2) and (3)) ─────────

def set_an_isd_bill_right(db, firm_id: str, client_id: str, gstin: Optional[str], period: str, *, source_id: str, used_by: Sequence[str], dated: Optional[str], by: Optional[str],
                          keep: bool) -> dict:
    """Share a distributed bill again among the recipients that really used it: a credit note to each that got too much and an invoice to each that is short, in Table 9 of the
    month they are issued in. With `keep` false it is worked out and nothing is written."""
    month = isd_month_worked_out(db, firm_id, client_id, gstin, period)
    given, raw = isd_shares_held(month.documents, month.document_lines)
    key = next((k for k in ((isd.BILL, source_id), (isd.TRANSFER, source_id)) if given.get(k)), None)
    if key is None:
        raise refused("This bill has not been distributed, so there is nothing to put right. Say who used it, and issue it with its month.", 404)
    first = min((ln["paper"] for ln in raw[key]), key=lambda p: (str(p["document_date"])[:10], str(p["document_no"])))
    went_in = date(int(first["period"][2:]), int(first["period"][:2]), 1)
    if first["period"] == month.period:
        raise refused("This bill was distributed in this same month. Take the month's documents back and issue them again with the right recipients.", 409)
    whole = [isd.credit_total(getattr(s, side) for s in _as_the_supplier_charged(db, firm_id, client_id, key)) for side in ("eligible", "ineligible")]
    line = isd.Brought(key[0], source_id, whole[0], whole[1], used_by=tuple(used_by))
    years = isd_years_recorded(db, firm_id, client_id)
    end = date.fromisoformat(return_period.resolve(first["period"], reg.MONTHLY).end)
    then = isd_recipients(registrations.held(db, firm_id, client_id), month.registration, years, went_in, end)
    got = isd.set_right(line, given[key], then, month.registration.state_code, went_in)
    if isinstance(got, str):
        raise refused(got)
    back, more = got
    names = {**month.names, **{r.key: r.name for r in then}}
    answer = {"first_distributed_in": first["period"], "take_back": [_share_row(s, names) for s in back], "give": [_share_row(s, names) for s in more]}
    if not keep:
        return answer
    if not back and not more:
        raise refused("This bill already went to those recipients in those shares.", 409)
    _refuse_once_filed(month, "a correction goes in a later month")
    day = _checked_paper_date(str(dated or ""), month)
    out_on = _went_out_on(raw[key])
    papers = [isd.Paper(s.recipient, isd.INVOICE, "9", (s,)) for s in more] + [isd.Paper(s.recipient, isd.CREDIT_NOTE, "9", (s,), against=out_on.get(s.recipient)) for s in back]
    run = _run_of(papers, day, [])
    run.seen = [{"source_kind": key[0], "source_id": key[1], "lines": sorted(str(ln["id"]) for ln in raw[key])}]
    had, has = isd.credit_total(s.eligible for s in back), isd.credit_total(s.eligible for s in more)
    run.moved = {"cgst": had.cgst - has.cgst, "sgst": had.sgst - has.sgst}
    return {**answer, **_write_the_run(db, firm_id, client_id, month, run, day, by)}


def _as_the_supplier_charged(db, firm_id: str, client_id: str, key: tuple[str, str]) -> list[isd.Share]:
    """The bill's (or the transfer's) own credit, heads as the supplier charged them, as one share."""
    if key[0] == isd.TRANSFER:
        rows = privileged_for(db).table("isd_transfers").select("igst_paise, cgst_paise, sgst_paise, cess_paise").eq("id", key[1]).eq("firm_id", firm_id).eq(
            "client_id", client_id).limit(1).execute().data or []
        eligible, ineligible = (isd.Credit.of(rows[0]) if rows else isd.NIL), isd.NIL
    else:
        rows = db.table("purchase_bills").select(
            "igst_paise, cgst_paise, sgst_paise, cess_paise, ineligible_itc_igst_paise, ineligible_itc_cgst_paise, ineligible_itc_sgst_paise, ineligible_itc_cess_paise").eq(
            "id", key[1]).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or []
        eligible, ineligible = credit_on_a_document(rows[0]) if rows else (isd.NIL, isd.NIL)
    return [isd.Share(key[0], key[1], "", eligible, ineligible)]


# ── What a screen is told ────────────────────────────────────────────────────

def _share_row(s: isd.Share, names: Mapping[str, str]) -> dict:
    return {"recipient": s.recipient, "name": names.get(s.recipient, s.recipient), "eligible": s.eligible.columns(), "ineligible": s.ineligible.columns(),
            "turnover_paise": s.turnover_paise, "turnover_total_paise": s.turnover_total_paise, "turnover_of": s.turnover_of}


def _line_row(line: isd.MonthLine, names: Mapping[str, str]) -> dict:
    used = line.brought.used_by
    return {"kind": line.key[0], "id": line.key[1], "number": line.number, "dated": line.dated, "supplier": line.supplier, "supplier_gstin": line.supplier_gstin,
            "taxable_paise": line.taxable_paise, "eligible": line.brought.eligible.columns(), "ineligible": line.brought.ineligible.columns(), "state": line.state, "why": line.why, "caution": line.caution,
            "earlier": line.earlier, "takes_away": line.key[0] in isd.TAKES_AWAY, "follows_its_bill": bool(line.brought.original),
            "used_by": None if used is None else list(used), "shares": [_share_row(s, names) for s in line.shares]}


def _recipient_row(r: isd.Recipient, month: date) -> dict:
    before = preceding_fy(ist_fy_label(month.isoformat()))
    said = r.years.get(before) or isd.YearOfTurnover()
    return {"key": r.key, "name": r.name, "place": None if r.registered else r.name.removesuffix(NOT_REGISTERED), "state_code": r.state_code, "registered": r.registered, "in_sez": r.in_sez, "operating": r.operating,
            "this_year": ist_fy_label(month.isoformat()), "year_before": {"financial_year": before, "turnover_paise": said.year},
            # Everything recorded, so that a form saving one figure sends the others of that year back as they were.
            "years": [{"financial_year": fy, "turnover_paise": y.year, "quarters": list(y.quarters)} for fy, y in sorted(r.years.items(), reverse=True)],
            "quarters": [{"called": called, "financial_year": fy, "quarter": i + 1, "turnover_paise": (r.years.get(fy) or isd.YearOfTurnover()).quarters[i]}
                         for called, fy, i in isd.quarters_before(month, at_most=4)]}


def isd_month_answer(db, firm_id: str, client_id: str, gstin: Optional[str], period: str) -> dict[str, Any]:
    """The distributor's month as the screen draws it: who shares, what came in, what is ready, what is issued, and FORM GSTR-6."""
    month = isd_month_worked_out(db, firm_id, client_id, gstin, period)
    here = [p for p in month.documents if p["period"] == month.period]
    ready = [ln for ln in month.lines if ln.state == isd.READY and not ln.earlier]
    papers = isd.papers_for([s for ln in ready for s in ln.shares], {(ln.key[1], r): p for ln in ready for r, p in ln.answers.items()}, [r.key for r in month.recipients])
    waiting = [ln for ln in month.lines if ln.state == isd.WAITING and not ln.earlier]
    numbers = {str(p["id"]): p for p in month.documents}
    return {
        "gstin": month.registration.gstin, "state_code": month.registration.state_code, "state": STATES.get(month.registration.state_code, month.registration.state_code),
        "period": month.period, "month": month_named(month.period), "first_day": month.start.isoformat(), "last_day": month.end.isoformat(),
        "filed": {"filed_on": str(month.filed["filed_on"])[:10], "arn": month.filed.get("arn")} if month.filed else None,
        "recipients": [_recipient_row(r, month.start) for r in month.recipients],
        "lines": [_line_row(ln, month.names) for ln in month.lines],
        "not_shared": month.not_shared,
        "to_issue": [{"recipient": p.recipient, "name": month.names.get(p.recipient, p.recipient), "kind": p.kind, "form_table": p.form_table, "eligible": p.eligible.columns(),
                      "ineligible": p.ineligible.columns()} for p in papers],
        "documents": [_paper_answer(p, numbers, month.names) for p in sorted(here, key=lambda p: (p["kind"] != isd.INVOICE, str(p["document_no"])))],
        "return": gstr6_tables(month.registration.gstin, month.legal_name, month.lines, here, numbers, month.names),
        "left_out": len(ready) + len(waiting),
        "old_books_note": isd_old_books_note(db, firm_id, client_id, month.start.isoformat(), month.end.isoformat()),
    }


def _paper_answer(p: Mapping, numbers: Mapping[str, Mapping], names: Mapping[str, str]) -> dict:
    against = numbers.get(str(p.get("against_id") or "")) or {}
    return {"id": str(p["id"]), "document_no": p["document_no"], "document_date": str(p["document_date"])[:10], "kind": p["kind"], "form_table": p["form_table"],
            "recipient": p["recipient"], "name": names.get(p["recipient"], p["recipient"]), "eligible": isd.Credit.of(p, "eligible_").columns(),
            "ineligible": isd.Credit.of(p, "ineligible_").columns(), "against_no": against.get("document_no"), "against_date": str(against.get("document_date") or "")[:10] or None}


def refuse_if_isd_credit_went_out(db, firm_id: str, client_id: Optional[str], source_kind: str, source_id: str) -> None:
    """Asked before a bill or a supplier's note is cancelled. A bill whose GSTR-6 is filed may be: its credit then goes back in the month it is cancelled (Rule 39(2)). One whose
    month is not filed is taken back first, and a note's own distribution has no way back but its month's. One whose credit was handed over on a Rule 54(1A) document keeps it until that
    document is taken back, because the document names the bill."""
    if not client_id:
        return
    server = privileged_for(db)
    over = server.table("isd_transfers").select("id, document_no").eq("firm_id", firm_id).eq("client_id", client_id).eq("source_kind", source_kind).eq("source_id", source_id).is_(
        "cancelled_at", "null").limit(1).execute().data or []
    if over:
        raise refused(f"Its credit was passed to the Input Service Distributor on {over[0]['document_no']}. Take that document back first, under GST > Registrations. Where it was distributed "
                      "and filed, record the supplier's credit note instead.", 409)
    lines = server.table("isd_document_lines").select("id, document_id").eq("firm_id", firm_id).eq("client_id", client_id).eq("source_kind", source_kind).eq(
        "source_id", source_id).execute().data or []
    papers = fetch_all_in(lambda: server.table("isd_documents").select("id, document_no, period, isd_gstin").eq("firm_id", firm_id).eq("client_id", client_id).is_("cancelled_at", "null"),
                          "id", sorted({str(ln["document_id"]) for ln in lines}), label="isd_documents.of_a_source") if lines else []
    if not papers:
        return
    first = min(papers, key=lambda p: (p["period"][2:], p["period"][:2], str(p["document_no"])))
    filed = isd_months_filed(db, firm_id, client_id, first["isd_gstin"])
    if source_kind == isd.BILL and first["period"] in filed:
        return
    how = ("The return for it is recorded as filed, so record the supplier's opposite note instead." if first["period"] in filed
           else "Take that month's distribution back first, under GST > Registrations.")
    raise refused(f"The credit on this was distributed by the Input Service Distributor in {month_named(first['period'])} ({first['document_no']}). {how}", 409)
