"""A sale or a purchase Tally holds with a cash or a bank ledger as its party: one over the counter, paid for as it was made (POST-A-950, POST-A-952).

Tally has no customer on it, and a shop's whole turnover may be sales of this kind. It is recorded under one customer of the client, "Cash sales", who is
unregistered, so it is in GSTR-1's sales to unregistered persons at the State the voucher gives; and once the invoice is in the books the money is recorded
as received the same day, into the ledger that was its party, so nothing shows as owed.

WHAT IS NOT GUESSED. A buyer who gave a GSTIN is a registered person, whose invoice goes on the return under their own name: that one is named. Cash kept
in a box other than the one a cash receipt goes to here is named too, because the receipt would go to the wrong ledger.

A PURCHASE IS THE SAME WITH ONE DIFFERENCE. It goes under one supplier, "Cash purchases", and is paid the same day; but only one with no tax on it. Credit
for tax needs the seller's own GSTIN, tax withheld needs their PAN, and tax the client owes itself needs the seller on the document it makes, so one with
any of these is named. The supplier stands for many sellers, so no yearly limit is measured by it (`domain/accounting/for_cash`).
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all_in
from core.db_provider import privileged_for
from core.exceptions import document_failure_detail, refusal_sentence
from domain.accounting.for_cash import CASH_PURCHASES, CASH_SALES
from domain.spreadsheet_cells import fold_name
from models.invoices import PurchasePaymentIn, ReceiptIn
from services import purchase_payment_service
from services.receipt_service import create_receipt_core
from services.tally_ledgers_service import chart
from services.tally_settlements_service import _Left, _Settlements
from services.tally_vouchers_service import money_id

_logger = logging.getLogger("caflow.tally.till")

#: Of each kind of document: its table, its day, the party on it, and what a person calls one.
_OF = {"sales_invoice": ("client_sales_invoices", "invoice_date", "customer_id", "sale"), "purchase_bill": ("purchase_bills", "bill_date", "vendor_id", "purchase")}


class Till:
    """The cash and bank ledgers of a client that a sale can name in place of a customer, and a purchase in place of a supplier."""

    def __init__(self, db: Any, firm_id: str, client_id: str, accounts: Optional[dict[str, dict]] = None):
        self.db, self.firm_id, self.client_id = db, firm_id, client_id
        self.accounts = accounts if accounts is not None else {fold_name(a["account_name"]): a for a in chart(db, firm_id, client_id)}
        self._money: Optional[_Settlements] = None

    def ledger(self, name: str) -> Optional[dict]:
        """The cash or bank ledger of this name, or None where it is neither."""
        account = self.accounts.get(fold_name(name))
        subtype = str((account or {}).get("account_subtype") or "").lower()
        return account if account and (subtype == "cash" or subtype.startswith("bank")) else None

    @property
    def money(self) -> _Settlements:
        self._money = self._money or _Settlements(self.db, self.firm_id, self.client_id)
        return self._money

    def why_not(self, account: dict, *, bought: bool = False) -> Optional[str]:
        """Why what a sale brought into this ledger, or a purchase took out of it, could not be recorded there."""
        if str(account.get("account_subtype") or "").lower() == "cash" and not self.money._is_the_cash_ledger(account):
            return (f"{account['account_name']} is not the ledger a cash {'payment' if bought else 'receipt'} goes to for this client, so what it was paid cannot be "
                    f"recorded there. Record this {'purchase' if bought else 'sale'} here by hand.")
        return None

    def customer(self, state_code: Optional[str]) -> dict:
        """The one customer these sales are recorded under, made the first time."""
        made = privileged_for(self.db).table("customers").insert({
            "firm_id": self.firm_id, "client_id": self.client_id, "name": CASH_SALES, "state_code": state_code, "credit_days": 0}).execute().data
        return made[0]

    def supplier(self) -> dict:
        """The one supplier these purchases are recorded under, made the first time."""
        made = privileged_for(self.db).table("vendors").insert({
            "firm_id": self.firm_id, "client_id": self.client_id, "name": CASH_PURCHASES, "tds_applicable": False, "credit_days": 0}).execute().data
        return made[0]

    def settle(self, firm_id: str, kind: str, document: dict, account: dict, data: dict, actor: dict) -> None:
        """What this sale brought in, or this purchase cost, recorded on its own day."""
        (self.receive_for_the_sale if kind == "sales_invoice" else self.pay_for_the_purchase)(firm_id, document, account, data, actor)

    def pay_for_the_purchase(self, firm_id: str, bill: dict, account: dict, data: dict, actor: dict) -> None:
        """The bill's whole amount paid out of the ledger on its own day."""
        cash = str(account.get("account_subtype") or "").lower() == "cash"
        refusal = self.why_not(account, bought=True)
        if refusal:
            raise _Left(refusal)
        row = self.db.table("vendors").select("id, client_id").eq("id", bill["vendor_id"]).eq("firm_id", firm_id).eq("client_id", self.client_id).limit(1).execute().data[0]
        asked = PurchasePaymentIn(client_id=row["client_id"], vendor_id=row["id"], payment_date=str(bill["bill_date"])[:10],
                                  amount_paise=int(bill["total_paise"]), payment_mode="cash" if cash else "bank",
                                  bank_account_id=None if cash else self.money.bank_of(account), notes=f"{data['name']} in Tally, paid for as it was bought.",
                                  allocations=[{"purchase_bill_id": str(bill["id"]), "allocated_paise": int(bill["total_paise"])}]).model_dump()
        purchase_payment_service.create_payment_core(firm_id, asked, actor, self.db, row_id=money_id(self.client_id, data["tally_id"]), withheld_there=0)

    def receive_for_the_sale(self, firm_id: str, invoice: dict, account: dict, data: dict, actor: dict) -> None:
        """The invoice's whole amount received into the ledger on its own day."""
        cash = str(account.get("account_subtype") or "").lower() == "cash"
        refusal = self.why_not(account)
        if refusal:
            raise _Left(refusal)
        row = self.db.table("customers").select("id, client_id").eq("id", invoice["customer_id"]).eq("firm_id", firm_id).eq("client_id", self.client_id).limit(1).execute().data[0]
        asked = ReceiptIn(client_id=row["client_id"], customer_id=row["id"], receipt_date=str(invoice["invoice_date"])[:10],
                          amount_paise=int(invoice["total_paise"]), payment_mode="cash" if cash else "bank",
                          bank_account_id=None if cash else self.money.bank_of(account), notes=f"{data['name']} in Tally, paid for as it was sold.",
                          allocations=[{"sales_invoice_id": str(invoice["id"]), "allocated_paise": int(invoice["total_paise"])}]).model_dump()
        create_receipt_core(firm_id, asked, actor, self.db, row_id=money_id(self.client_id, data["tally_id"]))


def not_yet_settled(db: Any, firm_id: str, client_id: str, items: list[dict], *, till: Optional[Till] = None) -> list[tuple[dict, dict, dict]]:
    """(item, document, ledger) of each sale and purchase for cash among these that is in the books with nothing received or paid on it. What somebody has
    recorded since, by hand or by the run before, is theirs."""
    till = till or Till(db, firm_id, client_id)
    at_the_till: dict[str, dict[str, tuple[dict, dict]]] = {kind: {} for kind in _OF}
    for i in items:
        if i["item_type"] in _OF and i.get("created_record_id") and (ledger := till.ledger(i["tally_data"].get("party") or "")):
            at_the_till[i["item_type"]][str(i["created_record_id"])] = (i, ledger)
    rows = [(_OF["sales_invoice"], r) for r in fetch_all_in(
        lambda: privileged_for(db).table("client_sales_invoices").select("id, customer_id, invoice_date, status, total_paise, paid_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"), "id", list(at_the_till["sales_invoice"]), label="tally_till.invoices")]
    rows += [(_OF["purchase_bill"], r) for r in fetch_all_in(
        lambda: privileged_for(db).table("purchase_bills").select("id, vendor_id, bill_date, status, total_paise, paid_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"), "id", list(at_the_till["purchase_bill"]), label="tally_till.bills")]
    here = {**at_the_till["sales_invoice"], **at_the_till["purchase_bill"]}
    return [(here[str(r["id"])][0], r, here[str(r["id"])][1]) for (_table, day, _party, _word), r in sorted(rows, key=lambda x: (str(x[1][x[0][1]]), str(x[1]["id"])))
            if r.get("status") not in ("draft", "cancelled") and int(r.get("total_paise") or 0) > 0 and not int(r.get("paid_paise") or 0)]


def put_till_money(db: Any, *, firm_id: str, client_id: str, items: list[dict], actor: dict, until: float, told: Callable[[str], None]) -> list[str]:
    """Record what these sales brought in and these purchases cost: what the CA is told of it. `until` is when this run stops, on the clock `time.monotonic`
    keeps."""
    till = Till(db, firm_id, client_id)
    waiting = not_yet_settled(db, firm_id, client_id, items, till=till)
    done, left = {kind: 0 for kind in _OF}, 0
    refused: dict[tuple[str, str], list[str]] = {}
    for at, (item, document, ledger) in enumerate(waiting):
        kind, name = item["item_type"], item["tally_data"]["name"]
        if time.monotonic() > until:
            left = len(waiting) - at
            break
        if at % 25 == 24:
            told(f"The money of {at} of {len(waiting)} sales and purchases for cash looked at so far.")
        try:
            till.settle(firm_id, kind, document, ledger, item["tally_data"], actor)
            done[kind] += 1
        except _Left as why:
            refused.setdefault((kind, str(why)), []).append(name)
        except HTTPException as why:
            refused.setdefault((kind, refusal_sentence(why)), []).append(name)
        except Exception as why:                                                # noqa: BLE001 - said on this one, and the rest go on
            _logger.exception("The money of a %s for cash of client %s was not recorded", kind, client_id)
            refused.setdefault((kind, document_failure_detail(why, action="record this")), []).append(name)
    return _what_became(done, refused, left)


def _what_became(done: dict[str, int], refused: dict[tuple[str, str], list[str]], left: int) -> list[str]:
    said = [f"{n} {_OF[kind][3]}{'' if n == 1 else 's'} for cash {'is' if n == 1 else 'are'} recorded as paid on the day." for kind, n in done.items() if n]
    for (kind, why), names in refused.items():
        shown = ", ".join(names[:20]) + (f" and {len(names) - 20} more" if len(names) > 20 else "")
        word, did = _OF[kind][3], "brought in" if kind == "sales_invoice" else "cost"
        said.append(f"What {len(names)} {word}{'' if len(names) == 1 else 's'} for cash {did} {'is' if len(names) == 1 else 'are'} not recorded yet: {shown}. {why}")
    if left:
        said.append(f"The money of {left} more for cash was not reached in the time one run is given. Choose Put them in the books again to go on.")
    return said


def only_for_cash(db: Any, firm_id: str, client_id: str, documents: list[dict]) -> bool:
    """Whether every one of these was paid for as it was made, so that none is left showing as unpaid."""
    till = Till(db, firm_id, client_id)
    return all(till.ledger(i["tally_data"].get("party") or "") for i in documents)
