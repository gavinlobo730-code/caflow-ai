"""What a client credited to a supplier, and withheld, earlier in the year than its books came here (POST-B-139, migration 874).

THE LIMITS OF SECTION 194 ARE THE YEAR'S. s.194C(5)'s proviso and its siblings measure what was credited or paid to one person "during the
financial year" (the 2025 Act's s.393(1) keeps the aggregate), so a client that moves its books here in October has a year that began in
April. Opening documents cannot say it: they hold what is still OWED, and a bill credited in May and settled in June is owed nothing and
counts all the same. The owner decided on 14-12-2026 that the CA records it, for each supplier and section.

IT IS COUNTED AND NEVER REPORTED. `services/vendor_tds.aggregate_so_far` adds the figure to the supplier's year and credits the tax
(s.200), and no statement built here carries it: it was reported on the statements filed from where the books were then.

THE ONE DOUBLE COUNT IS NAMED. The figure covers the year up to a day; a bill of that supplier recorded here on or before that day is in
both, and each row says how many there are and what they come to.

RENT IS NOT ASKED FOR. s.194-I is tested on each month's rent (POST-A-723), so nothing before this month bears on it, and a section with no
yearly limit has nothing to add up.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_today

TABLE_LABEL = "tds earlier in the year"


def section_problem(section: str, financial_year: str) -> Optional[str]:
    """Why nothing can be carried in for a section, or None."""
    from domain.tds.residency import deduction_section_refusal
    from domain.tds.section_rates import is_monthly, tds_rates_for
    refused = deduction_section_refusal(section, financial_year)
    if refused:
        return refused
    if is_monthly(section, financial_year):
        return "Rent under section 194-I is tested month by month, so what was paid in earlier months of the year does not change the tax. Nothing needs recording."
    rule = tds_rates_for(financial_year).sections.get(section)
    if rule is None or rule.aggregate_threshold_paise is None:
        return f"Section {section} has no limit on the year's total, so there is nothing to add up."
    return None


def sections_that_add_up(financial_year: str) -> list[dict]:
    """The sections the form offers, with their plain names."""
    from domain.tds.section_labels import label_of
    from domain.tds.section_rates import tds_rates_for
    return [{"section": s, "label": label_of(s, financial_year)} for s in tds_rates_for(financial_year).sections
            if section_problem(s, financial_year) is None]


def _supplier(db, firm_id: str, client_id: str, vendor_id: str) -> dict:
    got = (db.table("vendors").select("id, name, residential_status").eq("id", vendor_id).eq("firm_id", firm_id).eq("client_id", client_id)
           .limit(1).execute().data) or []
    if not got:
        raise HTTPException(status_code=404, detail="That supplier is not one of this client's suppliers.")
    return got[0]


def rows(db, firm_id: str, client_id: str, financial_year: str) -> list[dict]:
    """Each row with its supplier's name, and the bills recorded here that its figure already covers."""
    kept = fetch_all(lambda: privileged_for(db).table("vendor_tds_carried_in")
                     .select("id, vendor_id, financial_year, section, credited_paise, tds_paise, up_to, note, updated_at")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("financial_year", financial_year), key="id", label=TABLE_LABEL)
    if not kept:
        return []
    names = {str(v["id"]): v.get("name") or "" for v in
             fetch_all(lambda: db.table("vendors").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id), key="id",
                       label=f"{TABLE_LABEL}: suppliers")}
    first = fy_bounds(financial_year)[0]
    ids = sorted({str(r["vendor_id"]) for r in kept})
    last = max(str(r["up_to"])[:10] for r in kept)
    bills = fetch_all(lambda: db.table("purchase_bills").select("id, vendor_id, bill_date, taxable_amount_paise, tds_section")
                      .eq("firm_id", firm_id).eq("client_id", client_id).in_("vendor_id", ids).neq("status", "cancelled").is_("deleted_at", "null")
                      .gte("bill_date", str(first)).lte("bill_date", last), key="id", label=f"{TABLE_LABEL}: bills")
    from domain.tds.section_rates import aggregate_counts
    out = []
    for r in kept:
        twice = [b for b in bills if str(b.get("vendor_id")) == str(r["vendor_id"]) and str(b.get("bill_date") or "")[:10] <= str(r["up_to"])[:10]
                 and aggregate_counts(r["section"], b.get("tds_section") or "", financial_year)]
        out.append({**r, "vendor_name": names.get(str(r["vendor_id"]), ""),
                    "also_recorded_here": {"count": len(twice), "credited_paise": sum(int(b.get("taxable_amount_paise") or 0) for b in twice)}})
    return sorted(out, key=lambda r: (r["vendor_name"].lower(), r["section"]))


def suppliers_of_the_old_books(db, firm_id: str, client_id: str, financial_year: str) -> list[dict]:
    """The suppliers the client's old books credited in the year and nothing is recorded for up to that day (POST-A-945): whoever is under TDS among them needs a row,
    because the year's limits are tested on what is recorded. The amounts are as credited there, any GST included."""
    from services.carried_over_voucher_service import credited_to_suppliers
    first, last = (str(d) for d in fy_bounds(financial_year))
    held = credited_to_suppliers(db, firm_id, client_id, first, last)
    if not held:
        return []
    covered: dict[str, str] = {}
    for r in fetch_all(lambda: privileged_for(db).table("vendor_tds_carried_in").select("id, vendor_id, up_to").eq("firm_id", firm_id)
                       .eq("client_id", client_id).eq("financial_year", financial_year), key="id", label=TABLE_LABEL):
        covered[str(r["vendor_id"])] = max(covered.get(str(r["vendor_id"]), ""), str(r["up_to"])[:10])
    vendors = {str(v["id"]): v for v in fetch_all(
        lambda: db.table("vendors").select("id, name, tds_applicable, residential_status").eq("firm_id", firm_id).eq("client_id", client_id), key="id",
        label=f"{TABLE_LABEL}: suppliers")}
    out = [{"vendor_id": v, "vendor_name": (vendors.get(v) or {}).get("name") or "", "marked_for_tds": bool((vendors.get(v) or {}).get("tds_applicable")), **amounts}
           for v, amounts in held.items() if covered.get(v, "") < amounts["last_day"]]
    return sorted(out, key=lambda r: (not r["marked_for_tds"], -r["credited_paise"], r["vendor_name"].lower()))


def save(db, firm_id: str, client_id: str, *, vendor_id: str, financial_year: str, section: str, credited_paise: int, tds_paise: int,
         up_to: str, note: Optional[str], actor_id: Optional[str]) -> dict:
    """Record one row, or replace the one this supplier, section and year already has."""
    from domain.tds.residency import is_non_resident
    key = str(section or "").strip().upper()
    if (problem := section_problem(key, financial_year)):
        raise HTTPException(status_code=422, detail=problem)
    supplier = _supplier(db, firm_id, client_id, vendor_id)
    if is_non_resident(supplier.get("residential_status")):
        raise HTTPException(status_code=422, detail="This supplier is recorded as non-resident. Section 195 has no yearly limit, so there is nothing to add up.")
    first, last = (str(d) for d in fy_bounds(financial_year))
    if not first <= up_to <= last:
        raise HTTPException(status_code=422, detail=f"The last day covered has to be in {financial_year}.")
    if up_to > ist_today().isoformat():
        raise HTTPException(status_code=422, detail="The last day covered has not come yet.")
    if tds_paise > credited_paise:
        raise HTTPException(status_code=422, detail="The tax deducted cannot be more than what was credited.")
    kept = (privileged_for(db).table("vendor_tds_carried_in").upsert(
        {"firm_id": firm_id, "client_id": client_id, "vendor_id": vendor_id, "financial_year": financial_year, "section": key,
         "credited_paise": credited_paise, "tds_paise": tds_paise, "up_to": up_to, "note": (note or "").strip() or None,
         "updated_by": actor_id, "updated_at": datetime.now(timezone.utc).isoformat()},
        on_conflict="client_id,vendor_id,financial_year,section").execute().data) or []
    return kept[0] if kept else {"vendor_id": vendor_id, "section": key, "credited_paise": credited_paise, "tds_paise": tds_paise, "up_to": up_to}


def remove(db, firm_id: str, client_id: str, row_id: str) -> dict:
    gone = (privileged_for(db).table("vendor_tds_carried_in").delete().eq("id", row_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .execute().data) or []
    if not gone:
        raise HTTPException(status_code=404, detail="That entry is not on this client's list.")
    return gone[0]
