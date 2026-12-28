"""A sale Tally holds with a cash or a bank ledger as its party: a counter sale, paid for as it was made (POST-A-950).

Tally has no customer on it, and a shop's whole turnover may be sales of this kind. It is recorded under one customer of the client, "Cash sales", who is
unregistered, so it is in GSTR-1's sales to unregistered persons at the State the voucher gives; and once the invoice is in the books the money is recorded
as received the same day, into the ledger that was its party, so nothing shows as owed.

WHAT IS NOT GUESSED. A buyer who gave a GSTIN is a registered person, whose invoice goes on the return under their own name: that one is named. Cash kept
in a box other than the one a cash receipt goes to here is named too, because the receipt would go to the wrong ledger.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all_in
from core.db_provider import privileged_for
from core.exceptions import document_failure_detail
from domain.spreadsheet_cells import fold_name
from models.invoices import ReceiptIn
from services.receipt_service import create_receipt_core
from services.tally_ledgers_service import chart
from services.tally_settlements_service import _Left, _Settlements
from services.tally_vouchers_service import money_id

_logger = logging.getLogger("caflow.tally.till")

CASH_SALES = "Cash sales"


class Till:
    """The cash and bank ledgers of a client that a sale can name in place of a customer."""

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

    def why_not(self, account: dict) -> Optional[str]:
        """Why what a sale brought into this ledger could not be recorded as received there."""
        if str(account.get("account_subtype") or "").lower() == "cash" and not self.money._is_the_cash_ledger(account):
            return (f"{account['account_name']} is not the ledger a cash receipt goes to for this client, so what it was paid cannot be recorded there. Record this "
                    f"sale here by hand.")
        return None

    def customer(self, state_code: Optional[str]) -> dict:
        """The one customer these sales are recorded under, made the first time."""
        made = privileged_for(self.db).table("customers").insert({
            "firm_id": self.firm_id, "client_id": self.client_id, "name": CASH_SALES, "state_code": state_code, "credit_days": 0}).execute().data
        return made[0]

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


def not_yet_received(db: Any, firm_id: str, client_id: str, items: list[dict], *, till: Optional[Till] = None) -> list[tuple[dict, dict, dict]]:
    """(item, invoice, ledger) of each counter sale among these that is in the books with nothing received on it. What somebody has received since, by hand
    or by the run before, is theirs."""
    till = till or Till(db, firm_id, client_id)
    sold = {str(i["created_record_id"]): (i, ledger) for i in items if i["item_type"] == "sales_invoice" and i.get("created_record_id")
            and (ledger := till.ledger(i["tally_data"].get("party") or ""))}
    if not sold:
        return []
    rows = fetch_all_in(lambda: privileged_for(db).table("client_sales_invoices").select("id, customer_id, invoice_date, status, total_paise, paid_paise")
                        .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"), "id", list(sold), label="tally_till.invoices")
    return [(sold[str(r["id"])][0], r, sold[str(r["id"])][1]) for r in sorted(rows, key=lambda r: (str(r["invoice_date"]), str(r["id"])))
            if r.get("status") not in ("draft", "cancelled") and int(r.get("total_paise") or 0) > 0 and not int(r.get("paid_paise") or 0)]


def put_till_money(db: Any, *, firm_id: str, client_id: str, items: list[dict], actor: dict, until: float, told: Callable[[str], None]) -> list[str]:
    """Record what these counter sales brought in: what the CA is told of it. `until` is when this run stops, on the clock `time.monotonic` keeps."""
    till = Till(db, firm_id, client_id)
    waiting = not_yet_received(db, firm_id, client_id, items, till=till)
    done, left = 0, 0
    refused: dict[str, list[str]] = {}
    for at, (item, invoice, ledger) in enumerate(waiting):
        if time.monotonic() > until:
            left = len(waiting) - at
            break
        if at % 25 == 24:
            told(f"What {at} of {len(waiting)} sales for cash brought in looked at so far.")
        try:
            till.receive_for_the_sale(firm_id, invoice, ledger, item["tally_data"], actor)
            done += 1
        except _Left as why:
            refused.setdefault(str(why), []).append(item["tally_data"]["name"])
        except HTTPException as why:
            refused.setdefault(str(why.detail), []).append(item["tally_data"]["name"])
        except Exception as why:                                                # noqa: BLE001 - said on this one, and the rest go on
            _logger.exception("What a counter sale of client %s brought in was not recorded", client_id)
            refused.setdefault(document_failure_detail(why, action="record this"), []).append(item["tally_data"]["name"])
    said = [f"{done} sale{'' if done == 1 else 's'} for cash {'is' if done == 1 else 'are'} recorded as paid on the day."] if done else []
    for why, names in refused.items():
        shown = ", ".join(names[:20]) + (f" and {len(names) - 20} more" if len(names) > 20 else "")
        said.append(f"What {len(names)} sale{'' if len(names) == 1 else 's'} for cash brought in {'is' if len(names) == 1 else 'are'} not recorded yet: {shown}. {why}")
    if left:
        said.append(f"What {left} more sale{'' if left == 1 else 's'} for cash brought in {'was' if left == 1 else 'were'} not reached in the time one run is given. "
                    f"Choose Put them in the books again to go on.")
    return said


def only_for_cash(db: Any, firm_id: str, client_id: str, documents: list[dict]) -> bool:
    """Whether every one of these is a sale paid for as it was made, so that none is left showing as unpaid."""
    till = Till(db, firm_id, client_id)
    return all(i["item_type"] == "sales_invoice" and till.ledger(i["tally_data"].get("party") or "") for i in documents)
