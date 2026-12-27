"""The payments nothing was deducted from that the residents' statement carries, read from the books (POST-A-940).

The rule, and what each letter means, is `domain/tds/nothing_deducted`. This reads three things for the quarter: the bills and advances under a certificate
for no deduction, the client's register of declarations for the year, and the bills of the suppliers whose PAN is on that register. Each read is bounded by
what it is looking for, never by the quarter's ledger: a certificate number that is there, or a supplier who gave a declaration.

A payment the books say nothing about is not here, and `BELOW_THE_LIMIT_NOTE` says so on the statement.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from core.db_paging import fetch_all
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.tds import nothing_deducted as rule
from domain.tds.no_deduction_declaration import is_2025_act_year
from services import no_deduction_declaration_service as register

_IDS_A_REQUEST = 200


@dataclass
class NothingDeducted:
    #: Events in the shape every deduction takes, each with its `reason` (`rule.Reason`).
    events: list[dict] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    #: The register's declarations for the year, for the test of a payment tax WAS deducted from.
    declared: list[rule.Declared] = field(default_factory=list)


def _bills_under_a_certificate(db, firm_id: str, client_id: str, statuses: tuple, start: str, end: str) -> list[dict]:
    rows = fetch_all(lambda: db.table("purchase_bills").select("*")
                     .eq("firm_id", firm_id).eq("client_id", client_id).in_("status", list(statuses))
                     .eq("tds_paise", 0).neq("tds_certificate_no", "")
                     .gte("bill_date", start).lte("bill_date", end))
    return [r for r in rows if r.get("tds_certificate_no")]


def _suppliers_with_these_pans(db, firm_id: str, client_id: str, pans: list[str]) -> dict[str, dict]:
    if not pans:
        return {}
    rows = fetch_all(lambda: db.table("vendors").select("id, name, pan, tds_section, residential_status")
                     .eq("firm_id", firm_id).eq("client_id", client_id).in_("pan", pans))
    return {r["id"]: r for r in rows}


def _untaxed_bills_of(db, firm_id: str, client_id: str, statuses: tuple, vendor_ids: list[str], start: str, end: str) -> list[dict]:
    out: list[dict] = []
    for i in range(0, len(vendor_ids), _IDS_A_REQUEST):
        chunk = vendor_ids[i:i + _IDS_A_REQUEST]
        out += fetch_all(lambda chunk=chunk: db.table("purchase_bills").select("*")
                         .eq("firm_id", firm_id).eq("client_id", client_id).in_("status", list(statuses))
                         .eq("tds_paise", 0).in_("vendor_id", chunk)
                         .gte("bill_date", start).lte("bill_date", end))
    return out


def _event(row: dict, kind: str, as_event: Callable[..., dict], supplier: dict) -> dict:
    """The document as a deduction event, with the section its supplier's record names where the document has none (TDS is off on a supplier whose
    declaration holds, and the bill then keeps no section of its own), and without what an earlier advance already reported."""
    e = as_event(row, kind=kind)
    e["section"] = e.get("section") or str(supplier.get("tds_section") or "").strip()
    e["base_paise"] = max(0, int(e.get("base_paise") or 0) - int(row.get("tds_advance_adjusted_paise") or 0))
    return e


def read(db, firm_id: str, client_id: str, fy: str, start: str, end: str, *, statuses: tuple, advances: list[dict], typed: list[dict],
         as_event: Callable[..., dict]) -> NothingDeducted:
    """What the quarter's statement carries with nothing deducted. `advances` and `typed` are the quarter's untaxed ones, which the caller has read."""
    out = NothingDeducted(declared=register.in_force_for(firm_id, client_id, fy))
    suppliers = _suppliers_with_these_pans(db, firm_id, client_id, sorted({d.pan for d in out.declared}))
    bills = {r["id"]: r for r in _bills_under_a_certificate(db, firm_id, client_id, statuses, start, end)}
    for r in _untaxed_bills_of(db, firm_id, client_id, statuses, sorted(suppliers), start, end):
        bills.setdefault(r["id"], r)
    no_section: dict[str, int] = {}
    wrong_section: dict[tuple[str, str, str], int] = {}
    for kind, row in [("bill", r) for r in bills.values()] + [("advance", r) for r in advances] + [("typed", r) for r in typed]:
        supplier = suppliers.get(str(row.get("vendor_id") or ""), {})
        e = _event(row, kind, as_event, supplier)
        if e["base_paise"] <= 0 or e["section"] == "195":
            continue
        pan = supplier.get("pan") or e.get("deductee_pan")
        e["reason"] = rule.reason_for(section=e["section"], pan=pan, on_date=e["on_date"], fy=fy, certificate_no=e.get("certificate_no"),
                                      declarations=out.declared)
        if e["reason"]:
            out.events.append(e)
            continue
        held = rule.in_force(out.declared, pan=pan, on_date=e["on_date"], fy=fy)
        name = str(supplier.get("name") or e.get("deductee_name"))
        if held and not e["section"]:
            no_section[name] = no_section.get(name, 0) + e["base_paise"]
        elif held:
            key = (name, held[0].words, e["section"])
            wrong_section[key] = wrong_section.get(key, 0) + e["base_paise"]
    out.gaps += [f"{name} gave a declaration and was paid {rupee_text(paise)} with no tax deducted, but its record names no TDS section, so the payments are not "
                 "on this statement. Record the section on the supplier and prepare the statement again." for name, paise in sorted(no_section.items())]
    out.gaps += [f"{name} gave {words} and was paid {rupee_text(paise)} under section {section} with no tax deducted. That declaration does not reach section "
                 f"{section}, so the payments are not on this statement: check whether tax was due on them." for (name, words, section), paise in sorted(wrong_section.items())]
    return out


def deducted_all_the_same(taxed: list[dict], vendors: dict[str, dict], declared: list[rule.Declared], fy: str) -> list[str]:
    """A payee whose declaration had been received and from whom tax was deducted, one sentence a payee."""
    if not declared:
        return []
    found: dict[str, list] = {}
    for e in taxed:
        vendor = vendors.get(e.get("vendor_id") or "", {})
        pan = vendor.get("pan") or e.get("deductee_pan")
        held = [d for d in rule.in_force(declared, pan=pan, on_date=e["on_date"], fy=fy) if d.reaches(e["section"])]
        if held:
            entry = found.setdefault(str(vendor.get("name") or e.get("deductee_name")), [held[-1], 0])
            entry[1] += int(e["tds_paise"])
    return [f"{rupee_text(paise)} of tax was deducted from {name} although {d.words} had been received from it on {day_text(d.received_on)}. No tax is deducted "
            "while such a declaration holds. If it does, turn TDS off on the supplier for the payments to come; the tax already deducted stays on this statement "
            "and the supplier claims it." for name, (d, paise) in sorted(found.items())]


def summary(events: list[dict], fy: str) -> dict:
    """What the statement says about these rows, in numbers and one sentence."""
    law = "rule 211(4) and section 393(4), Table Sl. No. 8" if is_2025_act_year(fy) else "rule 31A(4)(v) to (vii)"
    count, paid = len(events), sum(int(e["base_paise"]) for e in events)
    said = (f"{count} payment{'' if count == 1 else 's'} of {rupee_text(paid)} {'is' if count == 1 else 'are'} on this statement with no tax deducted, "
            f"{'with' if count == 1 else 'each with'} the reason recorded for {'it' if count == 1 else 'them'} ({law}). " if count else "")
    return {"count": count, "payment_paise": paid, "sentence": said + BELOW_THE_LIMIT_NOTE}


BELOW_THE_LIMIT_NOTE = (
    "A payment with nothing deducted is on the statement only where a certificate for no deduction, the payee's own declaration or a transporter's declaration "
    "is recorded. One that was only below its section's limit is not.")
