"""Tally's other ledgers brought in as accounts of the client, and what each held when the books began (POST-C-155).

TWO THINGS. A ledger that is no customer and no supplier becomes an account of THIS client, of the type and kind its Tally group says
(`domain/tally/ledger_groups`), or is matched by name to an account the client already sees. Its opening balance is posted once for all of them by
`trial_balance_import_service.post_ledger_openings`, against Opening Balance Equity, which is where the customers', the suppliers' and the stock's
openings also stand: so when everything Tally holds has come in, Opening Balance Equity is left with Tally's own difference in opening balances and
every account says what Tally says.

AN ACCOUNT ON THE CHART IS USED, NOT COPIED. A name may stand once in what one client sees (migration 819), so "Office Rent" of the firm's own chart is
the ledger's account. Where the two disagree about what kind of account it is, or the account is one the product fills by itself (what customers owe,
what is owed to suppliers, the stock), the ledger is left and named.

NOTHING IS OVERWRITTEN. An account that already holds another opening balance keeps it and the item says so; one that holds the same is done, so
running the same file again adds nothing.
"""
from __future__ import annotations

import logging
from typing import Any, Iterable, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.exceptions import document_failure_detail
from core.ist_clock import fy_bounds
from core.observability import capture_posting_failure, capture_soft_failure
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.spreadsheet_cells import fold_name
from domain.tally import ledger_groups
from fastapi import HTTPException
from services import chart_group_service
from services import trial_balance_import_service as trial_balance
from services.opening_balance_service import existing_opening_date
from services.phase2_journal_service import phase2_journal_service
from services.tally_openings_service import Outcome, why_the_day_is_shut

_logger = logging.getLogger("caflow.tally.ledgers")

RECORD = "chart_of_accounts"
#: What a balance's item says it wrote, so a rollback knows it is a figure on the account and not the account.
OPENING_RECORD = "chart_of_accounts.opening_balance"
_CHUNK = 200

#: The accounts the product fills from other records, and what fills each.
FILLED_BY = {"ar": "what each customer owes", "ap": "what is owed to each supplier", "inventory": "the stock items"}

#: What `accounts_named_elsewhere` (migration 943) can answer -> the words the CA reads.
IN_WORDS = {
    "entries": "entries in the ledger", "bank_account": "a bank account", "bank_lines": "bank lines", "bank_rule": "a bank rule",
    "purchases": "a purchase or an order", "sales": "a sale or a note", "stock_item": "a stock item", "fixed_asset": "a fixed asset",
    "schedule": "a recurring entry", "production": "the manufacturing account", "year_end": "the year end", "budget": "a budget", "cost_centre_rule": "a rule that shares a cost",
    "loan": "a loan's schedule",
    "group_accounts": "the group's accounts",
    "account_under_it": "an account under it",
}
#: Not a use: the opening balance this import posted, put back to nil. It stays in the ledger, so the account cannot be deleted.
OWN_ENTRIES = "opening_entries"


def _listed(names: Iterable[str], show: int = 20) -> str:
    all_names = sorted(names)
    return ", ".join(all_names[:show]) + (f" and {len(all_names) - show} more" if len(all_names) > show else "")


def chart(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """Every account this client sees, its own and the firm-level ones. Read with the API's own client: the caller's right to the client is asserted
    by the route, and an account they could not see would be proposed again and refused by the database."""
    return fetch_all(lambda: privileged_for(db).table("chart_of_accounts")
                     .select("id, account_name, account_code, account_type, account_subtype, system_account_key, client_id, is_active").eq("firm_id", firm_id)
                     .or_(f"client_id.eq.{client_id},client_id.is.null"), label="tally_ledgers.chart")


def _same_kind(held: str, wanted: str, tally_group: str) -> bool:
    """Whether an account on the chart can be the ledger's. Tax ledgers are one group in Tally whichever way they stand, so an input tax account, an
    asset here, is the ledger of that name under Duties & Taxes."""
    held = ledger_groups.REVENUE if held == "Income" else held
    if (tally_group or "").lower() == ledger_groups.DUTIES_AND_TAXES:
        return held in (ledger_groups.ASSET, ledger_groups.LIABILITY)
    return held == wanted


class _Ledgers:
    """One run over the ledgers and opening balances of one job."""

    def __init__(self, db: Any, firm_id: str, client_id: str, on: str, closed: Optional[str]):
        self.db, self.firm_id, self.client_id, self.on, self.closed = db, firm_id, client_id, on, closed
        self.outcomes: dict[str, Outcome] = {}
        self.matched: list[str] = []
        self.accounts = {fold_name(a["account_name"]): a for a in chart(db, firm_id, client_id)}
        self.codes = {str(a.get("account_code") or "").strip().upper() for a in self.accounts.values()}
        self.contra = next((a["id"] for a in self.accounts.values() if "opening balance equity" in a["account_name"].lower()
                            and a.get("is_active") is not False), None)
        self.next_code: dict[str, int] = {}

    # ── the accounts ──

    def _code(self, account_type: str) -> str:
        """The next free code of the kind: 1T0001 for an asset, 2T0001 for a liability, so a chart in code order keeps Tally's accounts among their own."""
        block = {ledger_groups.ASSET: "1", ledger_groups.LIABILITY: "2", ledger_groups.EQUITY: "3", ledger_groups.REVENUE: "4"}.get(account_type, "5")
        n = self.next_code.get(block, 1)
        while f"{block}T{n:04d}" in self.codes:
            n += 1
        self.next_code[block] = n + 1
        return f"{block}T{n:04d}"

    def _why_not_this_one(self, account: dict, data: dict) -> Optional[str]:
        """Why the account of that name on the chart cannot be this ledger's, or None."""
        name = account["account_name"]
        filled = FILLED_BY.get(account.get("system_account_key") or "")
        if filled:
            return f"{name} is the account that adds up {filled} here, so a ledger of that name cannot be brought into it. Rename it in Tally and export again."
        if account["id"] == self.contra:
            return f"{name} is where the difference in the opening balances is held here. Rename the ledger in Tally and export again."
        if not _same_kind(account["account_type"], data["account_type"], data.get("tally_group") or ""):
            return (f"{name} is on this client's chart as {account['account_type'].lower()} and Tally holds it under {data['tally_group']}, which is "
                    f"{data['account_type'].lower()}. Rename one of the two, then run this again.")
        if account.get("is_active") is False and account.get("client_id") is None:
            return f"{name} is switched off in your firm's own chart of accounts. Switch it on there, then run this again."
        return None

    def add(self, items: list[dict]) -> None:
        """Record each ledger that is not on the chart yet."""
        new: list[tuple[dict, dict]] = []
        for item in items:
            data = item["tally_data"]
            held = self.accounts.get(fold_name(data["name"]))
            if held is None:
                row = {"account_name": data["name"], "account_code": self._code(data["account_type"]), "account_type": data["account_type"],
                       "account_subtype": data.get("account_subtype"), "parent_group": data.get("parent_group"), "sub_group": data.get("sub_group")}
                new.append((item, row))
                self.accounts[fold_name(data["name"])] = {**row, "id": None, "client_id": self.client_id, "is_active": True}
                continue
            problem = self._why_not_this_one(held, data)
            if problem is None and held.get("is_active") is False:
                self._switch_on(held["id"])
                held["is_active"] = True
                self.outcomes[item["id"]] = Outcome(held["id"], RECORD)
                continue
            self.outcomes[item["id"]] = Outcome(problem=problem)
            if problem is None:
                self.matched.append(data["name"])
        for at in range(0, len(new), _CHUNK):
            self._insert(new[at:at + _CHUNK])

    def _switch_on(self, account_id: str) -> None:
        (privileged_for(self.db).table("chart_of_accounts").update({"is_active": True}).eq("id", account_id).eq("firm_id", self.firm_id)
         .eq("client_id", self.client_id).execute())

    def _insert(self, part: list[tuple[dict, dict]]) -> None:
        try:
            made = (privileged_for(self.db).table("chart_of_accounts").insert([{
                "firm_id": self.firm_id, "client_id": self.client_id, "account_code": row["account_code"], "account_name": row["account_name"],
                "account_type": row["account_type"], "account_subtype": row["account_subtype"], "parent_group": row["parent_group"],
                "sub_group": row["sub_group"], "is_active": True,
            } for _item, row in part]).execute().data or [])
        except Exception as refused:                                            # noqa: BLE001 - said on each item of the chunk
            _logger.warning("Tally ledgers of client %s were refused: %s", self.client_id, refused)
            reason = document_failure_detail(refused, action="add this ledger to the chart of accounts")
            self.outcomes.update({i["id"]: Outcome(problem=reason) for i, _row in part})
            return
        ids = {m["account_name"]: m["id"] for m in made}
        for item, row in part:
            self.accounts[fold_name(row["account_name"])]["id"] = ids[row["account_name"]]
            self.outcomes[item["id"]] = Outcome(ids[row["account_name"]], RECORD)

    # ── the groups they were under ──

    def group_as_tally_did(self, items: list[dict], user_id: Optional[str]) -> list[str]:
        """Put each ledger under the groups it had in Tally, however deep (POST-B-189). A heading and no figure, so one that cannot be made is said and stops nothing."""
        paths: dict[str, list[str]] = {}
        for item in items:
            data, account = item["tally_data"], self.accounts.get(fold_name(item["tally_data"]["name"]))
            outcome = self.outcomes.get(item["id"])
            if account and account.get("id") and outcome and outcome.problem is None:
                names = data.get("group_path") or [data.get("parent_group"), data.get("sub_group")]        # a job read before the path was kept
                paths[str(account["id"])] = [n for n in names if n]
        if not paths:
            return []
        try:
            made = chart_group_service.bring_from_tally(self.db, firm_id=self.firm_id, client_id=self.client_id, paths=paths, user_id=user_id)
        except Exception as e:                                                   # noqa: BLE001 - the ledgers are in; only their headings are not
            capture_soft_failure(e, operation="tally_ledgers.groups", firm_id=self.firm_id, client_id=self.client_id)
            return ["The ledgers came in and their Tally groups did not. Open Accounting, Chart of Accounts, Groups, and press Start from the chart's own headings."]
        if not made["accounts"]:
            return []
        return [f"{made['accounts']} ledger{'' if made['accounts'] == 1 else 's'} {'is' if made['accounts'] == 1 else 'are'} under the groups they had in Tally. The trial balance, profit and loss and "
                f"balance sheet can be read by those groups."]

    # ── what each held when the books began ──

    def open_with(self, items: list[dict], user_id: Optional[str]) -> None:
        """Post every opening balance that can be, in one entry."""
        if not items:
            return
        shut = self.closed or (None if self.contra else "This client's chart of accounts has no Opening Balance Equity account, which every opening balance "
                                                        "is held against. Add it to your firm's chart, then run this again.")
        if shut:
            self.outcomes.update({i["id"]: Outcome(problem=shut) for i in items})
            return
        held = trial_balance.opening_position(self.db, self.firm_id, self.client_id)
        going: dict[str, int] = {}
        posted: list[dict] = []
        for item in items:
            data, wanted = item["tally_data"], -int(item["tally_data"]["amount_paise"])         # the ledger's debit is positive, Tally's credit is
            account = self.accounts.get(fold_name(data["name"]))
            if account is None or not account.get("id"):
                self.outcomes[item["id"]] = Outcome(problem=f"{data['name']} is not on this client's chart of accounts. Choose the ledgers as well as their "
                                                            f"opening balances.")
                continue
            problem, now = self._why_not_this_one(account, data), held.get(account["id"], 0)
            if problem is None and now and now != wanted:
                problem = (f"{data['name']} already has an opening balance of {_as_said(now)} here and the file says {_as_said(wanted)}. It was left as it is.")
            self.outcomes[item["id"]] = Outcome(problem=problem)
            if problem is None and now != wanted:
                going[account["id"]] = wanted
                posted.append(item)
        if not going:
            return
        try:
            trial_balance.post_ledger_openings(self.db, self.firm_id, self.client_id, going, str(self.contra), on=self.on, created_by=user_id)
        except Exception as refused:                                            # noqa: BLE001 - one entry, so none of them was posted
            _logger.warning("Tally openings of client %s's ledgers were not posted: %s", self.client_id, refused)
            reason = document_failure_detail(refused, action="post these opening balances")
            self.outcomes.update({i["id"]: Outcome(problem=reason) for i in posted})
            return
        for item in posted:
            self.outcomes[item["id"]] = Outcome(self.accounts[fold_name(item["tally_data"]["name"])]["id"], OPENING_RECORD)

    # ── what the CA does next ──

    def next_steps(self, ledgers: list[dict]) -> list[str]:
        made = [i["tally_data"] for i in ledgers if self.outcomes[i["id"]].record_id]
        under = {name: (d.get("tally_group") or "").lower() for d in made for name in [d["name"]]}
        said = []
        if self.matched:
            said.append(f"{_listed(self.matched)} {'was' if len(self.matched) == 1 else 'were'} already on this client's chart of accounts and "
                        f"{'was' if len(self.matched) == 1 else 'were'} used, not added again.")
        banks = [n for n, g in under.items() if g in (ledger_groups.BANK_ACCOUNTS, ledger_groups.BANK_OD)]
        if banks:
            said.append(f"Add each bank account under Banking and choose its own ledger from Tally ({_listed(banks)}), with no opening balance of its own, so "
                        f"its statements post to it and its opening balance is not counted twice.")
        loans = [n for n, g in under.items() if g in ledger_groups.LOANS]
        if loans:
            said.append(f"Tally does not say when a loan falls due. {_listed(loans)} {'is' if len(loans) == 1 else 'are'} with the long-term borrowings: move "
                        f"any due within twelve months on the Schedule III mapping.")
        own = [d["name"] for d in made if not d.get("account_subtype")]
        if own:
            said.append(f"{_listed(own)} {'is' if len(own) == 1 else 'are'} under a group of your own in Tally, so which Schedule III line "
                        f"{'it belongs' if len(own) == 1 else 'they belong'} on is for you to choose on the Schedule III mapping.")
        return said


def _as_said(debit_paise: int) -> str:
    return f"{rupee_text(abs(debit_paise))} {'debit' if debit_paise > 0 else 'credit'}"


def import_ledgers(db: Any, *, firm_id: str, client_id: str, financial_year: str, items: list[dict],
                   user_id: Optional[str]) -> tuple[dict[str, Outcome], list[str]]:
    """({item id: what became of it}, the sentences the run ends with)."""
    on = fy_bounds(financial_year)[0]
    ledgers, openings = ([i for i in items if i["item_type"] == t] for t in ("ledger", "opening_balance"))
    others = [d for d in (existing_opening_date(db, firm_id, client_id), trial_balance.opening_day(db, firm_id, client_id)) if d and d != on]
    closed = (f"This client's books were opened on {day_text(others[0])} and this job's year begins on {day_text(on)}. One set of books has one opening "
              f"day, so this balance was not brought in." if others else why_the_day_is_shut(db, firm_id, client_id, on))
    run = _Ledgers(db, firm_id, client_id, on, closed)
    run.add(ledgers)
    run.open_with(openings, user_id)
    return run.outcomes, run.next_steps(ledgers) + run.group_as_tally_did(ledgers, user_id)


# ── undoing it ────────────────────────────────────────────────────────────────────────────────────────────────

def named_elsewhere(db: Any, firm_id: str, account_ids: list[str]) -> dict[str, set[str]]:
    """{account: what names it} for the accounts anything names (`accounts_named_elsewhere`, migration 943). Raises where it cannot be asked: an
    unknown is a reason to stop, never an account nothing uses."""
    found: dict[str, set[str]] = {}
    for at in range(0, len(account_ids), _CHUNK):
        rows = privileged_for(db).rpc("accounts_named_elsewhere", {"p_firm_id": firm_id, "p_account_ids": account_ids[at:at + _CHUNK]}).execute().data or []
        for row in rows:
            found.setdefault(str(row["account_id"]), set()).add(row["named_by"])
    return found


def _take_back_openings(db: Any, firm_id: str, client_id: str, items: list[dict], user_id: Optional[str]) -> tuple[set[str], list[tuple[str, list[str]]]]:
    """The opening balances off the ledger, each to nil. One changed since is the CA's figure and stays."""
    held = trial_balance.opening_position(db, firm_id, client_id)
    undone: set[str] = set()
    kept: list[tuple[str, list[str]]] = []
    going: dict[str, int] = {}
    for item in items:
        data, account_id = item["tally_data"], str(item["created_record_id"])
        now = held.get(account_id, 0)
        if now and now != -int(data["amount_paise"]):
            kept.append((f"the opening balance of {data['name']}", ["changed since"]))
            continue
        undone.add(item["id"])
        if now:
            going[account_id] = 0
    if going:
        day = trial_balance.opening_day(db, firm_id, client_id)
        shut = why_the_day_is_shut(db, firm_id, client_id, day) if day else None
        if shut:
            raise HTTPException(status_code=422, detail=shut)
        contra = phase2_journal_service._find_account(db, firm_id, client_id, trial_balance.OPENING_EQUITY)
        trial_balance.post_ledger_openings(db, firm_id, client_id, going, contra, on=str(day), created_by=user_id)
    return undone, kept


def undo_ledgers(db: Any, *, firm_id: str, client_id: str, items: list[dict], user_id: Optional[str]) -> tuple[set[str], list[tuple[str, list[str]]]]:
    """Take back what `import_ledgers` wrote: (the items undone, the ones kept with why). An account anything names stays. One that only held its
    opening balance stays on the chart switched off, because the ledger keeps the entries that opened it and put it back to nil."""
    undone, kept = _take_back_openings(db, firm_id, client_id, [i for i in items if i["item_type"] == "opening_balance"], user_id)
    ledgers = [i for i in items if i["item_type"] == "ledger"]
    named = named_elsewhere(db, firm_id, [str(i["created_record_id"]) for i in ledgers])
    switched_off: list[str] = []
    going: list[str] = []
    for item in ledgers:
        account_id = str(item["created_record_id"])
        uses = named.get(account_id, set()) - {OWN_ENTRIES}
        if uses:
            kept.append((item["tally_data"]["name"], sorted(IN_WORDS.get(u, u) for u in uses)))
            continue
        undone.add(item["id"])
        (switched_off if account_id in named else going).append(account_id)
    own = privileged_for(db)
    try:
        for at in range(0, len(switched_off), _CHUNK):
            (own.table("chart_of_accounts").update({"is_active": False}).eq("firm_id", firm_id).eq("client_id", client_id)
             .in_("id", switched_off[at:at + _CHUNK]).execute())
        if switched_off:
            chart_group_service.put_accounts_in(db, firm_id=firm_id, client_id=client_id, account_ids=switched_off, group_id=None, user_id=user_id)
        for at in range(0, len(going), _CHUNK):
            own.table("chart_of_accounts").delete().eq("firm_id", firm_id).eq("client_id", client_id).in_("id", going[at:at + _CHUNK]).execute()
        chart_group_service.take_back_empty_tally_groups(db, firm_id=firm_id, client_id=client_id)
    except Exception as refused:
        # The balances are off the ledger and the accounts are still on the chart: running the rollback again finishes it.
        capture_posting_failure(refused, operation="tally_ledgers.undo", firm_id=firm_id, client_id=client_id)
        raise
    return undone, kept
