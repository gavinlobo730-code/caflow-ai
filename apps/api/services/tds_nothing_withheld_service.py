"""Reads for `domain/tds/nothing_withheld` (POST-A-090): which of a client's suppliers near or pass a TDS limit with nothing withheld.

WHAT IS READ, AND HOW LITTLE. The chart first: a client none of whose expense ledgers names a payment of the kind, and none of whose
    unmarked suppliers names a section, is answered there and reads nothing more. Then the year's bills that carry no TDS section, headers
    only, and of their lines only those booked to a ledger that names one, in rupees whatever the bill was in. A person's typed deductions, other bills and figure brought in
    from the old books are read last, and only for somebody already near the limit: tax withheld there silences the finding.

A PERSON IS A PAN, as every TDS aggregate here treats one (POST-A-444); a supplier with no usable PAN is their own record.

Only for a RESIDENT: s.195 has no limit and its own rules. Only for a supplier NOT marked TDS-applicable: the engine deals with the rest on
every bill. Only bills received: a draft has credited nobody.
"""
from __future__ import annotations

from datetime import date

from core.db_paging import fetch_all, fetch_all_in
from core.ist_clock import fy_bounds
from domain.accounting import opening_documents
from domain.accounting.for_cash import is_many_sellers
from domain.currency.lines_in_rupees import amount_in_rupees
from domain.income_tax import assessee
from domain.tds import nothing_withheld as rule
from domain.tds import section_rates
from domain.tds.manual_register import usable_pan_key

#: A supplier's own section this check can measure against: one with a limit, that charges what a bill is raised for.
_ON_A_RECORD = frozenset({"194A", "194C", "194H", "194I", "194J"})


def _recorded_section(vendor: dict, fy: str) -> str | None:
    section = str(vendor.get("tds_section") or "").upper().strip()
    return section if section and section_rates.parent_of(section, fy) in _ON_A_RECORD and section in section_rates.tds_rates_for(fy).sections else None


def find(db, *, firm_id: str, client_id: str, as_of: date) -> list[rule.Found]:
    ledgers = {
        str(a["id"]): (a.get("account_name"), rule.section_for_ledger(a.get("account_name")))
        for a in _expense_accounts(db, firm_id, client_id)}
    named = [i for i, (_name, section) in ledgers.items() if section]
    vendors = {
        str(v["id"]): v
        for v in fetch_all(lambda: (db.table("vendors")
                                    .select("id, name, pan, tds_applicable, tds_section, residential_status, interest_threshold_class, "
                                            "interest_payee_institution")
                                    .eq("firm_id", firm_id).eq("client_id", client_id)), label="tds_nothing_withheld.vendors")
        if not v.get("tds_applicable") and v.get("residential_status") != "non_resident"}
    if not vendors or not (named or any(v.get("tds_section") for v in vendors.values())):
        return []
    found: list[rule.Found] = []
    for fy in rule.years_to_check(as_of):
        found += _one_year(db, firm_id, client_id, fy, as_of, vendors, ledgers, named)
    return found


def _expense_accounts(db, firm_id: str, client_id: str) -> list[dict]:
    """The expense ledgers a bill of this client may name: its own, and the firm's shared ones."""
    own = fetch_all(lambda: (db.table("chart_of_accounts").select("id, account_name").eq("firm_id", firm_id).eq("account_type", "Expense")
                             .eq("client_id", client_id)), label="tds_nothing_withheld.own_chart")
    shared = fetch_all(lambda: (db.table("chart_of_accounts").select("id, account_name").eq("firm_id", firm_id).eq("account_type", "Expense")
                                .is_("client_id", "null")), label="tds_nothing_withheld.shared_chart")
    return own + shared


def _one_year(db, firm_id: str, client_id: str, fy: str, as_of: date, vendors: dict, ledgers: dict, named: list[str]) -> list[rule.Found]:
    from services.vendor_tds import rent_months_of, spread_over
    first, last = fy_bounds(fy)
    bills = [b for b in opening_documents.without_carried_over(fetch_all(
        lambda: (db.table("purchase_bills")
                 .select("id, vendor_id, bill_date, taxable_amount_paise, tds_section, rent_month_from, rent_month_count, is_opening, status, "
                         "txn_currency, txn_taxable")
                 .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null").is_("tds_section", "null")
                 .gte("bill_date", first).lte("bill_date", last)),
        label="tds_nothing_withheld.bills"))
        if str(b.get("vendor_id")) in vendors and b.get("status") not in ("draft", "cancelled") and int(b.get("taxable_amount_paise") or 0) > 0]
    billed = {str(b["id"]): b for b in bills}
    by_ledger = [str(b["id"]) for b in bills if not _recorded_section(vendors[str(b["vendor_id"])], fy)]
    lines: dict[str, dict[str, int]] = {}
    if by_ledger and named:
        for ln in fetch_all_in(lambda: (db.table("purchase_bill_lines").select("id, bill_id, expense_account_id, taxable_amount_paise")
                                        .in_("expense_account_id", named)), "bill_id", by_ledger, label="tds_nothing_withheld.lines"):
            mine = lines.setdefault(str(ln["bill_id"]), {})
            account = str(ln["expense_account_id"])
            # A bill in a foreign currency keeps its lines in that currency; the limit is in rupees.
            mine[account] = mine.get(account, 0) + amount_in_rupees(billed[str(ln["bill_id"])], ln.get("taxable_amount_paise"))

    people: dict[tuple[str, str], rule.PayeeYear] = {}
    for b in bills:
        vendor = vendors[str(b["vendor_id"])]
        recorded = _recorded_section(vendor, fy)
        sums: dict[str, tuple[int, set]] = {}
        if recorded:
            sums[recorded] = (int(b["taxable_amount_paise"]), set())
        else:
            for account, paise in lines.get(str(b["id"]), {}).items():
                name, section = ledgers[account]
                if paise > 0 and section:
                    had, names = sums.get(section, (0, set()))
                    sums[section] = (had + paise, names | {name})
        for section, (paise, names) in sums.items():
            if section_rates.parent_of(section, fy) == "194A" and vendor.get("interest_payee_institution") not in (None, "", "none"):
                continue                      # interest paid to a named institution bears no deduction (`interest_payee`)
            many = is_many_sellers(vendor)        # what was bought for cash, each from a seller nobody named: one bill is one of them
            key = (usable_pan_key(vendor.get("pan")) or str(b["id"] if many else vendor["id"]), section)
            year = people.get(key)
            if year is None:
                year = people[key] = rule.PayeeYear(payee=str(vendor.get("name") or "A supplier"), vendor_id=str(vendor["id"]), section=section,
                                                    fy=fy, from_the_record=bool(recorded), threshold_class=vendor.get("interest_threshold_class"), one_bill=many)
            months = spread_over(paise, rent_months_of(b.get("bill_date"), b.get("rent_month_from"), b.get("rent_month_count")))
            year.add(paise, months.items(), names)
    if not people:
        return []
    return _judged(db, firm_id, client_id, fy, last if as_of.isoformat() > last else as_of.isoformat(), people, vendors)


def _judged(db, firm_id: str, client_id: str, fy: str, on_date: str, people: dict, vendors: dict) -> list[rule.Found]:
    from core.db_provider import privileged_for
    from services.vendor_tds import aggregate_so_far
    brought_in: dict[str, int] = {}
    for r in fetch_all(lambda: (privileged_for(db).table("vendor_tds_carried_in").select("id, vendor_id, section, credited_paise")
                                .eq("firm_id", firm_id).eq("client_id", client_id).eq("financial_year", fy)),
                       label="tds_nothing_withheld.brought_in"):
        brought_in[str(r["vendor_id"])] = brought_in.get(str(r["vendor_id"]), 0) + int(r.get("credited_paise") or 0)
    client = (db.table("clients").select("id, entity_type").eq("id", client_id).eq("firm_id", firm_id).maybe_single().execute()).data or {}
    excused = assessee.assessee_kind_for_entity_type(client.get("entity_type"))[0] in ("individual", "huf")
    found = []
    for year in people.values():
        if year.one_bill:
            alone = rule.assess(year, payer_may_be_excused=excused)
            found += [alone] if alone else []
            continue
        own = year.total_paise
        year.total_paise = own + brought_in.get(year.vendor_id, 0)
        if rule.assess(year, payer_may_be_excused=excused) is None:
            continue
        so_far = aggregate_so_far(db, firm_id=firm_id, vendor_id=year.vendor_id, section=year.section, on_date=on_date, client_id=client_id,
                                  vendor_pan=vendors[year.vendor_id].get("pan"))
        if so_far.tds_paise > 0:
            continue                          # tax was withheld from this person under the section: not a supplier nobody asked about
        year.total_paise = own + so_far.base_paise
        answer = rule.assess(year, payer_may_be_excused=excused)
        if answer is not None:
            found.append(answer)
    return found
