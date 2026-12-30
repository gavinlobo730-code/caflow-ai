"""What a person records for an Input Service Distributor (POST-B-102): what each recipient turned over, who used a service, credit passed over from a reverse-charge bill, a document
received from a distributor kept elsewhere, and the GSTR-6 as filed. `isd_service` works the month out from these.

A RULE 54(1A) DOCUMENT is not an outward supply and not turnover: it passes the credit of tax paid on reverse charge to the distributor in the same State, it is declared in the GSTR-1 of
the registration that issues it "to transmit the same to the ISD", and none of that credit is reversed or counted as "Net ITC" there (CBIC Circular 260/06/2026-GST, Sr. 5, 6 and 7).

Every row here is read and written on the server's client, naming the firm and the client.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_fy_label, ist_today, preceding_fy
from domain.currency.lines_in_rupees import in_rupees
from domain.day_text import day_text
from domain.gst import goods_or_services, gstin as gstin_rule, isd, registrations as reg, return_period
from domain.money_sentence import rupee_text
from services import client_gst_registration_service as registrations
from services import period_lock_service
from services.isd_books_service import POSTED, RECEIVES, credit_on_a_document, isd_books, isd_lines_from_the_books, isd_months_filed
from services.isd_service import isd_month_answer, month_named, refused, the_distributor
from services.numbering import is_unique_violation, sequence_after

NOT_A_RECIPIENT = "{key} is not a registration of this client that can receive credit from the distributor."
ALREADY_DISTRIBUTED = "This was distributed in {month} ({number}). Use Put it right to change who it went to."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── The recipients ───────────────────────────────────────────────────────────

def _is_a_recipient(key: str, held: Sequence[reg.Registration], places: Sequence[str]) -> bool:
    if len(key) == 2:
        return key in places
    return any(r.gstin == key and r.registration_type in RECEIVES for r in held)


def _places(db, firm_id: str, client_id: str) -> list[str]:
    rows = fetch_all(lambda: privileged_for(db).table("isd_recipient_years").select("id, recipient").eq("firm_id", firm_id).eq("client_id", client_id), label="isd_recipient_years.places")
    return sorted({str(r["recipient"]) for r in rows if len(str(r["recipient"])) == 2})


def record_an_isd_recipients_year(db, firm_id: str, client_id: str, *, recipient: str, place: Optional[str], financial_year: str, turnover_paise: Optional[int],
                                  quarters: Sequence[Optional[int]], operating: bool, by: Optional[str]) -> dict:
    """A recipient's turnover in its State for a year, and for its quarters where the rule falls back on them. A State's code names an establishment that is not registered."""
    key = recipient.strip().upper()
    if len(key) == 2:
        if key not in gstin_rule.VALID_STATE_CODES:
            raise refused(f"'{key}' is not a GST State code.")
        if not (place or "").strip():
            raise refused("Say which establishment this is, for example Pune office. It has no GSTIN to go by.")
    elif not _is_a_recipient(key, registrations.held(db, firm_id, client_id), ()):
        raise refused(NOT_A_RECIPIENT.format(key=key))
    q1, q2, q3, q4 = quarters
    done = privileged_for(db).table("isd_recipient_years").upsert(
        {"firm_id": firm_id, "client_id": client_id, "recipient": key, "place": (place or "").strip() or None if len(key) == 2 else None, "financial_year": financial_year,
         "turnover_paise": turnover_paise, "q1_turnover_paise": q1, "q2_turnover_paise": q2, "q3_turnover_paise": q3, "q4_turnover_paise": q4, "operating": operating, "recorded_by": by,
         "updated_at": _now()}, on_conflict="client_id,recipient,financial_year").execute().data or []
    if not done:
        raise refused("This could not be saved. Try again.", 502)
    return {"recipient": key, "financial_year": financial_year, "turnover_paise": turnover_paise, "quarters": list(quarters), "operating": operating}


def forget_an_unregistered_recipient(db, firm_id: str, client_id: str, state_code: str) -> dict:
    """An establishment recorded by mistake, taken off while nothing has been distributed to it."""
    server = privileged_for(db)
    used = (server.table("isd_documents").select("id, document_no").eq("firm_id", firm_id).eq("client_id", client_id).eq("recipient", state_code).is_("cancelled_at", "null")
            .limit(1).execute().data or [])
    if used:
        raise refused(f"Credit was distributed to it ({used[0]['document_no']}), so it stays. Untick Operating if it is closed.", 409)
    server.table("isd_recipient_years").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("recipient", state_code).execute()
    return {"recipient": state_code}


# ── Who used a service ───────────────────────────────────────────────────────

def _live_document_of(db, firm_id: str, client_id: str, kinds: Sequence[str], source_id: str) -> Optional[dict]:
    """The first live ISD document that carries this bill, note or transfer, or None."""
    server = privileged_for(db)
    lines = (server.table("isd_document_lines").select("id, document_id").eq("firm_id", firm_id).eq("client_id", client_id).in_("source_kind", list(kinds)).eq("source_id", source_id)
             .execute().data or [])
    papers = fetch_all_in(lambda: server.table("isd_documents").select("id, document_no, period, document_date").eq("firm_id", firm_id).eq("client_id", client_id).is_("cancelled_at", "null"),
                          "id", sorted({str(ln["document_id"]) for ln in lines}), label="isd_documents.of_a_source") if lines else []
    return min(papers, key=lambda p: (str(p["document_date"])[:10], str(p["document_no"])), default=None)


def record_who_used_an_isd_service(db, firm_id: str, client_id: str, gstin: Optional[str], *, source_kind: str, source_id: str, to_all: bool, recipients: Sequence[str],
                                   by: Optional[str]) -> dict:
    """Rule 39(1)(c) to (e): the one recipient a service was used by, the several, or all of them."""
    distributor = the_distributor(db, firm_id, client_id, gstin)
    chosen = sorted({r.strip().upper() for r in recipients})
    if to_all == bool(chosen):
        raise refused("Choose who used this service: everyone, or the recipients you name.")
    held, places = registrations.held(db, firm_id, client_id), _places(db, firm_id, client_id)
    for key in chosen:
        if key == distributor.gstin or not _is_a_recipient(key, held, places):
            raise refused(NOT_A_RECIPIENT.format(key=key))
    today = ist_today()
    books = isd_books(db, firm_id, client_id, distributor, (today - timedelta(days=1100)).isoformat(), today.isoformat(), [])
    lines, _ = isd_lines_from_the_books(books, {}, today.isoformat())
    if not any(ln.key == (source_kind, source_id) for ln in lines):
        raise refused("This is not a service in the distributor's books.", 404)
    went = _live_document_of(db, firm_id, client_id, [source_kind], source_id)
    if went:
        raise refused(ALREADY_DISTRIBUTED.format(month=month_named(went["period"]), number=went["document_no"]), 409)
    privileged_for(db).table("isd_service_users").upsert(
        {"firm_id": firm_id, "client_id": client_id, "isd_gstin": distributor.gstin, "source_kind": source_kind, "source_id": source_id, "to_all": to_all, "recipients": chosen,
         "recorded_by": by, "updated_at": _now()}, on_conflict="source_kind,source_id").execute()
    return {"source_kind": source_kind, "source_id": source_id, "to_all": to_all, "recipients": chosen}


# ── Credit passed over from a reverse-charge bill (Rule 54(1A)) ──────────────

def _passing(held: Sequence[reg.Registration], distributor: reg.Registration) -> list[reg.Registration]:
    """The registrations that may: "having the same PAN and State code as an Input Service Distributor" (Rule 54(1A)(a))."""
    return [r for r in held if r.gstin != distributor.gstin and r.files_gstr1_and_3b and r.gstin[:12] == distributor.gstin[:12]]


def _goes_by(row: Mapping, passing: Sequence[reg.Registration], held: Sequence[reg.Registration]) -> Optional[reg.Registration]:
    return next((r for r in passing if reg.belongs_to(row.get("registration_gstin"), r, list(held))), None)


def credit_that_can_be_passed(db, firm_id: str, client_id: str, distributor: reg.Registration, since: str, end: str) -> list[dict]:
    """The reverse-charge service bills of the distributor's own State, and suppliers' credit notes on ones already passed, whose credit has not been handed over."""
    held = registrations.held(db, firm_id, client_id)
    passing = _passing(held, distributor)
    if not passing:
        return []
    bills = [b for b in fetch_all(lambda: db.table("purchase_bills").select(
        "id, vendor_id, bill_no, our_reference, bill_date, supplier_invoice_date, status, is_opening, is_reverse_charge, registration_gstin, taxable_amount_paise, igst_paise, cgst_paise, "
        "sgst_paise, cess_paise, ineligible_itc_igst_paise, ineligible_itc_cgst_paise, ineligible_itc_sgst_paise, ineligible_itc_cess_paise, txn_currency, txn_taxable")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("is_reverse_charge", True).in_("status", list(POSTED)).gte("bill_date", since).lte("bill_date", end), label="isd.reverse_charge")
        if not b.get("is_opening")]
    returns = fetch_all(lambda: db.table("debit_notes").select(
        "id, vendor_id, purchase_bill_id, debit_note_no, debit_note_date, is_reverse_charge, registration_gstin, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise, "
        "ineligible_itc_igst_paise, ineligible_itc_cgst_paise, ineligible_itc_sgst_paise, ineligible_itc_cess_paise, txn_currency, txn_taxable")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("is_reverse_charge", True).eq("status", "issued").gte("debit_note_date", since).lte("debit_note_date", end),
        label="isd.reverse_charge_returns")
    done = _passed(db, firm_id, client_id, [str(b["id"]) for b in bills] + [str(n["purchase_bill_id"]) for n in returns if n.get("purchase_bill_id")] + [str(n["id"]) for n in returns])
    waiting = [(kind, row, by) for kind, row, by in ([("bill", b, _goes_by(b, passing, held)) for b in bills] + [("purchase_return", n, _goes_by(n, passing, held)) for n in returns])
               if by and (kind, str(row["id"])) not in done and (kind == "bill" or ("bill", str(row.get("purchase_bill_id") or "")) in done)]
    names = _supplier_rows(db, firm_id, client_id, [row for _, row, _ in waiting])
    lines = _lines_with_credit(db, [str(row["id"]) for kind, row, _ in waiting if kind == "bill"], [str(row["id"]) for kind, row, _ in waiting if kind != "bill"])
    out = [_passable(kind, row, by, names, in_rupees(row, lines.get(str(row["id"]), []))) for kind, row, by in waiting]
    return sorted((r for r in out if r and r["credit_paise"]), key=lambda r: (r["dated"], r["number"]))


def _passable(kind: str, row: Mapping, by: reg.Registration, names: Mapping[str, dict], lines: Sequence[dict]) -> Optional[dict]:
    """One bill or note as it can be handed over: its lines whose credit is available, which section 17(5) says a blocked one's is not. None where it carries goods."""
    if any(goods_or_services.resolve(recorded=None, hsn_sac_code=ln.get("hsn_sac"))[0] is False for ln in lines):
        return None
    credit, _ = credit_on_a_document(row)
    items: dict[tuple[str, int], dict] = {}
    for ln in lines:
        if ln.get("itc_eligible") is False:
            continue
        at = (str(ln.get("hsn_sac") or ""), int(ln.get("gst_rate_bps") or 0))
        item = items.setdefault(at, {"hsn_sac": at[0], "gst_rate_bps": at[1], "taxable_paise": 0, **isd.NIL.columns()})
        item["taxable_paise"] += int(ln.get("taxable_amount_paise") or 0)
        for h in isd.HEADS:
            item[f"{h}_paise"] += int(ln.get(f"{h}_paise") or 0)
    rows = [items[k] for k in sorted(items)]
    v = names.get(str(row.get("vendor_id"))) or {}
    number, dated = (row.get("bill_no") or row.get("our_reference"), row["bill_date"]) if kind == "bill" else (row.get("debit_note_no"), row["debit_note_date"])
    return {"source_kind": kind, "source_id": str(row["id"]), "number": str(number or ""), "dated": str(dated)[:10], "supplier": str(v.get("name") or ""),
            "supplier_gstin": str(v.get("gstin") or ""), "from_gstin": by.gstin, "taxable_paise": sum(i["taxable_paise"] for i in rows), "credit_paise": credit.total,
            "credit": credit.columns(), "items": rows, "adds_up": isd.credit_total(isd.Credit.of(i) for i in rows) == credit}


def _passed(db, firm_id: str, client_id: str, source_ids: Sequence[str]) -> dict[tuple[str, str], dict]:
    rows = fetch_all_in(lambda: privileged_for(db).table("isd_transfers").select("id, source_kind, source_id, document_no, document_date, from_gstin").eq("firm_id", firm_id)
                        .eq("client_id", client_id).is_("cancelled_at", "null"), "source_id", sorted(set(source_ids)), label="isd_transfers.of_sources") if source_ids else []
    return {(str(r["source_kind"]), str(r["source_id"])): r for r in rows}


def _supplier_rows(db, firm_id: str, client_id: str, rows: Sequence[Mapping]) -> dict[str, dict]:
    ids = sorted({str(r["vendor_id"]) for r in rows if r.get("vendor_id")})
    return {str(v["id"]): v for v in fetch_all_in(lambda: db.table("vendors").select("id, name, gstin").eq("firm_id", firm_id).eq("client_id", client_id), "id", ids,
                                                  label="isd.reverse_charge_suppliers")} if ids else {}


def _lines_with_credit(db, bill_ids: Sequence[str], return_ids: Sequence[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for ln in fetch_all_in(lambda: db.table("purchase_bill_lines").select(
            "id, bill_id, hsn_sac, gst_rate_bps, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise, itc_eligible"), "bill_id", list(bill_ids),
            label="isd.reverse_charge_lines") if bill_ids else []:
        out.setdefault(str(ln["bill_id"]), []).append(ln)
    for ln in fetch_all_in(lambda: db.table("debit_note_lines").select(
            "id, debit_note_id, hsn_sac, gst_rate_bps, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise, itc_eligible"), "debit_note_id", list(return_ids),
            label="isd.reverse_charge_return_lines") if return_ids else []:
        out.setdefault(str(ln["debit_note_id"]), []).append(ln)
    return out


def pass_credit_to_an_isd(db, firm_id: str, client_id: str, gstin: Optional[str], *, source_kind: str, source_id: str, dated: str, by: Optional[str]) -> dict:
    """Issue the Rule 54(1A) invoice (or, for a supplier's credit note, its credit note) that hands a reverse-charge bill's credit to the distributor, all of what is available: the part
    section 17(5) blocks is not, and stays where the tax was paid, given back in that registration's own Table 4(B)(1)."""
    distributor = the_distributor(db, firm_id, client_id, gstin)
    today = ist_today()
    if dated > today.isoformat():
        raise refused("This cannot be dated on a day that has not come.")
    since = (today - timedelta(days=1100)).isoformat()
    row = next((r for r in credit_that_can_be_passed(db, firm_id, client_id, distributor, since, today.isoformat()) if (r["source_kind"], r["source_id"]) == (source_kind, source_id)), None)
    if row is None:
        raise refused("Only the credit of a reverse-charge service bill in the distributor's own State can be passed over, once.", 404)
    if not row["adds_up"]:
        raise refused("The tax on this bill's lines does not add up to its credit, so its invoice cannot say the tax at each rate. Correct the bill first.")
    if dated < row["dated"]:
        raise refused(f"The bill is dated {day_text(row['dated'])}, so its credit cannot be passed over before that.")
    # It is declared in that registration's GSTR-1, so a month whose return is filed is closed to it.
    period_lock_service.assert_open(db, firm_id, client_id, dated, outward=True)
    server = privileged_for(db)
    back = source_kind == "purchase_return"
    against = None
    if back:
        note = db.table("debit_notes").select("id, purchase_bill_id").eq("id", source_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or []
        against = _passed(db, firm_id, client_id, [str(note[0]["purchase_bill_id"])]).get(("bill", str(note[0]["purchase_bill_id"]))) if note else None
        if against is None:
            raise refused("The bill's own credit has not been passed over, so there is nothing for this to reduce.", 409)
    lead = f"{'RCC' if back else 'RCI'}/{ist_fy_label(dated)[2:]}/"
    used = fetch_all(lambda: server.table("isd_transfers").select("id, document_no").eq("firm_id", firm_id).eq("client_id", client_id).eq("from_gstin", row["from_gstin"]),
                     label="isd_transfers.numbers")
    credit = row["credit"]
    try:
        made = server.table("isd_transfers").insert({
            "firm_id": firm_id, "client_id": client_id, "from_gstin": row["from_gstin"], "isd_gstin": distributor.gstin, "kind": "credit_note" if back else "invoice",
            "document_no": f"{lead}{sequence_after((r['document_no'] for r in used), lead):04d}", "document_date": dated, "source_kind": source_kind, "source_id": source_id,
            "source_date": row["dated"],
            "against_id": against["id"] if against else None, "supplier_gstin": row["supplier_gstin"] or None, "supplier_name": row["supplier"] or None, "supplier_invoice_no": row["number"],
            "taxable_paise": row["taxable_paise"], "igst_paise": credit["igst_paise"], "cgst_paise": credit["cgst_paise"], "sgst_paise": credit["sgst_paise"],
            "cess_paise": credit["cess_paise"], "items": row["items"], "created_by": by}).execute().data or []
    except Exception as exc:
        if is_unique_violation(exc):
            raise refused("Somebody passed this credit over a moment ago. Open the month again.", 409) from exc
        raise
    if not made:
        raise refused("This could not be saved. Try again.", 502)
    return {"id": str(made[0]["id"]), "document_no": made[0]["document_no"], "from_gstin": row["from_gstin"], "isd_gstin": distributor.gstin}


def isd_month_on_screen(db, firm_id: str, client_id: str, gstin: Optional[str], period: str) -> dict[str, Any]:
    """The distributor's month, and beside it the reverse-charge credit of its State still to be handed over, up to that month's end."""
    answer = isd_month_answer(db, firm_id, client_id, gstin, period)
    distributor = the_distributor(db, firm_id, client_id, answer["gstin"])
    since = fy_bounds(preceding_fy(ist_fy_label(answer["first_day"])))[0]
    return {**answer, "to_pass": credit_that_can_be_passed(db, firm_id, client_id, distributor, since, answer["last_day"])}


def _one_transfer(db, firm_id: str, client_id: str, transfer_id: str) -> dict:
    rows = (privileged_for(db).table("isd_transfers").select("id, from_gstin, isd_gstin, kind, document_no, document_date, cancelled_at").eq("id", transfer_id).eq("firm_id", firm_id)
            .eq("client_id", client_id).limit(1).execute().data or [])
    if not rows or rows[0].get("cancelled_at"):
        raise refused("Document not found.", 404)
    return rows[0]


def take_back_passed_credit(db, firm_id: str, client_id: str, transfer_id: str, by: Optional[str]) -> dict:
    """Cancel a Rule 54(1A) document while its credit is still here: not distributed, not answered by a credit note, and in a month whose GSTR-1 is not filed."""
    row = _one_transfer(db, firm_id, client_id, transfer_id)
    went = _live_document_of(db, firm_id, client_id, [isd.TRANSFER, isd.TRANSFER_BACK], transfer_id)
    if went:
        raise refused(f"Its credit was distributed in {month_named(went['period'])} ({went['document_no']}). Take that month's distribution back first.", 409)
    server = privileged_for(db)
    answered = (server.table("isd_transfers").select("id, document_no").eq("firm_id", firm_id).eq("client_id", client_id).eq("against_id", transfer_id).is_("cancelled_at", "null")
                .limit(1).execute().data or [])
    if answered:
        raise refused(f"Credit note {answered[0]['document_no']} answers it. Take that back first.", 409)
    period_lock_service.assert_open(db, firm_id, client_id, str(row["document_date"])[:10], outward=True)
    done = server.table("isd_transfers").update({"cancelled_at": _now(), "cancelled_by": by}).eq("id", transfer_id).eq("firm_id", firm_id).eq("client_id", client_id).is_(
        "cancelled_at", "null").execute().data
    if not done:
        raise refused("Somebody took this back a moment ago.", 409)
    return {"id": transfer_id, "document_no": row["document_no"]}


# ── A document from a distributor kept elsewhere ─────────────────────────────

def _the_receiver(db, firm_id: str, client_id: str, gstin: Optional[str]) -> reg.Registration:
    registration = registrations.resolve(db, firm_id, client_id, gstin)
    if not registration.files_gstr1_and_3b:
        raise refused(f"{registration.gstin} files no GSTR-3B, so it takes no credit from a distributor.")
    return registration


def record_a_received_isd_document(db, firm_id: str, client_id: str, gstin: Optional[str], *, isd_gstin: str, kind: str, document_no: str, document_date: str, period: str,
                                   eligible: isd.Credit, ineligible: isd.Credit, by: Optional[str]) -> dict:
    """An ISD invoice or credit note of a distributor whose books are not here. `period` is the month whose GSTR-2B shows it."""
    receiver = _the_receiver(db, firm_id, client_id, gstin)
    sender = isd_gstin.strip().upper()
    wrong = gstin_rule.problem_with(sender)
    if wrong:
        raise refused(wrong)
    if sender[2:12] != receiver.gstin[2:12] or sender == receiver.gstin:
        raise refused("A distributor shares the PAN of the registrations it serves (CGST Act section 20). Check its GSTIN.")
    if any(r.gstin == sender for r in registrations.held(db, firm_id, client_id)):
        raise refused("This distributor's books are kept here, so its documents come from its own GSTR-6 and are not typed.", 409)
    if document_date > ist_today().isoformat():
        raise refused("This cannot be dated on a day that has not come.")
    if eligible.nil and ineligible.nil:
        raise refused("Enter the credit on the document.")
    elsewhere = sender[:2] != receiver.gstin[:2] or receiver.registration_type in (reg.SEZ_UNIT, reg.SEZ_DEVELOPER)
    if elsewhere and (eligible.cgst or eligible.sgst or ineligible.cgst or ineligible.sgst):
        raise refused("Credit that reaches another State, or a unit in a Special Economic Zone, is integrated tax (Rule 39(1)(j)). Check the heads on the document.")
    if period[2:] + period[:2] < document_date[:4] + document_date[5:7]:
        raise refused("Its month is the one whose GSTR-2B shows it, which cannot be before the document.")
    period_lock_service.assert_open(db, firm_id, client_id, return_period.resolve(period, reg.MONTHLY).end, and_say=" If its credit was not in that return, choose the month whose return takes it.")
    try:
        made = privileged_for(db).table("isd_documents").insert({
            "firm_id": firm_id, "client_id": client_id, "origin": "received", "isd_gstin": sender, "period": period, "recipient": receiver.gstin, "kind": kind, "form_table": "5",
            "document_no": document_no.strip().upper(), "document_date": document_date, "eligible_igst_paise": eligible.igst, "eligible_cgst_paise": eligible.cgst,
            "eligible_sgst_paise": eligible.sgst, "eligible_cess_paise": eligible.cess, "ineligible_igst_paise": ineligible.igst, "ineligible_cgst_paise": ineligible.cgst,
            "ineligible_sgst_paise": ineligible.sgst, "ineligible_cess_paise": ineligible.cess, "created_by": by}).execute().data or []
    except Exception as exc:
        if is_unique_violation(exc):
            raise refused("A document of this number from this distributor is already recorded for the year.", 409) from exc
        raise
    if not made:
        raise refused("This could not be saved. Try again.", 502)
    return {"id": str(made[0]["id"]), "document_no": made[0]["document_no"], "recipient": receiver.gstin}


def take_back_a_received_isd_document(db, firm_id: str, client_id: str, document_id: str, by: Optional[str]) -> dict:
    """Take off a document typed by mistake, while the month it is in is open. What was typed stays on the row."""
    server = privileged_for(db)
    rows = (server.table("isd_documents").select("id, document_no, period").eq("id", document_id).eq("firm_id", firm_id).eq("client_id", client_id).eq("origin", "received")
            .is_("cancelled_at", "null").limit(1).execute().data or [])
    if not rows:
        raise refused("Document not found.", 404)
    period_lock_service.assert_open(db, firm_id, client_id, return_period.resolve(str(rows[0]["period"]), reg.MONTHLY).end)
    done = (server.table("isd_documents").update({"cancelled_at": _now(), "cancelled_by": by}).eq("id", document_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .is_("cancelled_at", "null").execute().data)
    if not done:
        raise refused("Somebody took this back a moment ago.", 409)
    return {"id": document_id, "document_no": rows[0]["document_no"]}


def isd_documents_received(db, firm_id: str, client_id: str, gstin: Optional[str]) -> dict[str, Any]:
    """Every live ISD invoice and credit note this registration received, the latest first, each with the month whose GSTR-3B takes it. One whose GSTR-6 is not recorded as filed has none."""
    receiver = _the_receiver(db, firm_id, client_id, gstin)
    server = privileged_for(db)
    rows = fetch_all(lambda: server.table("isd_documents").select(
        "id, origin, isd_gstin, period, kind, document_no, document_date, eligible_igst_paise, eligible_cgst_paise, eligible_sgst_paise, eligible_cess_paise, ineligible_igst_paise, "
        "ineligible_cgst_paise, ineligible_sgst_paise, ineligible_cess_paise").eq("firm_id", firm_id).eq("client_id", client_id).eq("recipient", receiver.gstin).is_("cancelled_at", "null"),
        label="isd_documents.of_a_receiver")
    filed = {(str(r["isd_gstin"]), str(r["period"])): date.fromisoformat(str(r["filed_on"])[:10]) for r in fetch_all(
        lambda: server.table("isd_returns").select("id, isd_gstin, period, filed_on").eq("firm_id", firm_id).eq("client_id", client_id), label="isd_returns.of_a_client")} if rows else {}
    out = []
    for r in sorted(rows, key=lambda x: (str(x["document_date"])[:10], str(x["document_no"])), reverse=True):
        day = filed.get((str(r["isd_gstin"]), str(r["period"])))
        month = str(r["period"]) if r["origin"] == "received" else (isd.gstr2b_month(day) if day else None)
        eligible, ineligible = isd.Credit.of(r, "eligible_"), isd.Credit.of(r, "ineligible_")
        out.append({"id": str(r["id"]), "document_no": r["document_no"], "document_date": str(r["document_date"])[:10], "kind": r["kind"], "isd_gstin": r["isd_gstin"],
                    "typed": r["origin"] == "received", "taken_in": month_named(month) if month else None, "eligible_paise": eligible.total, "ineligible_paise": ineligible.total,
                    "eligible": eligible.columns(), "ineligible": ineligible.columns()})
    return {"gstin": receiver.gstin, "documents": out}


def isd_month_of_a_run(db, firm_id: str, client_id: str, run_id: str) -> dict[str, str]:
    """The distributor and the month of one issue, for the ledger entry that names it. One taken back still answers: its entry and the reversal of it stay in the books."""
    rows = (privileged_for(db).table("isd_documents").select("id, isd_gstin, period").eq("firm_id", firm_id).eq("client_id", client_id).eq("origin", "issued").eq("run_id", run_id)
            .limit(1).execute().data or [])
    if not rows:
        raise refused("Document not found.", 404)
    return {"gstin": str(rows[0]["isd_gstin"]), "period": str(rows[0]["period"])}


# ── The return as filed ──────────────────────────────────────────────────────

def record_an_isd_month_filed(db, firm_id: str, client_id: str, gstin: Optional[str], period: str, *, filed_on: str, arn: str, by: Optional[str]) -> dict[str, Any]:
    """Record the GSTR-6 the CA filed on the portal. A month with nothing distributed is a nil return, which is mandatory (GSTN's GSTR-6 FAQ 2).
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing is sent from here."""
    distributor = the_distributor(db, firm_id, client_id, gstin)
    window = return_period.resolve(period, reg.MONTHLY)
    if filed_on > ist_today().isoformat():
        raise refused("Filed on: that day has not come yet.")
    if filed_on <= window.end:
        raise refused(f"Filed on: the return for {month_named(window.key)} is filed after the month ends.")
    privileged_for(db).rpc("record_isd_return", {"p_firm_id": firm_id, "p_client_id": client_id, "p_isd_gstin": distributor.gstin, "p_period": window.key, "p_filed_on": filed_on,
                                                 "p_arn": arn, "p_by": by}).execute()
    return {"isd_gstin": distributor.gstin, "period": window.key, "filed_on": filed_on, "arn": arn, "month": month_named(window.key),
            "too_late_for": _returns_filed_without_it(db, firm_id, client_id, distributor.gstin, window.key, filed_on)}


def _returns_filed_without_it(db, firm_id: str, client_id: str, isd_gstin: str, period: str, filed_on: str) -> Optional[str]:
    """A recipient's GSTR-3B already recorded as filed for the month this GSTR-6 reaches was worked out before the credit was here. No later return adds it, so it is said once, now."""
    month = isd.gstr2b_month(date.fromisoformat(filed_on))
    papers = fetch_all(lambda: privileged_for(db).table("isd_documents").select(
        "id, recipient, kind, eligible_igst_paise, eligible_cgst_paise, eligible_sgst_paise, eligible_cess_paise").eq("firm_id", firm_id).eq("client_id", client_id).eq("origin", "issued")
        .eq("isd_gstin", isd_gstin).eq("period", period).is_("cancelled_at", "null"), label="isd_documents.of_a_month")
    to = sorted({str(p["recipient"]) for p in papers if len(str(p["recipient"])) == 15})
    if not to:
        return None
    done = sorted({str(r["gstin"]) for r in fetch_all_in(lambda: db.table("gstr3b_returns").select("id, gstin").eq("firm_id", firm_id).eq("client_id", client_id).eq("period", month).eq(
        "status", "submitted"), "gstin", to, label="gstr3b_returns.of_recipients")})
    if not done:
        return None
    credit = sum((-1 if p["kind"] == isd.CREDIT_NOTE else 1) * isd.Credit.of(p, "eligible_").total for p in papers if str(p["recipient"]) in done)
    return (f"The GSTR-3B of {month_named(month)} is already recorded as filed for {isd.named_people(done)}. Check that it carries this credit of {rupee_text(credit)}: no later return "
            "worked out here will add it.")


def take_back_an_isd_filing(db, firm_id: str, client_id: str, gstin: Optional[str], period: str) -> dict[str, Any]:
    """Take off a filing recorded by mistake. What the month distributed stays, and can be changed again."""
    distributor = the_distributor(db, firm_id, client_id, gstin)
    key = return_period.resolve(period, reg.MONTHLY).key
    if key not in isd_months_filed(db, firm_id, client_id, distributor.gstin):
        raise refused("This month is not recorded as filed.", 409)
    privileged_for(db).table("isd_returns").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("isd_gstin", distributor.gstin).eq("period", key).execute()
    return {"isd_gstin": distributor.gstin, "period": key, "month": month_named(key)}
