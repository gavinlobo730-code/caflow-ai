"""What each customer and supplier owed or was owed when the books began, brought in from Tally with the bills that make it up (POST-C-153).

TWO THINGS, AND THE LEDGER TAKES ONLY ONE. The balance goes on the customer or supplier and the ledger takes the total of them all
(`opening_balance_service`, the one path that posts an opening position). Each unpaid bill becomes an opening document with its own number and date
(`opening_document_service.bulk_create`), which posts nothing and is what the ageing reads. So the bills of a party should add up to its balance, and
where Tally itself holds an amount in no bill the difference is NAMED on the Opening Balances tab, never spread over the bills.

NOTHING IS OVERWRITTEN. A balance already on a customer that says something else is left as it is and the item says so; a bill already recorded is not
recorded twice, so running the same file again adds nothing.

ALL OF IT STANDS AT ONE DAY: 1 April of the year the job names. Where the client's books were already opened on another day nothing here is written,
because one set of books has one opening day.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.exceptions import document_failure_detail, refusal_sentence
from core.ist_clock import fy_bounds
from core.observability import capture_posting_failure
from domain.accounting import opening_document_import as imp
from domain.accounting import opening_documents as od
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.spreadsheet_cells import fold_name
from services import opening_document_service, period_lock_service
from services.opening_balance_service import AP, AR, existing_opening_date, post_opening_balances
from services.period_validation_service import period_validation_service

_logger = logging.getLogger("caflow.tally.openings")

_KIND = {"customer": od.RECEIVABLE, "vendor": od.PAYABLE}
#: What a balance's item says it wrote, so a rollback knows it is a figure on the party and not the party.
_BALANCE_RECORD = {"customer": "customers.opening_balance_paise", "vendor": "vendors.opening_balance_paise"}


@dataclass(frozen=True)
class Outcome:
    """What became of one item: the record it made (none where it was there already), or why it was not brought in."""
    record_id: Optional[str] = None
    record_type: Optional[str] = None
    problem: Optional[str] = None
    #: Written on the import's item already, in the step that made the record.
    marked: bool = False


def why_the_day_is_shut(db: Any, firm_id: str, client_id: str, on: str) -> Optional[str]:
    """The refusal a posting on this day would meet, asked before anything is written."""
    try:
        period_validation_service.validate_posting_date(firm_id, on)
        period_lock_service.assert_not_closed(db, firm_id, client_id, on)
    except HTTPException as refused:
        return refusal_sentence(refused)
    return None


def active_parties(db: Any, firm_id: str, client_id: str, party_type: str) -> list[dict]:
    if party_type == "customer":
        rows = fetch_all(lambda: db.table("customers").select("id, name, gstin, opening_balance_paise, is_active")
                         .eq("firm_id", firm_id).eq("client_id", client_id), label="tally_openings.customers")
    else:
        rows = fetch_all(lambda: db.table("vendors").select("id, name, gstin, opening_balance_paise, is_active")
                         .eq("firm_id", firm_id).eq("client_id", client_id), label="tally_openings.vendors")
    return [r for r in rows if r.get("is_active", True)]


def _set_balance(db: Any, firm_id: str, client_id: str, party_type: str, party_id: str, paise: int, on: Optional[str]) -> None:
    if party_type == "customer":
        (privileged_for(db).table("customers").update({"opening_balance_paise": paise, "opening_balance_date": on})
         .eq("id", party_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
    else:
        (privileged_for(db).table("vendors").update({"opening_balance_paise": paise, "opening_balance_date": on})
         .eq("id", party_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())


class _Openings:
    """One run over the balances and bills of one job."""

    def __init__(self, db: Any, firm_id: str, client_id: str, on: str, items: list[dict]):
        self.db, self.firm_id, self.client_id, self.on, self.items = db, firm_id, client_id, on, items
        self.outcomes: dict[str, Outcome] = {}
        self.said: list[str] = []
        self.parties = {t: active_parties(db, firm_id, client_id, t) for t in ("customer", "vendor")}

    def refuse(self, items: Iterable[dict], reason: str) -> None:
        for item in items:
            self.outcomes[item["id"]] = Outcome(problem=reason)

    def _same_name(self, party_type: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for p in self.parties[party_type]:
            counts[fold_name(p.get("name"))] = counts.get(fold_name(p.get("name")), 0) + 1
        return counts

    def write_party_balances(self, user_id: Optional[str]) -> bool:
        """Write each balance on its party and post their total. False where the ledger would not take them, and then none is left behind."""
        rows = [i for i in self.items if i["item_type"] == "party_balance"]
        changed: list[tuple[dict, str, str]] = []
        for row in rows:
            data = row["tally_data"]
            party_type, wanted = data["party_type"], int(data["opening_balance_paise"])
            party, problem = imp.find_party(_KIND[party_type], data["party"], data.get("party_gstin"), self.parties[party_type])
            held = int((party or {}).get("opening_balance_paise") or 0)
            if party is None:
                self.refuse([row], problem or "")
            elif held == wanted:
                self.outcomes[row["id"]] = Outcome()
            elif held:
                self.refuse([row], f"{data['party']} already has an opening balance of {rupee_text(held)} here and the file says {rupee_text(wanted)}. "
                                    f"It was left as it is: correct it on the {party_type} if the file is right.")
            else:
                _set_balance(self.db, self.firm_id, self.client_id, party_type, party["id"], wanted, self.on)
                party["opening_balance_paise"] = wanted
                changed.append((row, party_type, party["id"]))
                self.outcomes[row["id"]] = Outcome(party["id"], _BALANCE_RECORD[party_type])
        if not changed:
            return True
        try:
            post_opening_balances(self.firm_id, self.client_id, opening_date=self.on, created_by=user_id, scope=frozenset({AR, AP}))
        except Exception as refused:                                            # noqa: BLE001 - put back, and said on every item
            _logger.warning("Tally openings of client %s were not posted: %s", self.client_id, refused)
            reason = document_failure_detail(refused, action="post these opening balances")
            for _row, party_type, party_id in changed:
                _set_balance(self.db, self.firm_id, self.client_id, party_type, party_id, 0, None)
            self.refuse([row for row, _t, _p in changed], reason)
            return False
        return True

    def write_party_bills(self, auth_user_id: Optional[str]) -> None:
        for party_type, kind in _KIND.items():
            rows = [i for i in self.items if i["item_type"] == "unpaid_bill" and i["tally_data"]["party_type"] == party_type]
            twice = self._same_name(party_type)
            for at in range(0, len(rows), imp.MAX_ROWS):
                part = rows[at:at + imp.MAX_ROWS]
                asked = [imp.ImportRow(
                    row=n, party=d["party"], party_gstin=d.get("party_gstin") if twice.get(fold_name(d["party"]), 0) > 1 else None,
                    document_no=d["document_no"], document_date=d["document_date"], due_date=d.get("due_date"),
                    outstanding_paise=int(d["outstanding_paise"]), notes=d.get("notes")) for n, d in enumerate((i["tally_data"] for i in part), 1)]
                answer = opening_document_service.bulk_create(self.db, self.firm_id, self.client_id, kind=kind, rows=asked, actor_id=auth_user_id)
                for row in answer["rows"]:
                    item = part[row["row"] - 1]
                    if row["status"] == imp.NEW:
                        self.outcomes[item["id"]] = Outcome(row["id"], od.TABLES[kind])
                    elif row["status"] == imp.ALREADY_RECORDED:
                        self.outcomes[item["id"]] = Outcome()
                    else:
                        self.outcomes[item["id"]] = Outcome(problem=" ".join(row["problems"]))

    def compare(self) -> None:
        """What the CA has to look at now, said where the import ends: parties whose bills do not add up, and an account opened twice."""
        apart = sum(opening_document_service.listing(self.db, self.firm_id, self.client_id, kind)["unreconciled_parties"] for kind in od.KINDS)
        if apart:
            self.said.append(f"The bills of {apart} {'party does' if apart == 1 else 'parties do'} not add up to {'its' if apart == 1 else 'their'} opening "
                             f"balance. Each is on this client's Opening Balances tab, with the difference.")
        self.said += [d["sentence"] for d in opening_document_service.double_openings(self.db, self.firm_id, self.client_id)]


def import_openings(db: Any, *, firm_id: str, client_id: str, financial_year: str, items: list[dict], user_id: Optional[str],
                    auth_user_id: Optional[str]) -> tuple[dict[str, Outcome], list[str]]:
    """({item id: what became of it}, the sentences the run ends with). Never raises for what is wrong with an item or a closed year: it says so."""
    on = fy_bounds(financial_year)[0]
    run = _Openings(db, firm_id, client_id, on, items)
    stands = existing_opening_date(db, firm_id, client_id)
    if stands and stands != on:
        run.refuse(items, f"This client's books were opened on {day_text(stands)} and this job's year begins on {day_text(on)}. One set of books has one "
                          f"opening day, so nothing was brought in.")
        return run.outcomes, run.said
    shut = why_the_day_is_shut(db, firm_id, client_id, on)
    if shut:
        run.refuse(items, shut)
        return run.outcomes, run.said
    if run.write_party_balances(user_id):
        run.write_party_bills(auth_user_id)
        run.compare()
    else:
        run.refuse((i for i in items if i["item_type"] == "unpaid_bill"), "The opening balances could not be posted, so the bills behind them were not "
                                                                          "brought in either.")
    return run.outcomes, run.said


# ── undoing it ────────────────────────────────────────────────────────────────────────────────────────────────

def undo_openings(db: Any, *, firm_id: str, client_id: str, items: list[dict], user_id: Optional[str]) -> tuple[set[str], list[tuple[str, list[str]]]]:
    """Take back what `import_openings` wrote: (the items undone, the ones kept with why). A bill something has been settled against stays, and so does
    the balance it is part of; a balance changed since is the CA's figure and stays. Raises, with nothing changed, where the opening day is shut."""
    stands = existing_opening_date(db, firm_id, client_id)
    shut = why_the_day_is_shut(db, firm_id, client_id, stands) if stands else None
    if shut:
        raise HTTPException(status_code=422, detail=shut)
    undone: set[str] = set()
    kept: list[tuple[str, list[str]]] = []
    still_billed: set[tuple[str, str]] = set()
    for item in (i for i in items if i["item_type"] == "unpaid_bill"):
        data = item["tally_data"]
        try:
            opening_document_service.remove(db, firm_id, client_id, kind=_KIND[data["party_type"]], document_id=item["created_record_id"])
        except HTTPException as refused:
            if refused.status_code != 404:                                      # 404: somebody has removed it already, which is what was asked
                kept.append((data["name"], ["something settled against it"]))
                still_billed.add((data["party_type"], fold_name(data["party"])))
                continue
        undone.add(item["id"])
    held = {t: {str(p["id"]): int(p.get("opening_balance_paise") or 0) for p in active_parties(db, firm_id, client_id, t)} for t in ("customer", "vendor")}
    reset = False
    for item in (i for i in items if i["item_type"] == "party_balance"):
        data = item["tally_data"]
        party_type, now = data["party_type"], held[data["party_type"]].get(str(item["created_record_id"]))
        if (party_type, fold_name(data["party"])) in still_billed:
            kept.append((f"the opening balance of {data['party']}", ["a bill of it is settled"]))
            continue
        if now and now != int(data["opening_balance_paise"]):
            kept.append((f"the opening balance of {data['party']}", ["changed since"]))
            continue
        if now:
            _set_balance(db, firm_id, client_id, party_type, item["created_record_id"], 0, None)
            reset = True
        undone.add(item["id"])
    if reset:
        try:
            post_opening_balances(firm_id, client_id, opening_date=stands, created_by=user_id, scope=frozenset({AR, AP}))
        except Exception as refused:
            # The parties say nil and the ledger still carries the old total: the Opening Balances tab shows it as a difference to post.
            capture_posting_failure(refused, operation="tally_openings.undo", firm_id=firm_id, client_id=client_id)
            raise
    return undone, kept
