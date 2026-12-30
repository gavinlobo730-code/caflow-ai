"""The ledger entry of a credit or a debit note, for the four of them (POST-A-585).

The entry is the note's document taken back, or added to: the party on one side, and on the other the sale or purchase, by the ledger and the cost centre its lines name, with
each head of tax on its own account. CGST Act s.34; compensation cess to its own ledgers (GST (Compensation to States) Act 2017 s.11(2), proviso); the tax on a purchase
line marked blocked is part of what the line cost (CGST Act s.17(5)).

REVERSE CHARGE. A supplier who charged no tax neither gives any back nor charges more, so the party's leg is the taxable value alone. The tax is the client's own on both
sides, as it was on the bill: what it owed the government on the purchase, and the credit it took. These notes used to count the tax in what the supplier was owed and never
touched the liability, so the ledger kept a debt to the government that the GSTR-3B had already taken off.

A FOREIGN CURRENCY. The heads of tax are in rupees at the document's own rate. The value and the party's account are at the rate the note's `rate_basis` says
(`domain/accounting/what_a_note_moves`), and where the two sides then differ the difference is an exchange gain or loss, with a row in `fx_adjustments` as a receipt's has.
Every leg keeps its amount in the note's currency beside the rupees, as every foreign posting does.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from domain.accounting import centre_legs
from domain.accounting.what_a_note_moves import OWN_DAY_RATE, Moves, is_foreign, total_minor
from domain.currency.lines_in_rupees import in_rupees
from domain.gst import note_blocked_credit, tax_control_accounts
from services import income_ledger, note_kinds
from services.note_kinds import CREDIT_NOTE, DEBIT_NOTE, PURCHASE_CREDIT_NOTE, SALES_DEBIT_NOTE, NoteKind

#: What each entry and each of its legs says. A person reads these in the ledger, so they are kept as they have always been.
_WORDS = {
    CREDIT_NOTE.kind: {
        "entry": "Credit note {n} — CGST Act §34", "party": "Trade receivable reduced by credit note", "value": "Sales returns — credit note",
        "tax": "{h} output tax reversed", "cess": "Compensation cess reversed — Compensation Act s.8"},
    SALES_DEBIT_NOTE.kind: {
        "entry": "Sales debit note {n} — CGST Act §34(3)", "party": "Trade receivable increased by debit note", "value": "Additional sales — debit note",
        "tax": "{h} output tax — additional", "cess": "Compensation cess payable — additional, Compensation Act s.8"},
    DEBIT_NOTE.kind: {
        "entry": "Debit note {n} — CGST Act §34", "party": "Trade payable reduced by debit note", "value": "Purchase returns — debit note",
        "tax": "GST input tax credit reversed", "cess": "Compensation cess input credit reversed — Compensation Act s.8",
        "own_tax": "{h} no longer payable under reverse charge", "own_cess": "Compensation cess no longer payable under reverse charge"},
    PURCHASE_CREDIT_NOTE.kind: {
        "entry": "Purchase credit note {n} — CGST Act §34(3)", "party": "Trade payable increased by credit note", "value": "Additional purchases — credit note",
        "tax": "GST input tax credit — additional", "cess": "Compensation cess input credit — additional, Compensation Act s.8",
        "own_tax": "{h} payable under reverse charge — additional", "own_cess": "Compensation cess payable under reverse charge — additional"},
}
_OUTPUT = (("CGST", "cgst_paise", "gst_cgst"), ("SGST", "sgst_paise", "gst_sgst"), ("IGST", "igst_paise", "gst_igst"))


def _int(value: Any) -> int:
    return int(value or 0)


def _leg(account: str, side: str, paise: int, narration: str, *, centre: Optional[str] = None, part: Optional[str] = None) -> dict:
    """`part` marks the party's leg and the exchange difference, whose amount in the note's currency is not the rupees turned back into it."""
    return {"account_id": account, "cost_centre_id": centre, "debit_paise": paise if side == "debit_paise" else 0, "credit_paise": paise if side == "credit_paise" else 0,
            "narration": narration, "part": part}


def _output_tax(kernel: Any, db: Any, note: Mapping[str, Any], firm_id: str, client_id: str, side: str, tax: str, cess: str) -> list[dict]:
    """The government's own ledgers: the tax a sale charged, or the tax a purchase under reverse charge made the client owe."""
    legs = [_leg(kernel._find_account(db, firm_id, client_id, "%GST Output%", system_key=key), side, _int(note.get(column)), tax.format(h=head))
            for head, column, key in _OUTPUT if _int(note.get(column)) > 0]
    if _int(note.get("cess_paise")) > 0:
        legs.append(_leg(kernel._find_account(db, firm_id, client_id, "%Compensation Cess Payable%", system_key="gst_cess_output"), side, _int(note["cess_paise"]), cess))
    return legs


def _sales_side(kernel: Any, db: Any, kind: NoteKind, note: Mapping[str, Any], moves: Moves, firm_id: str, client_id: str, side: str) -> list[dict]:
    words, sales = _WORDS[kind.kind], kernel._find_account(db, firm_id, client_id, "%Sales%", system_key="revenue")
    at_the_books_rate = {**note, "taxable_amount_paise": moves.books_taxable_paise}
    legs = income_ledger.legs_of(at_the_books_rate, sales, lambda: note_kinds.lines_query(db, kind, note["id"]))
    return ([_leg(leg.account, side, value, words["value"], centre=leg.centre) for leg, value in legs.items()]
            + _output_tax(kernel, db, note, firm_id, client_id, side, words["tax"], words["cess"]))


def _purchase_side(kernel: Any, db: Any, kind: NoteKind, note: Mapping[str, Any], moves: Moves, firm_id: str, client_id: str, side: str) -> list[dict]:
    words, purchases = _WORDS[kind.kind], kernel._find_account(db, firm_id, client_id, "%Purchase%")
    blocked = note_blocked_credit.blocked_of(note)
    rows = in_rupees({**note, "taxable_amount_paise": moves.books_taxable_paise}, note_kinds.lines_of(db, kind, note["id"]) if note.get("id") else [])
    cost = centre_legs.in_one_ledger(rows, purchases, moves.books_taxable_paise + sum(blocked.values()))
    legs = [_leg(leg.account, side, value, words["value"], centre=leg.centre) for leg, value in cost.items()]
    legs += kernel.input_tax_lines(db, firm_id, client_id, {h: _int(note.get(f"{h.lower()}_paise")) - blocked[h.lower()] for h in tax_control_accounts.INPUT_HEAD_KEYS},
                                   side=side, narration=words["tax"])
    cess = _int(note.get("cess_paise")) - blocked["cess"]
    if cess > 0:
        legs.append(_leg(kernel._find_account(db, firm_id, client_id, "%Compensation Cess Input%", system_key="gst_cess_input"), side, cess, words["cess"]))
    return legs


def lines_for(kernel: Any, db: Any, kind: NoteKind, note: Mapping[str, Any], moves: Moves, firm_id: str, client_id: str) -> list[dict]:
    """The entry's legs in rupees, debits first. The party is debited where a note lowers a bill or raises an invoice, and credited by the other two."""
    party_side, value_side = ("debit_paise", "credit_paise") if kind.lowers == kind.is_bill else ("credit_paise", "debit_paise")
    words = _WORDS[kind.kind]
    party = (kernel._find_account(db, firm_id, client_id, "%Trade Payable%", system_key="ap") if kind.is_bill
             else kernel._find_account(db, firm_id, client_id, "%Trade Receivable%", system_key="ar"))
    mine = [_leg(party, party_side, moves.party_paise, words["party"], part="party")]
    if kind.is_bill and note.get("is_reverse_charge"):
        mine += _output_tax(kernel, db, note, firm_id, client_id, party_side, words["own_tax"], words["own_cess"])
    theirs = (_purchase_side if kind.is_bill else _sales_side)(kernel, db, kind, note, moves, firm_id, client_id, value_side)
    legs = mine + theirs if party_side == "debit_paise" else theirs + mine
    if moves.exchange_paise:
        gain = moves.exchange_paise > 0
        legs.append(_leg(kernel._find_account(db, firm_id, client_id, "%Foreign Exchange%", system_key="fx_realized"), "credit_paise" if gain else "debit_paise",
                         abs(moves.exchange_paise), "Realized FX gain" if gain else "Realized FX loss", part="exchange"))
    return [leg for leg in legs if leg["debit_paise"] or leg["credit_paise"]]


def taken_at(note: Mapping[str, Any]) -> dict:
    """The note with the rate the books took it at, which is the one its entry names: its document's, or its own day's."""
    if not is_foreign(note):
        return dict(note)
    own_day = note.get("rate_basis") == OWN_DAY_RATE
    return {**note, "exchange_rate": note["books_rate"] if own_day else note["exchange_rate"], "rate_overridden": note.get("books_rate_source") == "manual-override",
            "rate_source": note.get("books_rate_source") if own_day else "document", "rate_date": note.get("credit_note_date") or note.get("debit_note_date")}


def in_its_own_total(note: Mapping[str, Any], legs: list[dict]) -> None:
    """After the kernel has put every leg in the note's currency by dividing: the party's leg is the note's own total, and an exchange difference is no amount of the
    currency at all."""
    for leg in legs if is_foreign(note) else []:
        part = leg.get("part")                 # the input tax's legs are the kernel's own and carry no mark
        if part is not None:
            whole = total_minor(note) if part == "party" else 0
            leg["txn_debit"], leg["txn_credit"] = (whole, 0) if leg["debit_paise"] else (0, whole)


def narration(kind: NoteKind, note: Mapping[str, Any]) -> str:
    return _WORDS[kind.kind]["entry"].format(n=note[kind.number])
