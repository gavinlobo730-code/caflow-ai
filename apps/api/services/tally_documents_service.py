"""This year's Tally sales and purchases, recorded as sales invoices and purchase bills (POST-B-175).

THE PRODUCT'S OWN DOORS. Each is made by the function the invoice screen and the bill screen use, so the place of supply, the credit terms, the TDS, the
year's lock and the rules on a number are asked of it as of any other. What is given beside the request is what its paper says: the tax by head and the
total, to the paisa (`domain/gst/printed_figures`), and one that does not come to them is not recorded and says why.

DRAFTS FIRST. A year of invoices is somebody else's typing. They come in as drafts, in no ledger and on no return, for the CA to look at and to undo whole;
"Put them in the books" then issues and receives them in the order of their days, a purchase before a sale of the same day, so goods are in stock before
they are sold.

NOTHING IS RECORDED TWICE. A document keeps Tally's own id for its voucher (`source_key`, migration 946). One that is here already is passed over, one that is
an entry already (`services/tally_vouchers_service`, a past year's) is named, and a run that stopped half way finds what it had made.
"""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Optional

from fastapi import HTTPException
from pydantic import ValidationError

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.exceptions import document_failure_detail, refusal_sentence, validation_sentence
from domain.accounting.for_cash import CASH_PURCHASES, CASH_SALES, is_many_sellers
from domain.gst.gstin import problem_with
from domain.spreadsheet_cells import fold_name
from domain.tally.documents import PURCHASE, SALES
from models.invoices import PurchaseBillIn, SalesInvoiceIn
from services.audit_service import log_event
from services.opening_document_service import give_way
from services.tally_ledgers_service import chart
from services.tally_openings_service import Outcome
from services.tally_till_service import Till, not_yet_settled
from services.tally_vouchers_service import Days, documents_here, entries_here

_logger = logging.getLogger("caflow.tally.documents")

INVOICES, BILLS = "client_sales_invoices", "purchase_bills"
KIND_OF = {"sales_invoice": SALES, "purchase_bill": PURCHASE}
_INCOME = ("Revenue", "Income")
#: Where a discount is kept: an account of the year's result.
_RESULT = (*_INCOME, "Expense")
_CHUNK = 200


@dataclass(frozen=True)
class Doors:
    """The invoice and the bill screen's own functions, handed in by the route: a service may not import a router. Each has the name it has there."""
    _create_invoice_core: Callable[..., dict]
    _create_purchase_bill_core: Callable[..., dict]
    issue_invoice: Callable[..., Any]
    receive_purchase_bill: Callable[..., Any]
    delete_invoice: Callable[..., Any]
    delete_purchase_bill: Callable[..., Any]


class _Left(Exception):
    """Why one voucher is not recorded, as a sentence for the CA."""


def _why_the_seller_is_needed(data: dict) -> Optional[str]:
    """What is on this purchase that only its own seller's record can carry, or None: the credit for tax needs their GSTIN (s.16(2)(aa)), tax withheld needs
    their PAN, and tax the client owes itself is on a document that names them (s.31(3)(f) and (g))."""
    printed = data.get("printed") or {}
    if data.get("party_gstin") or any(ln["gst_rate_percent"] for ln in data["lines"]) or any(printed.get(f"{t}_paise") for t in ("cgst", "sgst", "igst", "cess")):
        return "with GST on it, and the credit needs the seller's own GSTIN"
    if data["fields"].get("is_reverse_charge"):
        return "with GST the client pays itself, and the invoice for that names the seller"
    return "with tax withheld from it, and that is deposited under the seller's own PAN" if printed.get("tds_paise") else None


class _Documents:
    """One run over some of the sales and purchases of one job, as the person who pressed the button."""

    def __init__(self, db: Any, firm_id: str, client_id: str, actor: dict, doors: Optional[Doors] = None):
        self.doors: Any = doors       # none where a file is only looked at
        self.db, self.firm_id, self.client_id, self.actor = db, firm_id, client_id, actor
        self.days = Days(db, firm_id, client_id)
        self.client = ((db.table("clients").select("id, gstin, state_code").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data) or [{}])[0]
        self.accounts = {fold_name(a["account_name"]): a for a in chart(db, firm_id, client_id)}
        self.parties = {SALES: self._by_name(self._customers()), PURCHASE: self._by_name(self._vendors())}
        self.catalogue = {fold_name(r["name"]): r for r in fetch_all(
            lambda: db.table("service_catalogue").select("id, name, unit, hsn_sac, is_active").eq("firm_id", firm_id).eq("client_id", client_id),
            label="tally_documents.catalogue") if r.get("is_active", True)}
        self.numbers = {r["invoice_no"] for r in fetch_all(
            lambda: db.table("client_sales_invoices").select("id, invoice_no").eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"),
            label="tally_documents.numbers")}
        self.till = Till(db, firm_id, client_id, self.accounts)
        #: What the two create functions remember over a batch, so that a year costs one read a customer and a month and not one an invoice.
        self.asked: dict[str, dict] = {"locked_fy_cache": {}, "period_lock_cache": {}, "owned_items": {}}
        self.outcomes: dict[str, Outcome] = {}

    def _customers(self) -> list[dict]:
        return fetch_all(lambda: self.db.table("customers").select("id, client_id, name, state_code, gstin, credit_days, is_active, credit_limit_paise")
                         .eq("firm_id", self.firm_id).eq("client_id", self.client_id), label="tally_documents.customers")

    def _vendors(self) -> list[dict]:
        return fetch_all(lambda: self.db.table("vendors").select("*").eq("firm_id", self.firm_id).eq("client_id", self.client_id),
                         label="tally_documents.vendors")

    @staticmethod
    def _by_name(rows: list[dict]) -> dict[str, list[dict]]:
        found: dict[str, list[dict]] = {}
        for row in rows:
            if row.get("is_active", True):
                found.setdefault(fold_name(row["name"]), []).append(row)
        return found

    def _party(self, data: dict, kind: str) -> dict:
        name, word = data["party"], "customer" if kind == SALES else "supplier"
        found = self.parties[kind].get(fold_name(name)) or []
        if not found:
            other = "supplier" if kind == SALES else "customer"
            if self.parties[PURCHASE if kind == SALES else SALES].get(fold_name(name)):
                raise _Left(f"{name} is a {other} of this client and not a {word}. Add them as a {word} under the same name, then import this again.")
            raise _Left(f"{name} is not a {word} of this client. Bring them in from the All Masters file, or add them, then import this again.")
        if len(found) > 1:
            raise _Left(f"{name} is the name of more than one {word} here, so which of them it is cannot be told.")
        party, theirs = found[0], data["party_gstin"]
        if theirs and problem_with(theirs) is None and theirs != (party.get("gstin") or "").upper():
            raise _Left(f"It has GSTIN {theirs} for {name}, and their record here has {party.get('gstin') or 'none'}. Put the right one on their record, then "
                        f"import this again.")
        return party

    def _item(self, line: dict) -> dict:
        """The catalogue item a line is of. A line Tally keeps on a ledger alone, with no stock item, is of a service of that name, made once."""
        name = line["item"] or line["ledger"]
        held = self.catalogue.get(fold_name(name))
        if held:
            return held
        if line["item"]:
            raise _Left(f"{name} is not in this client's catalogue. Bring the stock items in from the All Masters file, then import this again.")
        now = datetime.now(timezone.utc).isoformat()
        made = {"id": str(uuid.uuid4()), "name": name, "unit": None, "hsn_sac": None, "is_active": True}
        self.db.table("service_catalogue").insert({"id": made["id"], "firm_id": self.firm_id, "client_id": self.client_id, "name": name, "kind": "service",
                                                   "gst_rate_bps": None, "default_rate_paise": 0, "is_active": True, "created_at": now, "updated_at": now}).execute()
        self.catalogue[fold_name(name)] = made
        return made

    def _account(self, line: dict, kinds: tuple[str, ...], what: str) -> Optional[str]:
        """The account of the sales or purchase ledger the line is on in Tally. None leaves it to the product's own; a line that is only a ledger must be
        on one of the right kind, or it is something else (a machine sold through a sales voucher)."""
        account = self.accounts.get(fold_name(line["ledger"])) if line["ledger"] else None
        right = account is not None and account.get("account_type") in kinds and account.get("is_active") is not False
        if right:
            return account["id"] if account else None
        if account and not line["item"]:
            raise _Left(f"{line['ledger']} is not {what} in this client's chart of accounts, so what this voucher is cannot be told.")
        return None

    def _line(self, line: dict) -> dict:
        item = self._item(line)
        return {"description": line["description"], "hsn_sac": line["hsn_sac"] or item.get("hsn_sac"), "quantity": line["quantity"], "unit": item.get("unit"),
                "rate_paise": line["rate_paise"], "gst_rate_percent": line["gst_rate_percent"], "cess_rate_bps": line["cess_rate_bps"],
                "is_service": line["is_service"], "service_catalogue_id": item["id"]}

    def _discounts(self, data: dict) -> None:
        """What was taken off the lines is a discount only where its ledger is one. A bank, a card or a second party on it paid for part of the goods."""
        for name in data.get("discounts") or []:
            account = self.accounts.get(fold_name(name))
            if account is None or account.get("account_type") not in _RESULT:
                raise _Left(f"{name} is on it beside its party and is no discount ledger here: it was paid for in more than one way, or by more than one. Record "
                            f"it here by hand.")

    def _buyer(self, data: dict) -> dict:
        """The customer of a sale: its party, or the one customer every sale for cash is recorded under."""
        ledger = None if self.parties[SALES].get(fold_name(data["party"])) else self.till.ledger(data["party"])
        if ledger is None:
            return self._party(data, SALES)
        if data["party_gstin"]:
            raise _Left(f"It was sold for cash to a registered buyer, {data.get('buyer') or 'unnamed'} (GSTIN {data['party_gstin']}), whose invoice goes on GSTR-1 under "
                        f"their own name. Add them as a customer and record it here by hand.")
        refusal = self.till.why_not(ledger)
        if refusal:
            raise _Left(refusal)
        found = self.parties[SALES].get(fold_name(CASH_SALES)) or []
        if not found:
            found = self.parties[SALES][fold_name(CASH_SALES)] = [self.till.customer(self.client.get("state_code"))]
        if len(found) > 1 or found[0].get("gstin"):
            raise _Left(f"It was sold for cash, and {CASH_SALES} is the name of {'more than one customer' if len(found) > 1 else 'a registered customer'} here. Give "
                        f"them another name, then import this again.")
        return found[0]

    def _sale(self, data: dict) -> dict:
        self._discounts(data)
        lines = [{**self._line(ln), "discount_paise": ln["discount_paise"] or None, "income_account_id": self._account(ln, _INCOME, "an income ledger")}
                 if ln["goes_with"] is None else {} for ln in data["lines"]]
        for at, ln in enumerate(data["lines"]):
            if ln["goes_with"] is not None:         # freight or packing: it takes the code and the cess of the goods it is part of the value of
                goods = lines[ln["goes_with"]]
                lines[at] = {**{k: ln[k] for k in ("description", "quantity", "rate_paise", "gst_rate_percent")}, "charge_kind": "other",
                             "hsn_sac": goods["hsn_sac"], "cess_rate_bps": goods["cess_rate_bps"]}
        customer = self._buyer(data)
        if fold_name(customer["name"]) == fold_name(CASH_SALES) and data.get("buyer") and fold_name(data["buyer"]) != fold_name(data["party"]):
            data = {**data, "fields": {**data["fields"], "notes": " ".join(p for p in (f"Sold to {data['buyer']}.", data["fields"].get("notes")) if p)}}
        number = data["fields"]["invoice_no"]
        given = give_way(self.db, self.firm_id, self.client_id, number) if number in self.numbers else None
        if given:
            self.numbers.symmetric_difference_update({number, given})
        asked = SalesInvoiceIn(client_id=self.client_id, customer_id=customer["id"], lines=lines, **data["fields"]).model_dump()
        return self.doors._create_invoice_core({**asked, "printed": data["printed"], "source_key": data["tally_id"], "source_bills": data["bills"] or None}, self.actor, bulk_cache={
            **self.asked, "customer": customer, "client_rec": self.client, "existing_invoice_nos": self.numbers,
            "income_ledgers": self.asked.setdefault("income_ledgers", {})})

    def _seller(self, data: dict) -> dict:
        """The supplier of a purchase: its party, or the one supplier every purchase for cash with no tax on it is recorded under."""
        ledger = None if self.parties[PURCHASE].get(fold_name(data["party"])) else self.till.ledger(data["party"])
        if ledger is None:
            return self._party(data, PURCHASE)
        needs = _why_the_seller_is_needed(data)
        if needs:
            raise _Left(f"It was bought for cash {needs}. Add the seller as a supplier and record it here by hand.")
        refusal = self.till.why_not(ledger, bought=True)
        if refusal:
            raise _Left(refusal)
        found = self.parties[PURCHASE].get(fold_name(CASH_PURCHASES)) or []
        if not found:
            found = self.parties[PURCHASE][fold_name(CASH_PURCHASES)] = [self.till.supplier()]
        if len(found) > 1 or not is_many_sellers(found[0]):
            raise _Left(f"It was bought for cash, and {CASH_PURCHASES} is the name of {'more than one supplier' if len(found) > 1 else 'one seller with a PAN or a GSTIN'} "
                        f"here. Give them another name, then import this again.")
        return found[0]

    def _purchase(self, data: dict) -> dict:
        self._discounts(data)
        lines = [{**self._line(ln), "is_service": bool(ln["is_service"]), "printed_value_paise": ln["printed_value_paise"], "untaxed_kind": ln["untaxed_kind"],
                  "expense_account_id": self._account(ln, ("Expense", "Asset"), "an expense or an asset")} for ln in data["lines"]]
        vendor, number = self._seller(data), data["fields"].get("bill_no")
        if number and is_many_sellers(vendor):     # two sellers may have used one number, and the books take a supplier's number once
            data = {**data, "fields": {**data["fields"], "bill_no": None, "notes": " ".join(p for p in (f"The seller's bill is {number}.", data["fields"].get("notes")) if p)}}
        asked = PurchaseBillIn(client_id=self.client_id, vendor_id=vendor["id"], lines=lines, **data["fields"]).model_dump()
        return self.doors._create_purchase_bill_core({**asked, "printed": data["printed"], "source_key": data["tally_id"], "source_bills": data["bills"] or None}, self.actor, bulk_cache={
            **self.asked, "vendor": vendor, "client_gstin": self.client.get("gstin"), "client_state_code": self.client.get("state_code"),
            "payee": self.asked.setdefault("payee", {})})

    def _made_by_another_job(self, items: list[dict], ids: list[str]) -> set[str]:
        if not ids:
            return set()
        rows = fetch_all_in(lambda: self.db.table("tally_migration_items").select("id, job_id, created_record_id").eq("firm_id", self.firm_id),
                            "created_record_id", ids, label="tally_documents.other_jobs")
        return {str(r["created_record_id"]) for r in rows if r["job_id"] != items[0].get("job_id")}

    def bring_in(self, items: list[dict]) -> None:
        keys = [i["tally_data"]["tally_id"] for i in items]
        here, entries = documents_here(self.db, self.firm_id, self.client_id, keys), entries_here(self.db, self.firm_id, self.client_id, keys)
        others = self._made_by_another_job(items, [i for _which, i in here.values()])
        for item in items:
            data, kind = item["tally_data"], KIND_OF[item["item_type"]]
            table = INVOICES if kind == SALES else BILLS
            if data["tally_id"] in here:
                # One this job had made before it stopped is its own to undo. One another import brought in is not, and there is nothing to do.
                held = here[data["tally_id"]][1]
                self.outcomes[item["id"]] = Outcome() if held in others else Outcome(held, table)
                continue
            try:
                if data["tally_id"] in entries:
                    raise _Left("It is in this client's books already, as an entry that goes on no return. Undo the import that brought it in, then import this "
                                "again.")
                shut = self.days.why_not(data["date"])
                if shut:
                    raise _Left(shut)
                made = self._sale(data) if kind == SALES else self._purchase(data)
                self.outcomes[item["id"]] = Outcome(made["id"], table)
            except _Left as why:
                self.outcomes[item["id"]] = Outcome(problem=str(why))
            except ValidationError as refused:
                self.outcomes[item["id"]] = Outcome(problem=validation_sentence(refused, "What Tally holds for it is not enough to record it"))
            except HTTPException as refused:
                self.outcomes[item["id"]] = Outcome(problem=refusal_sentence(refused))
            except Exception as refused:                                        # noqa: BLE001 - said on this voucher, and the rest go on
                _logger.exception("A Tally %s of client %s was not recorded", kind, self.client_id)
                self.outcomes[item["id"]] = Outcome(problem=document_failure_detail(refused, action="record this voucher"))


def import_documents(db: Any, *, firm_id: str, client_id: str, items: list[dict], actor: dict, doors: Doors) -> tuple[dict[str, Outcome], list[str]]:
    """({item id: what became of it}, the sentences the run ends with)."""
    run = _Documents(db, firm_id, client_id, actor, doors)
    run.bring_in(items)
    made = [i for i in items if run.outcomes[i["id"]].record_id]
    if not made:
        return run.outcomes, []
    for item_type, entity in (("sales_invoice", "sales_invoice"), ("purchase_bill", "purchase_bill")):
        names = [i["tally_data"]["name"] for i in made if i["item_type"] == item_type]
        if names:
            log_event(firm_id, entity, "bulk_import", "create", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
                      new_data={"from": "tally", "count": len(names), "vouchers": names[:100]})
    return run.outcomes, ["The sales and purchases are drafts: in no ledger, on no return and in nobody's balance yet. Look at them, then choose Put them in the "
                          "books."]


def not_in_the_books(db: Any, firm_id: str, client_id: str, sales: list[dict], purchases: list[dict], coming: dict[str, list[str]]) -> Optional[str]:
    """The customers, suppliers and stock items these name that this client has not got and this job does not bring in, said before anything is recorded."""
    run = _Documents(db, firm_id, client_id, {})
    here = {"customer": set(run.parties[SALES]), "supplier": set(run.parties[PURCHASE]), "stock item": set(run.catalogue)}
    comes = {"customer": "customers", "supplier": "vendors", "stock item": "stock_items"}
    ledgers = {fold_name(n) for n in coming.get("ledgers", [])}         # one of these in place of a party is a sale or a purchase for cash, once it is in
    used = {word: {d["party"] for d in those if not run.till.ledger(d["party"]) and fold_name(d["party"]) not in ledgers} for word, those in (("customer", sales), ("supplier", purchases))} | {
            "stock item": {ln["item"] for d in sales + purchases for ln in d["lines"] if ln["item"]}}
    missing = {word: sorted(n for n in names if fold_name(n) not in here[word] | {fold_name(c) for c in coming.get(comes[word], [])})
               for word, names in used.items()}
    said = "; ".join(f"{len(names)} {word}{'' if len(names) == 1 else 's'} ({', '.join(names[:10])}{f' and {len(names) - 10} more' if len(names) > 10 else ''})"
                     for word, names in missing.items() if names)
    return f"The sales and purchases name {said} this client has not got, and one that does will not be recorded. Bring them in first from the All Masters " \
           f"file." if said else None


# ── into the books ─────────────────────────────────────────────────────────────

def _states(db: Any, firm_id: str, client_id: str, items: Iterable[dict]) -> dict[str, dict]:
    """Each document of these items as it stands: its status and its day. One that was deleted since is not in it."""
    ids: dict[str, list[str]] = {INVOICES: [], BILLS: []}
    for item in items:
        if item.get("created_record_id") and item.get("created_record_type") in ids:
            ids[item["created_record_type"]].append(str(item["created_record_id"]))
    invoices = fetch_all_in(lambda: privileged_for(db).table("client_sales_invoices").select("id, status, invoice_date, invoice_no").eq("firm_id", firm_id)
                            .eq("client_id", client_id).is_("deleted_at", "null"), "id", ids[INVOICES], label="tally_documents.invoices")
    bills = fetch_all_in(lambda: privileged_for(db).table("purchase_bills").select("id, status, bill_date, bill_no").eq("firm_id", firm_id)
                         .eq("client_id", client_id).is_("deleted_at", "null"), "id", ids[BILLS], label="tally_documents.bills")
    return {str(r["id"]): r for r in invoices + bills}


def drafts(db: Any, *, firm_id: str, client_id: str, items: list[dict]) -> list[dict]:
    """The job's documents that are still drafts, in the order they go in the books, and any for cash that is there with its money not recorded."""
    states = _states(db, firm_id, client_id, items)
    paid_there = {str(item["id"]): invoice for item, invoice, _ledger in not_yet_settled(db, firm_id, client_id, items)}
    waiting = [{**i, "in_the_books": s.get("status") != "draft", "on": s.get("invoice_date") or s.get("bill_date")} for i in items
               if (s := states.get(str(i.get("created_record_id")))) and (s.get("status") == "draft" or str(i["id"]) in paid_there)]
    return sorted(waiting, key=lambda i: (i["on"], i["item_type"] != "purchase_bill", str(i["tally_id"])))


def put_in_the_books(waiting: list[dict], *, actor: dict, doors: Doors, until: float, told: Any) -> tuple[list[str], bool]:
    """Issue and receive these drafts, one at a time by the screens' own functions: (what the CA is told at the end, whether all were reached). `told(sentence)`
    is called on the way, and the run stops at `until` on the clock `time.monotonic` keeps."""
    done = {"sales_invoice": 0, "purchase_bill": 0}
    refused: dict[str, list[str]] = {}
    left = 0
    for at, item in enumerate(waiting):
        if time.monotonic() > until:
            left = len(waiting) - at
            break
        if item.get("in_the_books"):            # one for cash whose money a run before this did not reach
            continue
        try:
            (doors.issue_invoice if item["item_type"] == "sales_invoice" else doors.receive_purchase_bill)(str(item["created_record_id"]), actor)
            done[item["item_type"]] += 1
        except HTTPException as why:
            refused.setdefault(refusal_sentence(why), []).append(item["tally_data"]["name"])
        except Exception as why:                                                # noqa: BLE001 - said on this one, and the rest go on
            _logger.exception("A %s imported from Tally was not put in the books", item["item_type"])
            refused.setdefault(document_failure_detail(why, action="put this in the books"), []).append(item["tally_data"]["name"])
        if at % 25 == 24:
            told(f"{at + 1} of {len(waiting)} looked at so far.")
    return _what_became(done, refused, left), not left


def _what_became(done: dict[str, int], refused: dict[str, list[str]], left: int) -> list[str]:
    invoices, bills = done["sales_invoice"], done["purchase_bill"]
    said = [f"{invoices} invoice{'' if invoices == 1 else 's'} and {bills} bill{'' if bills == 1 else 's'} went in the books."]
    for why, names in refused.items():
        shown = ", ".join(names[:20]) + (f" and {len(names) - 20} more" if len(names) > 20 else "")
        said.append(f"{len(names)} {'is' if len(names) == 1 else 'are'} still {'a draft' if len(names) == 1 else 'drafts'}: {shown}. {why}")
    if left:
        said.append(f"{left} more {'was' if left == 1 else 'were'} not reached in the time one run is given. Choose Put them in the books again to go on.")
    return said


# ── undoing it ───────────────────────────────────────────────────────────────

def undo_documents(db: Any, *, firm_id: str, client_id: str, items: list[dict], actor: dict, doors: Doors) -> tuple[set[str], list[tuple[str, list[str]]]]:
    """Delete the drafts: (the items undone, the ones kept with why). One that is in the books stays; one already gone counts as undone."""
    states = _states(db, firm_id, client_id, items)
    undone: set[str] = set()
    kept: list[tuple[str, list[str]]] = []
    for item in items:
        state = states.get(str(item["created_record_id"]))
        if state and state["status"] != "draft":
            kept.append((item["tally_data"]["name"], ["in the books since"]))
            continue
        if state:
            (doors.delete_invoice if item["item_type"] == "sales_invoice" else doors.delete_purchase_bill)(str(item["created_record_id"]), actor)
        undone.add(item["id"])
    return undone, kept
