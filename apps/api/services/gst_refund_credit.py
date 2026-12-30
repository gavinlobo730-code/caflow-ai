"""The credit in a client's bills that a refund of unused credit treats apart: capital goods, and services availed before 1 November 2026 (POST-A-918).

WHAT THE BOOKS SUGGEST, FOR THE CA TO CORRECT. A saved return's Table 4(C) is one figure a head; Rule 89 asks what it was on. So the lines behind it are
read: a bill line booked to a fixed-asset ledger or to an item kept as a capital good is a capital good; any other is goods or services by the line's own answer,
else its HSN or SAC code (`domain/gst/goods_or_services`). A bank's charge with GST in it is a service. A return to a supplier takes the same line's credit back.
Credit that is blocked is not in 4(C), so it is in none of these figures. A foreign supplier's lines are in its own currency, so they are read in rupees.

A LINE NOBODY CLASSIFIED IS NAMED, never put with the goods: that would make the refund larger than the rule gives.

The month a bill's credit was availed in is the month of the bill, which is the month its credit is on the GSTR-3B built here.
"""
from __future__ import annotations

from typing import Iterable, Mapping

from core.db_paging import fetch_all_in
from domain.currency.lines_in_rupees import in_rupees
from domain.gst import bank_charge_gst, goods_or_services
from domain.gst import refund_rule_89 as rule
from domain.inventory.capital_goods import is_capital_good
from domain.reporting import schedule_iii
from services import gst_return_service as grs

_CAPITAL_CAPTIONS = frozenset({"Property, Plant and Equipment", "Intangible assets", "Capital work-in-progress", "Intangible assets under development"})
CAPITAL, SERVICES, GOODS, UNKNOWN = "capital", "services", "goods", "unknown"


def _nothing() -> dict[str, int]:
    return dict.fromkeys(rule.HEADS, 0)


def _add(into: dict, line: Mapping, sign: int = 1) -> None:
    for head in rule.HEADS:
        into[head] += sign * int(line.get(f"{head}_paise") or 0)


def _in_rupees(documents: Mapping[str, Mapping], lines: Iterable[dict], fk: str) -> list[dict]:
    by_document: dict[str, list[dict]] = {}
    for ln in lines:
        by_document.setdefault(str(ln[fk]), []).append(ln)
    return [ln for doc_id, own in by_document.items() for ln in in_rupees(documents[doc_id], own)]


class CreditInTheBills:
    """The credit of the bills dated in a window, each line with its month and what it is on."""

    def __init__(self, db, firm_id: str, client_id: str, start: str, end: str):
        self.db, self.firm_id, self.client_id, self.start, self.end = db, firm_id, client_id, start, end
        #: (day, kind, document number, the line)
        self._lines: list[tuple[str, str, str, dict]] = []
        self._read: dict[tuple[str, str], list[tuple[str, str, dict, int]]] = {}
        bills = {str(b["id"]): b for b in grs._posted_bills(db, firm_id, client_id, start, end)}
        lines = fetch_all_in(lambda: db.table("purchase_bill_lines").select(
            "id, bill_id, hsn_sac, expense_account_id, service_catalogue_id, itc_eligible, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise"),
            "bill_id", sorted(bills), label="gst_refund.bill_lines") if bills else []
        lines = _in_rupees(bills, lines, "bill_id")
        accounts, items = self._capital_accounts(lines), self._items(lines)
        for ln in lines:
            if ln.get("itc_eligible") is False or not any(int(ln.get(f"{h}_paise") or 0) for h in rule.HEADS):
                continue
            bill, item = bills[str(ln["bill_id"])], items.get(str(ln.get("service_catalogue_id"))) or {}
            kind = CAPITAL if str(ln.get("expense_account_id")) in accounts else self._what(ln, item)
            self._lines.append((str(bill.get("bill_date") or "")[:10], kind, str(bill.get("bill_no") or bill["id"]), ln))

    @staticmethod
    def _what(line: Mapping, item: Mapping) -> str:
        if is_capital_good(item.get("kind")):
            return CAPITAL
        said = {"service": True, "good": False}.get(str(item.get("kind") or ""))
        service, _source = goods_or_services.resolve(recorded=said, hsn_sac_code=line.get("hsn_sac"))
        return UNKNOWN if service is None else SERVICES if service else GOODS

    def _capital_accounts(self, lines: list[dict]) -> set[str]:
        ids = sorted({str(ln["expense_account_id"]) for ln in lines if ln.get("expense_account_id")})
        rows = fetch_all_in(lambda: self.db.table("chart_of_accounts").select("id, account_type, account_subtype, schedule_iii_mapping").eq("firm_id", self.firm_id),
                            "id", ids, label="gst_refund.accounts")
        return {str(a["id"]) for a in rows if str(a.get("account_type")) == "Asset"
                and schedule_iii.bs_bucket("Asset", a.get("account_subtype"), a.get("schedule_iii_mapping")) in _CAPITAL_CAPTIONS}

    def _items(self, lines: list[dict]) -> dict[str, dict]:
        ids = sorted({str(ln["service_catalogue_id"]) for ln in lines if ln.get("service_catalogue_id")})
        return {str(i["id"]): i for i in fetch_all_in(
            lambda: self.db.table("service_catalogue").select("id, kind").eq("firm_id", self.firm_id), "id", ids, label="gst_refund.items")}

    def capital_goods(self, start: str, end: str) -> dict[str, int]:
        out = _nothing()
        for kind, _no, ln, sign in self._between(start, end):
            if kind == CAPITAL:
                _add(out, ln, sign)
        return {head: max(paise, 0) for head, paise in out.items()}

    def capital_goods_by_month(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for day, kind, _no, ln in self._lines:
            if kind == CAPITAL:
                _add(out.setdefault(day[:7], _nothing()), ln)
        return out

    def services(self, start: str, end: str) -> tuple[dict[str, int], list[str]]:
        """(the credit on services in these days, the documents with a line that is neither). Bank charges and returns to suppliers are read here."""
        out, unknown = _nothing(), []
        for kind, no, ln, sign in self._between(start, end):
            if kind == SERVICES:
                _add(out, ln, sign)
            elif kind == UNKNOWN:
                unknown.append(no)
        for charge in bank_charge_gst.declared_gst(grs._bank_lines_declaring_gst(self.db, self.firm_id, self.client_id, start, end)).inward:
            if not charge.is_blocked:
                _add(out, {f"{h}_paise": getattr(charge.split, f"{h}_paise", 0) for h in rule.HEADS})
        return {head: max(paise, 0) for head, paise in out.items()}, sorted(set(unknown))

    def _between(self, start: str, end: str) -> list[tuple[str, str, dict, int]]:
        """(what it is on, the document's number, the line, +1 or -1) for every line of credit in these days, returns to suppliers among them."""
        if (start, end) not in self._read:
            self._read[(start, end)] = [(kind, no, ln, 1) for day, kind, no, ln in self._lines if start <= day <= end] + self._returned(start, end)
        return self._read[(start, end)]

    def _returned(self, start: str, end: str) -> list[tuple[str, str, dict, int]]:
        out: list[tuple[str, str, dict, int]] = []
        for docs, table, fk, number, sign in (
                (grs._issued_debit_notes(self.db, self.firm_id, self.client_id, start, end), "debit_note_lines", "debit_note_id", "debit_note_no", -1),
                (grs._issued_purchase_credit_notes(self.db, self.firm_id, self.client_id, start, end), "purchase_credit_note_lines", "credit_note_id", "credit_note_no", 1)):
            numbers = {str(d["id"]): str(d.get(number) or d["id"]) for d in docs}
            lines = _in_rupees({str(d["id"]): d for d in docs}, self._note_lines(table, fk, numbers), fk)
            items = self._items(lines)
            out += [(self._what(ln, items.get(str(ln.get("service_catalogue_id"))) or {}), numbers[str(ln[fk])], ln, sign)
                    for ln in lines if ln.get("itc_eligible") is not False]
        return out

    def _note_lines(self, table: str, fk: str, ids: Iterable[str]) -> list[dict]:
        ids = sorted(ids)
        if not ids:
            return []
        if table == "debit_note_lines":
            return fetch_all_in(lambda: self.db.table("debit_note_lines").select(
                "id, debit_note_id, hsn_sac, service_catalogue_id, itc_eligible, igst_paise, cgst_paise, sgst_paise, cess_paise"), fk, ids, label="gst_refund.debit_note_lines")
        return fetch_all_in(lambda: self.db.table("purchase_credit_note_lines").select(
            "id, credit_note_id, hsn_sac, service_catalogue_id, itc_eligible, igst_paise, cgst_paise, sgst_paise, cess_paise"), fk, ids, label="gst_refund.credit_note_lines")
