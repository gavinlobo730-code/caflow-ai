"""What a Tally day book shows received and paid beside the year's invoices and bills, recorded as receipts and supplier payments against them (POST-B-175).

AFTER THE DOCUMENTS. A receipt is set against an invoice that is in the books, and the imported ones are drafts until the CA says. So a voucher that is one
receipt or one payment waits with them (`WAITING` on the import's item, in nothing yet) and goes in when they do, in the order of their days, against the
bills Tally set it off to (`domain/tally/settlements`). What Tally left on the account, or set against a bill that is not here, stays on the party's account.

ONE THAT IS MORE THAN A RECEIPT STAYS AN ENTRY: a second party, a discount, bank charges, or a cash box other than the client's one cash ledger. It moves the
accounts and the party's statement as every voucher of the old books does, and is set against no invoice.

ONCE. A receipt made for a voucher takes an id worked out from the client and Tally's own id for it, so the same voucher in a second file, or in a run that
stopped half way, finds it there.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.exceptions import document_failure_detail, refusal_sentence
from domain.banking.matcher import bill_open_paise, invoice_open_paise
from domain.spreadsheet_cells import fold_name
from domain.tally.migration_service import WAITING
from domain.tally.settlements import RECEIPT, Money, Paper, as_money, paper, set_off
from models.invoices import PurchasePaymentIn, ReceiptIn
from services import purchase_payment_service
from services.phase2_journal_service import phase2_journal_service
from services.receipt_service import create_receipt_core
from services.tally_openings_service import Outcome
from services.tally_vouchers_service import ACCOUNT, PAYMENTS, RECEIPTS, Book, Days, money_here, money_id

_logger = logging.getLogger("caflow.tally.settlements")



class _Left(Exception):
    """Why one of them is not in the books yet, as a sentence for the CA."""


class _Settlements:
    def __init__(self, db: Any, firm_id: str, client_id: str):
        self.db, self.firm_id, self.client_id = db, firm_id, client_id
        self.book, self.days = Book(db, firm_id, client_id), Days(db, firm_id, client_id)
        banks = fetch_all(lambda: privileged_for(db).table("bank_accounts").select("id, coa_account_id, currency").eq("firm_id", firm_id)
                          .eq("client_id", client_id).eq("is_active", True), label="tally_settlements.banks")
        self.banks = {b["coa_account_id"]: b for b in banks if b.get("coa_account_id")}
        self._cash: Optional[str] = None
        self._papers: dict[str, list[Paper]] = {}

    def _find(self, name: str) -> tuple[Optional[str], Any]:
        found, _why = self.book.find(name)
        if found is None:
            return None, None
        return (ACCOUNT, self.book.accounts[fold_name(name)]) if found[0] == ACCOUNT else found

    def _is_the_cash_ledger(self, account: dict) -> bool:
        """Whether it is the one a cash receipt typed on the screen would go to. Money kept in another box is not recorded as going through this one."""
        if self._cash is None:
            from domain.accounting.payment_account import resolve_payment_account
            self._cash = str(resolve_payment_account(self.db, firm_id=self.firm_id, client_id=self.client_id, payment_mode="cash",
                                                     find_account=phase2_journal_service._find_account).account_id)
        return str(account["id"]) == self._cash

    def money(self, voucher: dict) -> Optional[Money]:
        money = as_money(voucher, self._find)
        return None if money is None or (money.cash and not self._is_the_cash_ledger(money.account)) else money

    # ── the documents of one party, as money is set against them ──

    def _invoices(self, customer_id: str) -> list[dict]:
        return fetch_all(lambda: self.db.table("client_sales_invoices").select(
            "id, invoice_no, status, source_bills, is_opening, total_paise, paid_paise, credited_paise, debit_note_paise, outstanding_paise")
            .eq("firm_id", self.firm_id).eq("client_id", self.client_id).eq("customer_id", customer_id).is_("deleted_at", "null"), label="tally_settlements.invoices")

    def _bills(self, vendor_id: str) -> list[dict]:
        return fetch_all(lambda: self.db.table("purchase_bills").select(
            "id, bill_no, status, source_bills, is_opening, total_paise, net_payable_paise, paid_paise, debited_paise, credit_note_paise, outstanding_paise")
            .eq("firm_id", self.firm_id).eq("client_id", self.client_id).eq("vendor_id", vendor_id).is_("deleted_at", "null"), label="tally_settlements.bills")

    def papers(self, received: bool, party_id: str, party: str) -> list[Paper]:
        if party_id not in self._papers:
            made = []
            for row in self._invoices(party_id) if received else self._bills(party_id):
                if row.get("status") == "cancelled":
                    continue
                number = str(row["invoice_no"] if received else row["bill_no"] or "")
                # A carried-over bill goes by Tally's own reference, or by that and the party's name where two of them carried the same one.
                also = (number, number.removesuffix(f" ({party})")) if row.get("is_opening") else ()
                made.append(paper(str(row["id"]), number, invoice_open_paise(row) if received else bill_open_paise(row), row.get("source_bills") or [],
                                  draft=row.get("status") == "draft", also=also))
            self._papers[party_id] = made
        return self._papers[party_id]

    # ── one of them ──

    def _bank(self, money: Money) -> Optional[str]:
        return None if money.cash else self.bank_of(money.account)

    def bank_of(self, account: dict) -> str:
        """The bank account here that this ledger is, or why there is none to record it in."""
        bank = self.banks.get(account["id"])
        if bank is None:
            raise _Left(f"{account['account_name']} is not a bank account of this client yet. Add it under Banking with that ledger as its own, then choose "
                        f"Put them in the books again.")
        if (bank.get("currency") or "INR").strip().upper() != "INR":
            raise _Left(f"{account['account_name']} is kept in {bank['currency']}, and Tally's figure is in rupees. Record this one here by hand.")
        return bank["id"]

    def record_money(self, firm_id: str, voucher: dict, actor: dict) -> tuple[str, str, int, list[str]]:
        """Record it: (the table, its id, what of it is set against documents, the references it names that are not here)."""
        money = self.money(voucher)
        if money is None:
            raise _Left("Its ledgers are no longer one party and one bank or cash ledger here. Record it here by hand.")
        shut = self.days.why_not(voucher["date"])
        if shut:
            raise _Left(shut)
        received = voucher["base_type"] == RECEIPT
        party = next(ln["ledger_name"] for ln in voucher["lines"] if self._find(ln["ledger_name"])[1] == money.party_id)
        against = set_off(money.bills, self.papers(received, money.party_id, party), money.paid_paise + money.tds_paise)
        if against.drafts:
            raise _Left(f"It settles {', '.join(against.drafts)}, which {'is' if len(against.drafts) == 1 else 'are'} not in the books yet.")
        text = " ".join(p for p in (f"{voucher['name']} in Tally.", voucher.get("narration") or "") if p)
        said: dict[str, Any] = {"payment_mode": money.how, "bank_account_id": self._bank(money), "reference_no": money.number or None, "notes": text}
        mine = money_id(self.client_id, voucher["tally_id"])
        if received:
            row = self.db.table("customers").select("id, client_id").eq("id", money.party_id).eq("firm_id", firm_id).eq("client_id", self.client_id).limit(1).execute().data[0]
            asked = ReceiptIn(**said, client_id=row["client_id"], customer_id=row["id"], receipt_date=voucher["date"], amount_paise=money.paid_paise, tds_paise=money.tds_paise,
                              allocations=[{"sales_invoice_id": i, "allocated_paise": p} for i, p in against.paise.items()]).model_dump()
            create_receipt_core(firm_id, asked, actor, self.db, row_id=mine)
        else:
            row = self.db.table("vendors").select("id, client_id").eq("id", money.party_id).eq("firm_id", firm_id).eq("client_id", self.client_id).limit(1).execute().data[0]
            asked = PurchasePaymentIn(**said, client_id=row["client_id"], vendor_id=row["id"], payment_date=voucher["date"], amount_paise=money.paid_paise + money.tds_paise,
                                      allocations=[{"purchase_bill_id": i, "allocated_paise": p} for i, p in against.paise.items()]).model_dump()
            purchase_payment_service.create_payment_core(firm_id, asked, actor, self.db, row_id=mine, withheld_there=money.tds_paise)
        against.recorded()
        return (RECEIPTS if received else PAYMENTS), mine, sum(against.paise.values()), against.unknown


# ── when the file comes in ───────────────────────────────────────────────────

def hold(db: Any, *, firm_id: str, client_id: str, items: list[dict]) -> tuple[dict[str, Outcome], list[dict], list[str]]:
    """({the items that wait for the documents: what stands on each}, the vouchers that are entries, the sentences the run ends with)."""
    asked = [i for i in items if i["tally_data"].get("sets_off")]
    if not asked:
        return {}, items, []
    run, here = _Settlements(db, firm_id, client_id), money_here(db, firm_id, client_id, [i["tally_data"]["tally_id"] for i in asked])
    outcomes: dict[str, Outcome] = {}
    for item in asked:
        voucher = item["tally_data"]
        if voucher["tally_id"] in here:
            outcomes[item["id"]] = Outcome()
        elif run.money(voucher) is not None:
            outcomes[item["id"]] = Outcome(None, WAITING)
    waits, entries = sum(1 for o in outcomes.values() if o.record_type == WAITING), [i for i in items if i["id"] not in outcomes]
    said = []
    if waits:
        said.append("What was received from customers and paid to suppliers waits with them, in nothing yet, and goes in when they do, against the invoices and "
                    "bills Tally set it off to.")
    if any(i["tally_data"].get("sets_off") and _names_a_party(run, i["tally_data"]) for i in entries):
        said.append("A receipt or payment that is more than one customer paying or one supplier paid, through one bank or cash ledger, came in as an entry, and "
                    "is set against no invoice or bill.")
    return outcomes, entries, said


def _names_a_party(run: _Settlements, voucher: dict) -> bool:
    return any(run._find(ln["ledger_name"])[0] not in (None, ACCOUNT) for ln in voucher["lines"])


# ── when the documents go in the books ───────────────────────────────────────

def _mark(db: Any, firm_id: str, item: dict, table: str, record: str) -> None:
    privileged_for(db).table("tally_migration_items").update({"created_record_id": record, "created_record_type": table}).eq("id", item["id"]).eq("firm_id", firm_id).execute()


def put_money(db: Any, *, firm_id: str, client_id: str, items: list[dict], actor: dict, until: float, told: Callable[[str], None]) -> list[str]:
    """Record the ones that waited: what the CA is told of them. `until` is when this run stops, on the clock `time.monotonic` keeps."""
    run, here = _Settlements(db, firm_id, client_id), money_here(db, firm_id, client_id, [i["tally_data"]["tally_id"] for i in items])
    done = {RECEIPTS: 0, PAYMENTS: 0}
    refused: dict[str, list[str]] = {}
    unknown: list[str] = []
    left = 0
    for at, item in enumerate(items):
        if time.monotonic() > until:
            left = len(items) - at
            break
        voucher = item["tally_data"]
        if voucher["tally_id"] in here:             # recorded by a run that stopped before it said so
            _mark(db, firm_id, item, *here[voucher["tally_id"]])
            continue
        try:
            table, record, _set, missing = run.record_money(firm_id, voucher, actor)
        except _Left as why:
            refused.setdefault(str(why), []).append(voucher["name"])
            continue
        except HTTPException as why:
            refused.setdefault(refusal_sentence(why), []).append(voucher["name"])
            continue
        except Exception as why:                                                # noqa: BLE001 - said on this one, and the rest go on
            _logger.exception("A %s imported from Tally was not recorded", voucher["base_type"])
            refused.setdefault(document_failure_detail(why, action="record this"), []).append(voucher["name"])
            continue
        _mark(db, firm_id, item, table, record)
        done[table] += 1
        if missing:
            unknown.append(f"{voucher['name']} ({', '.join(missing)})")
        if at % 25 == 24:
            told(f"{at + 1} of {len(items)} receipts and payments looked at so far.")
    return _what_became(done, refused, unknown, left)


def _some(names: list[str], show: int = 20) -> str:
    return ", ".join(names[:show]) + (f" and {len(names) - show} more" if len(names) > show else "")


def _what_became(done: dict[str, int], refused: dict[str, list[str]], unknown: list[str], left: int) -> list[str]:
    went = [f"{done[table]} {word}{'' if done[table] == 1 else 's'}" for table, word in ((RECEIPTS, "receipt"), (PAYMENTS, "payment")) if done[table]]
    said = []
    if went:
        said.append(f"{' and '.join(went)} went in, against the invoices and bills Tally set them off to.")
    if unknown:
        said.append(f"{len(unknown)} name{'s' if len(unknown) == 1 else ''} a bill that is not here, so that much stays on the party's account: {_some(unknown)}.")
    for why, names in refused.items():
        said.append(f"{len(names)} receipt{'' if len(names) == 1 else 's'} or payment{'' if len(names) == 1 else 's'} still {'waits' if len(names) == 1 else 'wait'}: "
                    f"{_some(names)}. {why}")
    if left:
        said.append(f"{left} more receipt{'' if left == 1 else 's'} or payment{'' if left == 1 else 's'} {'was' if left == 1 else 'were'} not reached in the time "
                    f"one run is given. Choose Put them in the books again to go on.")
    return said

