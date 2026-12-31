"""What an Input Service Distributor's month is read from (POST-B-102): its bills, notes and Rule 54(1A) transfers, its recipients and what each turned over, and the documents it has issued.

A supplier's bill already says which registration it was received under (migration 793), so the distributor's credit is the bills recorded under it and nothing is keyed twice. The rule is
`domain/gst/isd.py`, and `isd_service` works the month out from what is read here. The distributor's own tables are read on the server's client, naming the firm and the client.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Optional, Sequence

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import ist_date_of, ist_fy_label
from domain.accounting import opening_documents
from domain.currency.lines_in_rupees import in_rupees
from domain.gst import goods_or_services, isd, registrations as reg
from domain.gst.eway_upload_file import STATES
from services import carried_over_voucher_service

#: A bill whose tax is in the books. A draft has no credit and a cancelled one is asked when it was cancelled.
POSTED = ("received", "partially_paid", "paid")

#: What follows the name of an establishment that has no registration, which the form names by its State.
NOT_REGISTERED = ", not registered"

#: The registrations a distributor's credit goes to: "the supplier of goods or services or both having the same Permanent Account Number" (Rule 39, Explanation (ii)). A section 51
#: deductor, a section 52 collector and another distributor are registrations that supply nothing.
RECEIVES = reg.FILES_GSTR1_AND_3B | {reg.COMPOSITION}

REVERSE_CHARGE = ("This bill is on reverse charge, and a distributor pays none (FORM GSTR-6, instruction 4). Record it under the client's registration in the same State, then pass its "
                  "credit here with a Rule 54(1A) invoice.")
GOODS = "This bill has goods on it, and a distributor shares credit on input services only (CGST Act section 20(1)). Record it under the registration that received the goods."


# ── What is read ─────────────────────────────────────────────────────────────

def isd_papers_issued(db, firm_id: str, client_id: str, isd_gstin: str) -> tuple[list[dict], dict[str, list[dict]]]:
    """The distributor's live documents, every month, and the lines of each."""
    server = privileged_for(db)
    papers = fetch_all(lambda: server.table("isd_documents").select(
        "id, period, recipient, kind, form_table, document_no, document_date, against_id, run_id, journal_entry_id, eligible_igst_paise, eligible_cgst_paise, eligible_sgst_paise, "
        "eligible_cess_paise, ineligible_igst_paise, ineligible_cgst_paise, ineligible_sgst_paise, ineligible_cess_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("isd_gstin", isd_gstin).eq("origin", "issued").is_("cancelled_at", "null"), label="isd_documents.issued")
    lines: dict[str, list[dict]] = {}
    for ln in fetch_all_in(lambda: server.table("isd_document_lines").select(
            "id, document_id, source_kind, source_id, turnover_paise, turnover_total_paise, turnover_of, eligible_igst_paise, eligible_cgst_paise, eligible_sgst_paise, "
            "eligible_cess_paise, ineligible_igst_paise, ineligible_cgst_paise, ineligible_sgst_paise, ineligible_cess_paise")
            .eq("firm_id", firm_id).eq("client_id", client_id), "document_id", [str(p["id"]) for p in papers], label="isd_document_lines.of_documents"):
        lines.setdefault(str(ln["document_id"]), []).append(ln)
    return papers, lines


def isd_old_books_note(db, firm_id: str, client_id: str, first: str, last: str) -> Optional[str]:
    """The month's purchases that came in as entries of the client's old books, which are no bills here to share (POST-A-945)."""
    return carried_over_voucher_service.bills_left_out(db, firm_id, client_id, first, last, "The credit of a service the distributor received among them was shared, if it was, from the old books.")


def isd_months_filed(db, firm_id: str, client_id: str, isd_gstin: str) -> dict[str, dict]:
    rows = fetch_all(lambda: privileged_for(db).table("isd_returns").select("id, period, filed_on, arn").eq("firm_id", firm_id).eq("client_id", client_id).eq("isd_gstin", isd_gstin),
                     label="isd_returns.of_a_distributor")
    return {str(r["period"]): r for r in rows}


def isd_years_recorded(db, firm_id: str, client_id: str) -> list[dict]:
    return fetch_all(lambda: privileged_for(db).table("isd_recipient_years").select(
        "id, recipient, place, financial_year, turnover_paise, q1_turnover_paise, q2_turnover_paise, q3_turnover_paise, q4_turnover_paise, operating")
        .eq("firm_id", firm_id).eq("client_id", client_id), label="isd_recipient_years.of_a_client")


def _live_in(registration: reg.Registration, start: date, end: date) -> bool:
    began, ended = str(registration.effective_from or "")[:10], str(registration.effective_to or "")[:10]
    return not (began and began > end.isoformat()) and not (ended and ended < start.isoformat())


def isd_recipients(held: Sequence[reg.Registration], distributor: reg.Registration, years: Sequence[dict], start: date, end: date) -> list[isd.Recipient]:
    fy = ist_fy_label(start.isoformat())
    said: dict[str, dict[str, isd.YearOfTurnover]] = {}
    operating: dict[str, bool] = {}
    places: dict[str, str] = {}
    for y in years:
        key = str(y["recipient"])
        said.setdefault(key, {})[str(y["financial_year"])] = isd.YearOfTurnover(
            y.get("turnover_paise"), tuple(y.get(f"q{q}_turnover_paise") for q in (1, 2, 3, 4)))
        if str(y["financial_year"]) == fy:
            operating[key] = bool(y.get("operating", True))
        if len(key) == 2:
            places[key] = str(y.get("place") or places.get(key) or "")
    taking = [r for r in held if r.gstin != distributor.gstin and r.registration_type in RECEIVES and r.gstin[2:12] == distributor.gstin[2:12] and _live_in(r, start, end)]
    # The main registration, then State by State, which is also the order the documents are numbered in.
    taking.sort(key=lambda r: (not r.is_primary, STATES.get(r.state_code, r.state_code), r.gstin))
    in_state: dict[str, int] = {}
    for r in taking:
        in_state[r.state_code] = in_state.get(r.state_code, 0) + 1
    out = []
    for r in taking:
        state = STATES.get(r.state_code, r.state_code)
        out.append(isd.Recipient(key=r.gstin, name=f"{state} ({r.gstin})" if in_state[r.state_code] > 1 else state, state_code=r.state_code,
                                 in_sez=r.registration_type in (reg.SEZ_UNIT, reg.SEZ_DEVELOPER), operating=operating.get(r.gstin, True), years=said.get(r.gstin, {})))
    for key in sorted(places):
        state = STATES.get(key, key)
        out.append(isd.Recipient(key=key, name=f"{places[key] or state}{NOT_REGISTERED}", state_code=key, operating=operating.get(key, True), years=said.get(key, {})))
    return out


def _by_rate(lines: Sequence[dict]) -> list[dict]:
    """A document's lines added up rate by rate, as Table 3's columns 5 and 6 ask."""
    out: dict[int, dict] = {}
    for ln in lines:
        rate = int(ln.get("gst_rate_bps") or 0)
        row = out.setdefault(rate, {"rate_bps": rate, "taxable_paise": 0, **isd.NIL.columns()})
        row["taxable_paise"] += int(ln.get("taxable_amount_paise") or ln.get("taxable_paise") or 0)
        for h in isd.HEADS:
            row[f"{h}_paise"] += int(ln.get(f"{h}_paise") or 0)
    return [out[r] for r in sorted(out)]


def credit_on_a_document(row: Mapping) -> tuple[isd.Credit, isd.Credit]:
    """(eligible, ineligible) credit on a bill or a supplier's note: section 17(5)'s part is stored apart on each."""
    blocked = isd.Credit.of(row, "ineligible_itc_")
    return isd.Credit.of(row).less(blocked), blocked


def _suppliers(db, firm_id: str, client_id: str, rows: Sequence[dict]) -> dict[str, dict]:
    ids = sorted({str(r["vendor_id"]) for r in rows if r.get("vendor_id")})
    return {str(v["id"]): v for v in fetch_all_in(lambda: db.table("vendors").select("id, name, gstin").eq("firm_id", firm_id).eq("client_id", client_id), "id", ids,
                                                  label="isd.suppliers")}


def isd_shares_held(papers: Sequence[dict], lines: Mapping[str, Sequence[dict]]) -> tuple[dict[tuple[str, str], list[isd.Share]], dict[tuple[str, str], list[dict]]]:
    """For each bill, note or transfer: what each recipient holds of it now, and the stored lines that say so (with their document on each)."""
    net: dict[tuple[str, str], dict[str, tuple[isd.Credit, isd.Credit, dict]]] = {}
    raw: dict[tuple[str, str], list[dict]] = {}
    for p in papers:
        for ln in lines.get(str(p["id"]), ()):
            key = (str(ln["source_kind"]), str(ln["source_id"]))
            raw.setdefault(key, []).append({**ln, "paper": p})
            was = net.setdefault(key, {}).get(p["recipient"], (isd.NIL, isd.NIL, ln))
            e, i = isd.Credit.of(ln, "eligible_"), isd.Credit.of(ln, "ineligible_")
            # A credit note of Table 9 takes back part of a bill; one of Table 8 is the whole of its own note.
            back = p["kind"] == isd.CREDIT_NOTE and key[0] not in isd.TAKES_AWAY
            net[key][p["recipient"]] = (was[0].less(e) if back else was[0].plus(e), was[1].less(i) if back else was[1].plus(i), ln)
    shares = {key: [isd.Share(key[0], key[1], r, e, i, ln.get("turnover_paise"), ln.get("turnover_total_paise"), ln.get("turnover_of"))
                    for r, (e, i, ln) in by.items() if not (e.nil and i.nil)] for key, by in net.items()}
    return shares, raw


@dataclass
class IsdBooks:
    """What the books hold under one distributor, for its month and the ones before it."""
    bills: list[dict]
    returns: list[dict]
    rises: list[dict]
    transfers: list[dict]
    cancelled: list[dict]
    bill_lines: dict[str, list[dict]]
    note_lines: dict[str, list[dict]]
    suppliers: dict[str, dict]


def _under(query, distributor: reg.Registration):
    """Only the distributor's own rows, asked of the database: a distributor's bills are few and the client's are many. A row that names no registration is the main one's (migration 793)."""
    if distributor.is_primary:
        return query.or_(f"registration_gstin.is.null,registration_gstin.eq.{distributor.gstin}")
    return query.eq("registration_gstin", distributor.gstin)


def _bills_under(db, firm_id: str, client_id: str, distributor: reg.Registration, since: str, end: str) -> list[dict]:
    """The bills whose credit had come in by `end`: one cancelled after it was live then, and its credit goes back in the month it was cancelled in."""
    rows = fetch_all(lambda: _under(db.table("purchase_bills").select(
        "id, vendor_id, bill_no, our_reference, bill_date, supplier_invoice_date, status, cancelled_at, is_opening, is_reverse_charge, registration_gstin, taxable_amount_paise, igst_paise, "
        "cgst_paise, sgst_paise, cess_paise, ineligible_itc_igst_paise, ineligible_itc_cgst_paise, ineligible_itc_sgst_paise, ineligible_itc_cess_paise, txn_currency, txn_taxable")
        .eq("firm_id", firm_id).eq("client_id", client_id).in_("status", [*POSTED, "cancelled"]).gte("bill_date", since).lte("bill_date", end), distributor), label="isd.bills")
    return [b for b in opening_documents.without_carried_over(rows)
            if b["status"] != "cancelled" or (ist_date_of(b.get("cancelled_at")) or date.min).isoformat() > end]


def _notes_under(db, firm_id: str, client_id: str, distributor: reg.Registration, since: str, end: str) -> tuple[list[dict], list[dict]]:
    """(the supplier's credit notes, the supplier's debit notes) recorded under the distributor."""
    returns = fetch_all(lambda: _under(db.table("debit_notes").select(
        "id, vendor_id, purchase_bill_id, debit_note_no, debit_note_date, is_reverse_charge, registration_gstin, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise, "
        "ineligible_itc_igst_paise, ineligible_itc_cgst_paise, ineligible_itc_sgst_paise, ineligible_itc_cess_paise, txn_currency, txn_taxable")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued").gte("debit_note_date", since).lte("debit_note_date", end), distributor), label="isd.returns")
    rises = fetch_all(lambda: _under(db.table("purchase_credit_notes").select(
        "id, vendor_id, purchase_bill_id, credit_note_no, credit_note_date, is_reverse_charge, registration_gstin, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise, "
        "ineligible_itc_igst_paise, ineligible_itc_cgst_paise, ineligible_itc_sgst_paise, ineligible_itc_cess_paise, txn_currency, txn_taxable")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued").gte("credit_note_date", since).lte("credit_note_date", end), distributor), label="isd.rises")
    return returns, rises


def _transfers_to(db, firm_id: str, client_id: str, isd_gstin: str, since: str, end: str) -> list[dict]:
    return fetch_all(lambda: privileged_for(db).table("isd_transfers").select(
        "id, from_gstin, isd_gstin, kind, document_no, document_date, source_kind, source_id, against_id, supplier_gstin, supplier_name, supplier_invoice_no, taxable_paise, igst_paise, "
        "cgst_paise, sgst_paise, cess_paise, items")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("isd_gstin", isd_gstin).is_("cancelled_at", "null").gte("document_date", since).lte("document_date", end),
        label="isd_transfers.of_a_distributor")


def _lines_of(db, bill_ids: Sequence[str], return_ids: Sequence[str], rise_ids: Sequence[str]) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    bills: dict[str, list[dict]] = {}
    for ln in fetch_all_in(lambda: db.table("purchase_bill_lines").select("id, bill_id, hsn_sac, gst_rate_bps, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise"),
                           "bill_id", sorted(set(bill_ids)), label="isd.bill_lines"):
        bills.setdefault(str(ln["bill_id"]), []).append(ln)
    notes: dict[str, list[dict]] = {}
    for ln in fetch_all_in(lambda: db.table("debit_note_lines").select("id, debit_note_id, gst_rate_bps, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise"),
                           "debit_note_id", list(return_ids), label="isd.return_lines"):
        notes.setdefault(str(ln["debit_note_id"]), []).append(ln)
    for ln in fetch_all_in(lambda: db.table("purchase_credit_note_lines").select("id, credit_note_id, gst_rate_bps, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise"),
                           "credit_note_id", list(rise_ids), label="isd.rise_lines"):
        notes.setdefault(str(ln["credit_note_id"]), []).append(ln)
    return bills, notes


def isd_books(db, firm_id: str, client_id: str, distributor: reg.Registration, since: str, end: str, distributed: Sequence[str]) -> IsdBooks:
    """Everything recorded under the distributor from `since` to `end`. `distributed`: the bills whose credit went out, so that one cancelled since is found whatever its date."""
    bills = _bills_under(db, firm_id, client_id, distributor, since, end)
    returns, rises = _notes_under(db, firm_id, client_id, distributor, since, end)
    transfers = _transfers_to(db, firm_id, client_id, distributor.gstin, since, end)
    cancelled = fetch_all_in(lambda: db.table("purchase_bills").select(
        "id, vendor_id, bill_no, our_reference, bill_date, cancelled_at, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise, ineligible_itc_igst_paise, "
        "ineligible_itc_cgst_paise, ineligible_itc_sgst_paise, ineligible_itc_cess_paise")
                             .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "cancelled"), "id", list(distributed), label="isd.cancelled_bills")
    bill_lines, note_lines = _lines_of(db, [str(b["id"]) for b in bills], [str(r["id"]) for r in returns], [str(r["id"]) for r in rises])
    # A bill in another currency keeps its lines in that currency, and so does a note against it; the return is in rupees.
    bill_lines = {str(b["id"]): in_rupees(b, bill_lines.get(str(b["id"]), [])) for b in bills}
    note_lines = {str(n["id"]): in_rupees(n, note_lines.get(str(n["id"]), [])) for n in [*returns, *rises]}
    return IsdBooks(bills, returns, rises, transfers, cancelled, bill_lines, note_lines, _suppliers(db, firm_id, client_id, [*bills, *returns, *rises, *cancelled]))


def _why_not_the_distributors(bill: dict, lines: Sequence[dict]) -> Optional[str]:
    if bill.get("is_reverse_charge"):
        return REVERSE_CHARGE
    if any(goods_or_services.resolve(recorded=None, hsn_sac_code=ln.get("hsn_sac"))[0] is False for ln in lines):
        return GOODS
    return None


def isd_lines_from_the_books(books: IsdBooks, answers: Mapping[tuple[str, str], tuple[str, ...]], start: str) -> tuple[list[isd.MonthLine], list[dict]]:
    """Every line the distributor's credit comes from or goes back on, and the bills that should not be under it."""
    out: list[isd.MonthLine] = []
    not_shared: list[dict] = []

    def said(row: Mapping) -> dict[str, Any]:
        v = books.suppliers.get(str(row.get("vendor_id"))) or {}
        return {"supplier": str(v.get("name") or ""), "supplier_gstin": str(v.get("gstin") or "")}

    for b in books.bills:
        key = (isd.BILL, str(b["id"]))
        eligible, ineligible = credit_on_a_document(b)
        number, dated = str(b.get("bill_no") or b.get("our_reference") or ""), str(b.get("bill_date") or "")[:10]
        why = _why_not_the_distributors(b, books.bill_lines.get(key[1], ()))
        if why:
            if dated >= start:
                not_shared.append({"id": key[1], "number": number, "dated": dated, **said(b), "why": why})
            continue
        if eligible.nil and ineligible.nil:
            continue
        out.append(isd.MonthLine(isd.Brought(isd.BILL, key[1], eligible, ineligible, used_by=answers.get(key)), number, str(b.get("supplier_invoice_date") or dated)[:10],
                           **said(b), taxable_paise=int(b.get("taxable_amount_paise") or 0), rates=_by_rate(books.bill_lines.get(key[1], ())), earlier=dated < start))
    for kind, rows, no, on in ((isd.PRICE_INCREASE, books.rises, "credit_note_no", "credit_note_date"), (isd.PURCHASE_RETURN, books.returns, "debit_note_no", "debit_note_date")):
        for n in rows:
            key, bill_id = (kind, str(n["id"])), str(n.get("purchase_bill_id") or "")
            eligible, ineligible = credit_on_a_document(n)
            if n.get("is_reverse_charge") or (eligible.nil and ineligible.nil):
                continue
            used = answers.get(key) if key in answers else answers.get((isd.BILL, bill_id)) if bill_id else None
            out.append(isd.MonthLine(isd.Brought(kind, key[1], eligible, ineligible, used_by=used, original=(isd.BILL, bill_id) if bill_id else None), str(n.get(no) or ""),
                               str(n.get(on) or "")[:10], **said(n), taxable_paise=int(n.get("taxable_amount_paise") or 0), rates=_by_rate(books.note_lines.get(key[1], ())),
                               earlier=str(n.get(on) or "")[:10] < start))
    for t in books.transfers:
        back = t["kind"] == isd.CREDIT_NOTE
        kind = isd.TRANSFER_BACK if back else isd.TRANSFER
        out.append(isd.MonthLine(isd.Brought(kind, str(t["id"]), isd.Credit.of(t), isd.NIL, used_by=answers.get((isd.TRANSFER, str(t["id"]))),
                                       original=(isd.TRANSFER, str(t.get("against_id"))) if back else None),
                           str(t["document_no"]), str(t["document_date"])[:10], supplier=str(t.get("supplier_name") or ""), supplier_gstin=str(t["from_gstin"]),
                           taxable_paise=int(t.get("taxable_paise") or 0), rates=_by_rate(t.get("items") or ()),
                           earlier=str(t["document_date"])[:10] < start))
    return out, not_shared
