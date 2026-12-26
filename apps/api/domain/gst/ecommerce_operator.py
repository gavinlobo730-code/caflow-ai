"""A supply made through an e-commerce operator, and who pays its tax (POST-B-094).

THREE DIFFERENT SUPPLIES, AND THEY ARE NOT ONE RULE WITH THREE NAMES

  * COLLECTS_TCS. The operator collects tax at source (CGST Act s.52) and the SUPPLIER pays the tax as always. The supply stays in its own
    table of GSTR-1 and in GSTR-3B 3.1(a), and GSTR-1 Table 14(a) names the operator beside it: "Details of the supplies reported in any
    table from 4 to 10, made through e-commerce operator on which ECO is liable to collect tax at source" (Notification 26/2022-Central
    Tax, instruction 18).
  * PAYS_TAX. The operator pays the tax in the supplier's place (s.9(5): "all the provisions of this Act shall apply to such electronic
    commerce operator as if he is the supplier liable for paying the tax"). For the supplier it is in GSTR-1 Table 14(b), "Tax on such
    supplies shall be paid by the ECO and not by the supplier", and in GSTR-3B Table 3.1.1(ii), a value and no tax. It is in no other row:
    instructions 1 and 2 keep it out of Tables 4A and 4B, instruction 8 out of Table 8, and paragraph (5) of GSTR-3B's instructions out of
    3.1(a) (Notification 14/2022-Central Tax).
  * CLIENT_IS_OPERATOR. This client is the operator of the second kind. For a restaurant's service it issues the invoice (Circular
    167/23/2021-GST, Q.10), the supply is in GSTR-1 Table 15 and in GSTR-3B 3.1.1(i), and its tax is paid IN CASH: "the liability of payment of tax by ECO as per section 9(5) shall be
    discharged in cash" (the same circular, Q.7, and Circular 240/34/2024-GST for the services other than a restaurant's). No credit is
    reversed for it (Q.6; Circular 240, para 5).

WHICH SERVICES ARE UNDER S.9(5) IS A LIST WITH DATES

    Notification 17/2017-Central Tax (Rate) and the six that amended it, every one read. `services_on` gives the list of a day, for a
    person to read beside the box: nothing here decides that a supply IS one of them, because a line's code does not say whether a hotel is
    liable to register, which is what most of the entries turn on.

BEFORE THE FORMS HAD THE ROWS

    Table 3.1.1 is on GSTR-3B from the July 2022 period and Tables 14 and 15 are on GSTR-1 from the December 2022 one (Notification
    26/2022-Central Tax came into force on 26-12-2022, before that period's return was due). Until then Circular 167 Q.11 had the supplier
    report in Table 8 of GSTR-1 and Table 3.1(c) of GSTR-3B, and the operator in the ordinary tables. `on_the_return` answers which.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from domain.gst import gstin as _gstin
from domain.money_sentence import rupee_text

COLLECTS_TCS = "operator_collects_tcs"
PAYS_TAX = "operator_pays_tax"
CLIENT_IS_OPERATOR = "client_is_operator"
#: Migration 920's CHECK holds the same three.
KINDS = (COLLECTS_TCS, PAYS_TAX, CLIENT_IS_OPERATOR)

#: What each box on the invoice says.
LABELS = {
    COLLECTS_TCS: "Yes, and the operator collects TCS on it (the seller pays the GST)",
    PAYS_TAX: "Yes, and the operator pays the GST on it (section 9(5))",
    CLIENT_IS_OPERATOR: "This client is the operator and pays the GST for the supplier (section 9(5))",
}

#: The first tax period whose GSTR-3B has Table 3.1.1 (Notification 14/2022-Central Tax; GSTN's GSTR-3B FAQs, "from July Return period").
TABLE_3_1_1_FROM = "2022-07-01"
#: The first tax period whose GSTR-1 has Tables 14 and 15 (Notification 26/2022-Central Tax, in force from 26-12-2022).
TABLES_14_AND_15_FROM = "2022-12-01"

#: GSTN's own test of the operator's number in Table 14(a): its fourteenth character is C, the registration of a person who collects tax at
#: source. The portal takes no other there, and any GSTIN in Table 14(b) (GSTR-1 manual, the note to Table 14; the offline tool, `supeco`).
_TCS_SHAPE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]C[0-9A-Z]$")


@dataclass(frozen=True)
class Service:
    """One entry of Notification 17/2017-Central Tax (Rate), as it stood from `since` to `until`."""
    words: str
    since: str
    until: Optional[str] = None


_UNLESS_REGISTERED = "unless the person supplying it is liable to register under section 22(1)"
SERVICES: tuple[Service, ...] = (
    # Entry (i): 17/2017 from 1-7-2017, 17/2021 from 1-1-2022, 16/2023 from 20-10-2023.
    Service("carrying passengers by radio-taxi, motorcab, maxicab or motor cycle", "2017-07-01", "2021-12-31"),
    Service("carrying passengers by radio-taxi, motorcab, maxicab, motor cycle, omnibus or any other motor vehicle", "2022-01-01", "2023-10-19"),
    Service("carrying passengers by radio-taxi, motorcab, maxicab, motor cycle or any other motor vehicle except an omnibus", "2023-10-20"),
    # Entry (ia): 16/2023.
    Service("carrying passengers by omnibus, unless the person supplying it is a company", "2023-10-20"),
    # Entry (ii): 17/2017.
    Service(f"accommodation in hotels, inns, guest houses, clubs and campsites, {_UNLESS_REGISTERED}", "2017-07-01"),
    # Entry (iii): 23/2017, 22-8-2017.
    Service(f"house-keeping such as plumbing and carpentering, {_UNLESS_REGISTERED}", "2017-08-22"),
    # Entry (iv): 17/2021. "Specified premises" were a declared tariff above Rs 7,500 a day until 08/2025 took 11/2017's own meaning.
    Service("restaurant service, other than at specified premises", "2022-01-01"),
    # Entry (v): 17/2025, then 09/2026.
    Service(f"local delivery, {_UNLESS_REGISTERED}", "2025-09-22", "2026-10-31"),
    Service(f"delivery services other than postal and courier services, {_UNLESS_REGISTERED}", "2026-11-01"),
)


def services_on(day: str) -> list[str]:
    """The services on which an operator pays the tax under s.9(5) on `day` (YYYY-MM-DD), in the notification's order."""
    d = (day or "")[:10]
    return [s.words for s in SERVICES if s.since <= d and (s.until is None or d <= s.until)]


def gstin_problem(kind: Optional[str], gstin: Optional[str]) -> Optional[str]:
    """What is wrong with the number typed beside the box, or None."""
    g = (gstin or "").strip().upper()
    if kind is None:
        return None
    if kind == CLIENT_IS_OPERATOR:
        return _gstin.problem_with(g)
    if not g:
        return "Enter the e-commerce operator's GSTIN: GSTR-1 Table 14 is a list by operator."
    if kind == PAYS_TAX:
        return None if _is_a_tcs_number(g) else _gstin.problem_with(g)
    if _is_a_tcs_number(g):
        return None
    ordinary = _gstin.problem_with(g)
    if ordinary is None or _TCS_SHAPE.match(g):
        return ("That is not the operator's TCS number. An operator that collects tax at source has a separate GSTIN for it, whose fourteenth "
                "character is C, and the portal takes only that one in Table 14(a). It is on the operator's TCS statement.")
    return ordinary


def _is_a_tcs_number(g: str) -> bool:
    return bool(_TCS_SHAPE.match(g)) and g[:2] in _gstin.VALID_STATE_CODES and _gstin.checksum_char(g[:14]) == g[14]


def problem(*, kind: Optional[str], gstin: Optional[str], supply_type: Optional[str] = None, invoice_type: Optional[str] = None,
            is_reverse_charge: Optional[bool] = None, tax_paise: int = 0) -> Optional[str]:
    """Why an invoice cannot say this of itself, or None. Asked of what the invoice WILL hold, on create and on edit."""
    if kind is None:
        return None
    if kind not in KINDS:
        return "Choose who pays the tax on this supply through an e-commerce operator."
    wrong = gstin_problem(kind, gstin)
    if wrong:
        return wrong
    if kind == COLLECTS_TCS:
        return None
    if is_reverse_charge:
        return ("This invoice says the customer pays the tax (reverse charge) and that the e-commerce operator pays it (section 9(5)). Only one "
                "of them can. Untick reverse charge, or change the e-commerce box.")
    stype = (supply_type or "taxable").strip().lower()
    if kind == PAYS_TAX:
        if stype != "taxable" or (invoice_type or "Regular") != "Regular":
            return ("The e-commerce operator pays the tax under section 9(5) on a taxable service, so the Supply Type must be Taxable and the "
                    "Invoice Type Regular.")
        if tax_paise > 0:
            return (f"This invoice says the e-commerce operator pays the tax (CGST Act section 9(5)) but carries {rupee_text(tax_paise)} of GST. "
                    "The operator charges the customer that tax and pays it, so the seller charges none. Set the line rates to 0%, or change the "
                    "e-commerce box.")
        return None
    if stype not in ("taxable", "zero_rated"):
        return "Section 9(5) is about a taxable service, so an exempt, nil-rated or non-GST supply cannot be marked as taxed by this client as the operator."
    return None


def notice(*, kind: Optional[str], invoice_date: Optional[str], tax_paise: int = 0) -> Optional[str]:
    """What the CA should know of a marked invoice, or None. Refuses nothing."""
    if kind not in (PAYS_TAX, CLIENT_IS_OPERATOR):
        return None
    day = (invoice_date or "")[:10]
    listed = services_on(day) if day else []
    if not listed:
        return "No service was under section 9(5) on this date: the list begins on 1 July 2017."
    services = f"The services it covers on this date (Notification 17/2017-Central Tax (Rate) as amended): {'; '.join(listed)}."
    if kind == PAYS_TAX:
        return ("The operator pays the GST on this sale, so it carries none here. For a restaurant's service it is also the operator who gives the "
                "customer the tax invoice (Circular 167/23/2021-GST). The sale is declared in GSTR-1 Table 14(b) and GSTR-3B Table 3.1.1(ii), and in no "
                f"other row. {services}")
    cash = " The GST on it is paid in cash, never from input tax credit." if tax_paise > 0 else " It carries no GST yet: this client has to charge it."
    return ("This client pays the GST on the supplier's sale. It is declared in GSTR-1 Table 15 and GSTR-3B Table 3.1.1(i)."
            f"{cash} The sale is the supplier's and not this client's income: issuing the invoice credits Sales, so pass a journal moving the value to "
            f"what is owed to the supplier. {services}")


def notice_for(invoice: dict) -> Optional[str]:
    """`notice`, for a stored invoice."""
    return notice(kind=invoice.get("ecommerce_supply"), invoice_date=str(invoice.get("invoice_date") or ""),
                  tax_paise=sum(int(invoice.get(f"{h}_paise") or 0) for h in ("igst", "cgst", "sgst")))


def problem_with_the_row(row: dict) -> Optional[str]:
    """`problem`, for an invoice as it will be stored."""
    return problem(kind=row.get("ecommerce_supply") or None, gstin=row.get("ecommerce_gstin"), supply_type=row.get("supply_type"),
                   invoice_type=row.get("invoice_type"), is_reverse_charge=row.get("is_reverse_charge"),
                   tax_paise=sum(int(row.get(f"{h}_paise") or 0) for h in ("igst", "cgst", "sgst")))


def printed_statement(kind: Optional[str], gstin: Optional[str]) -> Optional[str]:
    """The line the printed invoice carries where the operator pays the tax, so a customer who sees no tax, or another party's sale, is told why."""
    if kind == PAYS_TAX:
        return f"Tax on this supply is payable by the e-commerce operator, GSTIN {gstin}, under section 9(5) of the CGST Act."
    if kind == CLIENT_IS_OPERATOR:
        whose = f"by the supplier with GSTIN {gstin}" if gstin else "by a supplier who is not registered"
        return f"Supplied {whose} through this e-commerce operator, who pays the tax under section 9(5) of the CGST Act."
    return None


def on_the_return(kind: Optional[str], period_start: str, first_period: str) -> Optional[str]:
    """What a marked document is on a return whose own rows began with `first_period`: the kind itself from then on. Before it, a PAYS_TAX
    supply is an exempt one (Circular 167 Q.11: Table 8, and 3.1(c)) and the other two are ordinary supplies."""
    if kind is None or (period_start or "") >= first_period:
        return kind
    return EXEMPT_FOR_THE_TIME_BEING if kind == PAYS_TAX else None


#: `on_the_return`'s answer for a supplier's s.9(5) sale in a period whose form had no row for it.
EXEMPT_FOR_THE_TIME_BEING = "exempt_for_the_time_being"
