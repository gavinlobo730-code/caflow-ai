"""Tally's vouchers of a year already kept there, posted as they stood (POST-C-154).

ONE VOUCHER, ONE ENTRY, IN TALLY'S OWN LEDGERS. A sale of the old books is not made a sales invoice here: ours would post its tax and its cost of goods
to accounts Tally never used, and the client's accounts for the year would no longer be the ones they were. So the entry carries the lines the voucher
had, each on the account of that name (POST-C-155), and the customers and suppliers among them are kept beside it, which is what a statement reads.

IT DECLARES NOTHING. What the voucher owed any return was declared from the old books, so no GST return, TDS statement or register here reads it.

NOTHING IS POSTED TWICE. A voucher is known by Tally's own id. In the file again it is passed over; changed in Tally since, it is named and left as it
is. One dated before the books here opened is already inside the opening balances, and is refused.

A voucher is posted whole or not at all, and the rest go on: a ledger nobody brought in stops the vouchers that use it and no others.
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import date
from typing import Any, Iterable, Optional

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.exceptions import document_failure_detail
from core.ist_clock import ist_fy_label
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.spreadsheet_cells import fold_name
from domain.tally.vouchers import ENTRY_TYPE
from services.ledger_door import take_back_rpc
from services.opening_balance_service import existing_opening_date
from services.phase2_journal_service import phase2_journal_service
from services.tally_ledgers_service import FILLED_BY, chart
from services.tally_openings_service import Outcome, active_parties, why_the_day_is_shut
from services.trial_balance_import_service import opening_day

_logger = logging.getLogger("caflow.tally.vouchers")

RECORD = "carried_over_vouchers"
CUSTOMER, VENDOR, ACCOUNT = "customer", "vendor", "account"
#: Vouchers a call. Each posts an entry with its triggers, and the gateway ends a call that runs over eight seconds.
_POST_AT_ONCE = 50
_UNDO_AT_ONCE = 200

#: What `take_back_carried_over_vouchers` (migration 944) can answer -> the words the CA reads.
IN_WORDS = {"reversal": "a reversal of it", "bank_line": "a bank line", "tds_challan": "a TDS challan", "remittance": "a PF, ESI or professional tax payment",
            "disallowance": "a disallowance in the tax computation", "itc_reversal": "a reversal of input tax credit", "suggestion": "a suggested entry"}


class _Said(Exception):
    """What the database said of one voucher, for the one function that turns a refusal into a sentence."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _some(names: Iterable[str], show: int = 10) -> str:
    listed = sorted(set(names))
    return ", ".join(listed[:show]) + (f" and {len(listed) - show} more" if len(listed) > show else "")


class Book:
    """Who and what a ledger name of the old books is, in this client's books."""

    def __init__(self, db: Any, firm_id: str, client_id: str):
        self.accounts = {fold_name(a["account_name"]): a for a in chart(db, firm_id, client_id)}
        self.parties: dict[str, list[tuple[str, str]]] = {}
        for kind in (CUSTOMER, VENDOR):
            for row in active_parties(db, firm_id, client_id, kind):
                self.parties.setdefault(fold_name(row["name"]), []).append((kind, row["id"]))
        self.control = {kind: next((a["id"] for a in self.accounts.values() if a.get("system_account_key") == key), None)
                        for kind, key in ((CUSTOMER, "ar"), (VENDOR, "ap"))}

    def find(self, name: str) -> tuple[Optional[tuple[str, str]], Optional[str]]:
        """((what it is, its id), None), or (None, why it cannot be told)."""
        found: list[tuple[str, str]] = list(self.parties.get(fold_name(name), []))
        account = self.accounts.get(fold_name(name))
        if account:
            found.append((ACCOUNT, account["id"]))
        if not found:
            return None, f"{name} is not in this client's books. Bring its ledger in from the All Masters file, then import this day book again."
        if len(found) > 1:
            return None, f"{name} is the name of more than one customer, supplier or account here, so which of them the voucher moves cannot be told."
        kind, record = found[0]
        if kind != ACCOUNT:
            return (kind, record), None
        filled = FILLED_BY.get((account or {}).get("system_account_key") or "")
        if filled:
            return None, f"{name} is the account that adds up {filled} here, so a voucher cannot be posted to it by name."
        if (account or {}).get("is_active") is False:
            return None, f"{name} is switched off in this client's chart of accounts. Switch it on, then import this day book again."
        return (ACCOUNT, record), None


class Days:
    """Whether a voucher of the old books may be dated the day it is, in this client's books."""

    def __init__(self, db: Any, firm_id: str, client_id: str):
        self.db, self.firm_id, self.client_id = db, firm_id, client_id
        self.opens = min((d for d in (existing_opening_date(db, firm_id, client_id), opening_day(db, firm_id, client_id)) if d), default=None)
        self.shut: dict[str, Optional[str]] = {}

    def why_not(self, on: str) -> Optional[str]:
        if self.opens and on < self.opens:
            return (f"This client's books here open on {day_text(self.opens)}, and what the voucher of {day_text(on)} moved is already in the opening "
                    f"balances. To bring that year's vouchers in, the opening balances must be the ones it began with.")
        year = ist_fy_label(date.fromisoformat(on))
        if year not in self.shut:
            self.shut[year] = why_the_day_is_shut(self.db, self.firm_id, self.client_id, on)
        return self.shut[year]


RECEIPTS, PAYMENTS = "receipts", "purchase_payments"
_MONEY = {RECEIPTS: "a receipt", PAYMENTS: "a payment"}
_NAMESPACE = uuid.UUID("7d0b8f5e-3c0a-4b55-9b3e-0b1750000175")


def money_id(client_id: str, tally_id: str) -> str:
    """The id of the receipt or payment made for a voucher: the same voucher of the same client always comes to the same one."""
    return str(uuid.uuid5(_NAMESPACE, f"{client_id}:{tally_id}"))


def money_here(db: Any, firm_id: str, client_id: str, keys: list[str]) -> dict[str, tuple[str, str]]:
    """Each of these vouchers that is a receipt or a payment of this client already -> (the table, its id)."""
    wanted = {money_id(client_id, k): k for k in keys}
    receipts = fetch_all_in(lambda: privileged_for(db).table("receipts").select("id").eq("firm_id", firm_id).eq("client_id", client_id), "id", list(wanted),
                            label="tally_vouchers.receipts")
    payments = fetch_all_in(lambda: privileged_for(db).table("purchase_payments").select("id").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                            list(wanted), label="tally_vouchers.payments")
    return {wanted[str(r["id"])]: (table, str(r["id"])) for table, rows in ((RECEIPTS, receipts), (PAYMENTS, payments)) for r in rows}


def documents_here(db: Any, firm_id: str, client_id: str, keys: list[str]) -> dict[str, tuple[str, str]]:
    """Each of these vouchers that is an invoice or a bill of this client already (POST-B-175) -> (which, its id)."""
    found: dict[str, tuple[str, str]] = {}
    invoices = fetch_all_in(lambda: privileged_for(db).table("client_sales_invoices").select("id, source_key").eq("firm_id", firm_id)
                            .eq("client_id", client_id), "source_key", keys, label="tally_vouchers.invoices")
    bills = fetch_all_in(lambda: privileged_for(db).table("purchase_bills").select("id, source_key").eq("firm_id", firm_id)
                         .eq("client_id", client_id), "source_key", keys, label="tally_vouchers.bills")
    for table, rows in (("an invoice", invoices), ("a bill", bills)):
        found.update({r["source_key"]: (table, str(r["id"])) for r in rows})
    return found


def entries_here(db: Any, firm_id: str, client_id: str, keys: list[str]) -> set[str]:
    """Which of these vouchers were posted as they stood, by an import of a past year's."""
    rows = fetch_all_in(lambda: privileged_for(db).table("carried_over_vouchers").select("id, source_key").eq("firm_id", firm_id)
                        .eq("client_id", client_id), "source_key", keys, label="tally_vouchers.entries")
    return {r["source_key"] for r in rows}


def fingerprint(data: dict) -> str:
    """A digest of what the voucher says: its day and its lines. The names of the ledgers as Tally gives them, so a renamed account changes nothing."""
    said = [data["date"], *sorted([ln["ledger_name"], bool(ln["is_debit"]), int(ln["amount_paise"])] for ln in data["lines"])]
    return hashlib.sha256(json.dumps(said, ensure_ascii=False).encode()).hexdigest()


def _narration(data: dict) -> str:
    text, reference = data.get("narration") or "", data.get("reference") or ""
    text = text or " ".join(p for p in (data["voucher_type"], data.get("voucher_number")) if p)
    return f"{text} (ref {reference})" if reference and reference not in text else text


class _Vouchers:
    """One run over some of the vouchers of one job."""

    def __init__(self, db: Any, firm_id: str, client_id: str, job_id: Optional[str], user_id: Optional[str]):
        self.db, self.firm_id, self.client_id, self.job_id, self.user_id = db, firm_id, client_id, job_id, user_id
        self.book = Book(db, firm_id, client_id)
        self.days = Days(db, firm_id, client_id)
        self.numbers: set[tuple[str, str]] = set()
        self.outcomes: dict[str, Outcome] = {}
        #: Those of them that are invoices or bills here (POST-B-175).
        self.documents: dict[str, tuple[str, str]] = {}

    def _number(self, data: dict) -> str:
        """What the entry is cited by. Tally may let two vouchers of one kind take one number on one day, so the second carries the end of its own id."""
        number = " ".join(p for p in (data["voucher_type"], data.get("voucher_number")) if p)
        if (data["date"], number) in self.numbers:
            number = f"{number} ({str(data['tally_id'])[-8:]})"
        self.numbers.add((data["date"], number))
        return number

    def _prepared(self, item: dict) -> tuple[Optional[dict], Optional[str]]:
        """The voucher as the ledger takes it, or why it cannot be."""
        data = item["tally_data"]
        problem = self.days.why_not(data["date"])
        if problem:
            return None, problem
        if data["tally_id"] in self.documents:
            return None, f"It is in this client's books already, as {self.documents[data['tally_id']][0]}."
        lines: list[dict] = []
        parties: list[dict] = []
        for at, line in enumerate(data["lines"]):
            found, why = self.book.find(line["ledger_name"])
            if found is None:
                return None, why
            kind, record = found
            account = record if kind == ACCOUNT else self.book.control[kind]
            if account is None:
                owed = "Trade Receivables" if kind == CUSTOMER else "Trade Payables"
                return None, f"This client's chart of accounts has no {owed} account, which {line['ledger_name']} is held in. Add it, then import this again."
            amount = int(line["amount_paise"])
            lines.append({"account_id": account, "debit_paise": amount if line["is_debit"] else 0, "credit_paise": 0 if line["is_debit"] else amount})
            if kind != ACCOUNT:
                parties.append({"line_order": at, f"{kind}_id": record, "bills": line.get("bills")})
        return {
            "item_id": item["id"], "reference_no": self._number(data), "narration": _narration(data), "entry_type": ENTRY_TYPE[data["base_type"]],
            "voucher": {"source_key": data["tally_id"], "voucher_type": data["voucher_type"], "base_type": data["base_type"],
                        "voucher_number": data.get("voucher_number"), "voucher_date": data["date"], "reference": data.get("reference"),
                        "narration": data.get("narration"), "fingerprint": fingerprint(data)},
            "lines": lines, "parties": parties,
        }, None

    def _became(self, answer: dict, voucher: dict) -> Outcome:
        state = answer.get("state")
        if state in ("posted", "already"):
            return Outcome(answer.get("id"), RECORD if answer.get("id") else None, marked=True)
        if state == "differs":
            return Outcome(problem=f"It is in these books already as it stood before ({rupee_text(int(answer['held_paise']))} on {day_text(answer['held_date'])}), "
                                   f"and the file has changed since. Undo the import that brought it in, then import it again.")
        if state == "number_taken":
            return Outcome(problem=f"An entry numbered {voucher['reference_no']} is in these books on that day already, from another file or another copy of "
                                   f"the company, so this one was not posted beside it.")
        return Outcome(problem=document_failure_detail(_Said(answer.get("code") or "", answer.get("said") or ""), action="post this voucher"))

    def post_them(self, items: list[dict]) -> None:
        keys = [i["tally_data"]["tally_id"] for i in items]
        self.documents = {**documents_here(self.db, self.firm_id, self.client_id, keys),
                          **{k: (_MONEY[table], made) for k, (table, made) in money_here(self.db, self.firm_id, self.client_id, keys).items()}}
        going: list[dict] = []
        for item in items:
            voucher, problem = self._prepared(item)
            if voucher is None:
                self.outcomes[item["id"]] = Outcome(problem=problem)
            else:
                going.append(voucher)
        for at in range(0, len(going), _POST_AT_ONCE):
            part = {v["item_id"]: v for v in going[at:at + _POST_AT_ONCE]}
            try:
                said = phase2_journal_service.carry_over_vouchers(self.db, self.firm_id, self.client_id, self.job_id, list(part.values()),
                                                                  created_by=self.user_id)
            except Exception as refused:                                        # noqa: BLE001 - said on each voucher of the batch
                _logger.exception("A batch of %d Tally vouchers of client %s was not posted", len(part), self.client_id)
                reason = document_failure_detail(refused, action="post this voucher")
                said = []
                self.outcomes.update({i: Outcome(problem=reason) for i in part})
            for answer in said:
                self.outcomes[answer["item_id"]] = self._became(answer, part[answer["item_id"]])


# ── before and after ────────────────────────────────────────────────────────────────────────────────────────────

def not_in_the_books(db: Any, firm_id: str, client_id: str, vouchers: list[dict], coming: Iterable[str]) -> Optional[str]:
    """The ledgers these vouchers use that this client has not got, said before anything is posted. `coming` are the ones the same file brings in."""
    book, expected = Book(db, firm_id, client_id), {fold_name(n) for n in coming}
    names = {ln["ledger_name"] for v in vouchers for ln in v["lines"]}
    missing = [n for n in names if fold_name(n) not in expected and fold_name(n) not in book.accounts and fold_name(n) not in book.parties]
    if not missing:
        return None
    n = len(missing)
    return (f"{n} ledger{'' if n == 1 else 's'} these vouchers use {'is' if n == 1 else 'are'} not in this client's books, and a voucher that uses "
            f"{'it' if n == 1 else 'one'} will not be posted: {_some(missing)}. Bring {'it' if n == 1 else 'them'} in first from the All Masters file.")


def _bank_ledgers(db: Any, firm_id: str, client_id: str) -> set[str]:
    rows = fetch_all(lambda: privileged_for(db).table("bank_accounts").select("id, coa_account_id").eq("firm_id", firm_id).eq("client_id", client_id),
                     label="tally_vouchers.banks")
    return {r["coa_account_id"] for r in rows if r.get("coa_account_id")}


def _has_imported_documents(db: Any, firm_id: str, client_id: str) -> bool:
    """Whether this client's sales or purchases came in from its old books as invoices and bills, whose goods the stock register follows."""
    invoice = (privileged_for(db).table("client_sales_invoices").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
               .not_.is_("source_key", "null").limit(1).execute().data)
    bill = (privileged_for(db).table("purchase_bills").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
            .not_.is_("source_key", "null").limit(1).execute().data)
    return bool(invoice or bill)


def _next_steps(db: Any, firm_id: str, client_id: str, book: Book, posted: list[dict]) -> list[str]:
    """What the CA has to know of vouchers that came in as they stood. No counts: the import may be told of them a part at a time."""
    if not posted:
        return []
    beside_documents = _has_imported_documents(db, firm_id, client_id)
    said = ["The other vouchers came in as entries: they move the accounts and what each customer and supplier owes, and go on no return." if beside_documents else
            "The vouchers came in as they stood in Tally and declare nothing here: the GST, TDS and other returns of those months were made from the old "
            "books, and the ones prepared here leave them out."]
    if any(v.get("moves_stock") for v in posted) and not beside_documents:
        said.append("Tally holds the value of the closing stock in no voucher, so the stock account still shows the opening stock. Pass the year's change in "
                    "stock from Tally's Stock Summary.")
    banks = _bank_ledgers(db, firm_id, client_id)
    used = {(book.accounts.get(fold_name(ln["ledger_name"])) or {}).get("id") for v in posted for ln in v["lines"]}
    if banks & used:
        said.append("Their bank entries show on a bank reconciliation as not yet seen on a statement here, until that year's statement is uploaded and its "
                    "lines are tied to them.")
    if any(ln.get("bills") for v in posted for ln in v["lines"]):
        said.append("The unpaid bills brought in with the opening balances are still as they stood on the opening day. What each customer and supplier owes is "
                    "right on their statements; which bills it is made of is Tally's Bills Receivable and Bills Payable.")
    return said


def import_vouchers(db: Any, *, firm_id: str, client_id: str, items: list[dict], user_id: Optional[str]) -> tuple[dict[str, Outcome], list[str]]:
    """({item id: what became of it}, the sentences the run ends with)."""
    run = _Vouchers(db, firm_id, client_id, items[0].get("job_id"), user_id)
    run.post_them(items)
    posted = [i["tally_data"] for i in items if run.outcomes[i["id"]].record_id]
    return run.outcomes, _next_steps(db, firm_id, client_id, run.book, posted)


def undo_vouchers(db: Any, *, firm_id: str, client_id: str, items: list[dict], user_id: Optional[str]) -> tuple[set[str], list[tuple[str, list[str]]]]:
    """Take the vouchers off the books: (the items undone, the ones kept with why). One already gone counts as undone, so it can be run again."""
    undone: set[str] = set()
    kept: list[tuple[str, list[str]]] = []
    for at in range(0, len(items), _UNDO_AT_ONCE):
        part = items[at:at + _UNDO_AT_ONCE]
        answer = take_back_rpc(db, [str(i["created_record_id"]) for i in part], firm_id=firm_id, client_id=client_id, user_id=user_id).execute().data or {}
        held: dict[str, list[str]] = answer.get("kept") or {}
        for item in part:
            uses = held.get(str(item["created_record_id"]))
            if uses:
                kept.append((item["tally_data"].get("name") or "a voucher", sorted(IN_WORDS.get(u, u) for u in uses)))
            else:
                undone.add(item["id"])
    return undone, kept
