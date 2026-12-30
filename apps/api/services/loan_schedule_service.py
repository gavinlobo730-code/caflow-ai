"""A loan's instalments: kept, offered to the bank line that paid them, and read at a year end (POST-B-240). `domain/loans/schedule` holds the arithmetic.

WHO WINS. The lender's own schedule is kept over a worked-out one: once it is uploaded, working one out is refused until it is removed. A newer upload replaces what has
not been paid; an instalment whose bank line is in the books stays as it was posted (migration 984's function, one transaction).

PAID IS ASKED OF THE LINE. An instalment is paid where the line it names is in the books now. So a line taken back out leaves its instalment open, with nothing to remember.

IT POSTS NOTHING. The bank queue posts, through the one path a split line takes; this offers the split and afterwards ties the instalment to the line. The tie is made by
what the line SAYS (its two parts are the instalment's), so a line the CA split by hand the same way is tied too, and one they split differently is not.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any, Mapping, Optional, Sequence

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_date_of, ist_today
from core.observability import capture_soft_failure
from domain.banking.entry import CHALLAN_WINDOW_DAYS
from domain.day_text import day_text
from domain.loans import schedule as S
from domain.money_sentence import rupee_text
from services.bank_draft_staleness import mark_stale

LENDERS_OWN, WORKED_OUT = "lenders_own", "worked_out"
SOURCE_WORDS = {LENDERS_OWN: "The lender's own schedule", WORKED_OUT: "Worked out here"}
LOAN_NOT_FOUND = "Loan not found."
#: What a worked-out schedule does not know, shown beside it.
WORKED_OUT_NOTE = ("Worked out from the balance, the rate and the instalment. It does not know a broken first period, a rate that changed, an early payment or a lender that counts "
                   "days. Upload the lender's own schedule where you have it; it replaces this one.")
#: Schedule III, Division I, note FA/F (borrowings), as stored in docs/compliance/sources/companies-act.
CURRENT_MATURITIES = ("Schedule III asks a company to show the current maturities of its long-term borrowings separately. The part due within twelve months is that figure; move it with "
                      "a year-end adjustment if the ledger holds the whole loan in one place.")
NOT_YET_DUE = "Interest run since the last instalment is a cost of this year that no instalment has carried yet. It is counted by days out of the next instalment's interest."


def loan_of_the_firm(db, firm_id: str, loan_id: str) -> dict:
    rows = (privileged_for(db).table("loans").select("id, client_id, lender_name, loan_type, principal_paise, outstanding_paise, interest_rate_percent, emi_paise, status, disbursement_date")
            .eq("id", loan_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail=LOAN_NOT_FOUND)
    return rows[0]


def _schedules(db, firm_id: str, client_id: str) -> list[dict]:
    return fetch_all(lambda: privileged_for(db).table("loan_schedules").select(
        "id, loan_id, source, principal_account_id, interest_account_id, lender_is_a_bank, annual_rate_bps, file_name, made_by, made_at")
        .eq("firm_id", firm_id).eq("client_id", client_id), label="loan_schedules")


def _instalments(db, firm_id: str, client_id: str, loan_ids: Sequence[str]) -> list[dict]:
    rows = fetch_all_in(lambda: privileged_for(db).table("loan_instalments").select(
        "id, loan_id, instalment_no, due_on, instalment_paise, principal_paise, interest_paise, balance_paise, bank_transaction_id")
        .eq("firm_id", firm_id).eq("client_id", client_id), "loan_id", list(loan_ids), label="loan_instalments")
    return sorted(rows, key=lambda r: (str(r["loan_id"]), int(r["instalment_no"])))


def _paid_on(db, firm_id: str, client_id: str, rows: Sequence[Mapping]) -> dict[str, str]:
    """{bank line: its date} for the lines these instalments name that are in the books now."""
    ids = sorted({str(r["bank_transaction_id"]) for r in rows if r.get("bank_transaction_id")})
    if not ids:
        return {}
    found = fetch_all_in(lambda: privileged_for(db).table("bank_transactions").select("id, transaction_date").eq("firm_id", firm_id).eq("client_id", client_id)
                         .eq("match_status", "posted"), "id", ids, label="loan_instalment_lines")
    return {str(r["id"]): str(r["transaction_date"])[:10] for r in found}


def _as_instalment(r: Mapping) -> S.Instalment:
    return S.Instalment(int(r["instalment_no"]), date.fromisoformat(str(r["due_on"])[:10]), int(r["instalment_paise"]), int(r["principal_paise"]), int(r["interest_paise"]),
                        int(r["balance_paise"]))


# ── keeping one ─────────────────────────────────────────────────────────────

def _ledgers(db, firm_id: str, client_id: str, principal_id: str, interest_id: str) -> None:
    """The loan's own ledger is a liability of the client's and the interest goes to an expense."""
    rows = {str(r["id"]): r for r in (db.table("chart_of_accounts").select("id, client_id, account_name, account_type, is_active").eq("firm_id", firm_id)
                                      .in_("id", [principal_id, interest_id]).execute().data or [])}
    for account_id, kind, words in ((principal_id, "Liability", "the loan"), (interest_id, "Expense", "the interest")):
        a = rows.get(account_id)
        if not a or a.get("client_id") not in (None, client_id):
            raise HTTPException(status_code=422, detail=f"Choose a ledger of this client's for {words}.")
        if a.get("is_active") is False:
            raise HTTPException(status_code=422, detail=f"{a['account_name']} is archived, so {words} cannot go to it.")
        if a.get("account_type") != kind:
            raise HTTPException(status_code=422, detail=f"{a['account_name']} is not {'a liability' if kind == 'Liability' else 'an expense'} ledger. Choose one for {words}.")


def _as_read(rows: Sequence[Mapping]) -> list[S.Instalment]:
    """The lender's rows, numbered as the file numbers them where it does so throughout, else in order."""
    numbers = [r.get("instalment_no") for r in rows]
    theirs = all(n is not None for n in numbers) and all(b > a for a, b in zip(numbers, numbers[1:], strict=False))
    return [S.Instalment(int(r["instalment_no"]) if theirs else i, r["due_on"], int(r["instalment_paise"]), int(r["principal_paise"]), int(r["interest_paise"]),
                         int(r["balance_paise"])) for i, r in enumerate(rows, start=1)]


def _made(fields: Mapping) -> list[S.Instalment]:
    if fields["source"] == LENDERS_OWN:
        rows = _as_read(fields.get("rows") or [])
        wrong = S.problems(rows)
        if wrong:
            raise HTTPException(status_code=422, detail="The schedule does not add up. " + " ".join(wrong))
        return rows
    try:
        return S.work_out(principal_paise=int(fields["balance_paise"] or 0), annual_rate_bps=int(fields["annual_rate_bps"] or 0), first_due_on=fields["first_due_on"],
                          instalment_paise=fields.get("instalment_paise"), months=fields.get("months"))
    except S.ScheduleRefused as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


def _after_what_is_paid(new: list[S.Instalment], paid: list[S.Instalment]) -> tuple[list[S.Instalment], list[str]]:
    """The instalments to keep beside the ones in the books: those of every other month, numbered on from the last where the new schedule's own numbers would clash. And
    what the new schedule says differently about one that is in the books."""
    month = lambda n: (n.due_on.year, n.due_on.month)  # noqa: E731
    was = {month(p): p for p in paid}
    left, differs = [], []
    for n in new:
        p = was.get(month(n))
        if p is None:
            left.append(n)
        elif (n.principal_paise, n.interest_paise) != (p.principal_paise, p.interest_paise):
            differs.append(f"The instalment due {day_text(p.due_on)} is in the books as {rupee_text(p.principal_paise)} of the loan and {rupee_text(p.interest_paise)} of interest, and "
                           f"the new schedule has {rupee_text(n.principal_paise)} and {rupee_text(n.interest_paise)}. The books were not changed.")
    taken = {p.no for p in paid}
    if any(n.no in taken for n in left):
        left = [replace(n, no=max(taken) + i) for i, n in enumerate(left, start=1)]
    return left, differs


def save(db, firm_id: str, loan: Mapping, fields: Mapping[str, Any], *, actor_id: Optional[str]) -> dict:
    client_id, loan_id = str(loan["client_id"]), str(loan["id"])
    held = next((s for s in _schedules(db, firm_id, client_id) if str(s["loan_id"]) == loan_id), None)
    if held and held["source"] == LENDERS_OWN and fields["source"] == WORKED_OUT:
        raise HTTPException(status_code=409, detail="This loan has the lender's own schedule. Upload a newer one, or remove it before working one out.")
    _ledgers(db, firm_id, client_id, str(fields["principal_account_id"]), str(fields["interest_account_id"]))
    new = _made(fields)
    rows = _instalments(db, firm_id, client_id, [loan_id]) if held else []
    in_the_books = _paid_on(db, firm_id, client_id, rows)
    left, differs = _after_what_is_paid(new, [_as_instalment(r) for r in rows if str(r.get("bank_transaction_id")) in in_the_books])
    privileged_for(db).rpc("replace_loan_schedule", {
        "p_firm_id": firm_id, "p_client_id": client_id, "p_loan_id": loan_id,
        "p_schedule": {"source": fields["source"], "principal_account_id": str(fields["principal_account_id"]), "interest_account_id": str(fields["interest_account_id"]),
                       "lender_is_a_bank": fields.get("lender_is_a_bank"), "annual_rate_bps": fields.get("annual_rate_bps") if fields["source"] == WORKED_OUT else None,
                       "file_name": fields.get("file_name") if fields["source"] == LENDERS_OWN else None, "made_by": actor_id},
        "p_instalments": [{"instalment_no": n.no, "due_on": n.due_on.isoformat(), "instalment_paise": n.instalment_paise, "principal_paise": n.principal_paise,
                           "interest_paise": n.interest_paise, "balance_paise": n.balance_paise} for n in left],
    }).execute()
    mark_stale(db, firm_id, client_id)
    return {**view(db, firm_id, loan), "said": differs}


def remove(db, firm_id: str, loan: Mapping) -> None:
    client_id, loan_id = str(loan["client_id"]), str(loan["id"])
    rows = _instalments(db, firm_id, client_id, [loan_id])
    n = len(_paid_on(db, firm_id, client_id, rows))
    if n:
        raise HTTPException(status_code=409, detail=(f"{'1 instalment is' if n == 1 else f'{n} instalments are'} in the books from this schedule. Undo "
                                                    f"{'its bank line' if n == 1 else 'their bank lines'} first, or upload a newer schedule, which keeps what was paid."))
    privileged_for(db).table("loan_schedules").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("loan_id", loan_id).execute()
    mark_stale(db, firm_id, client_id)


# ── reading one ─────────────────────────────────────────────────────────────

def _names(db, firm_id: str, ids: Sequence[str]) -> dict[str, str]:
    rows = db.table("chart_of_accounts").select("id, account_name").eq("firm_id", firm_id).in_("id", sorted(set(ids))).execute().data if ids else []
    return {str(r["id"]): r["account_name"] for r in rows or []}


def ledger_choices(db, firm_id: str, client_id: str) -> dict[str, list[dict]]:
    """The ledgers a loan may sit on and the ones its interest may go to: active liabilities and expenses of this client's chart, less the control accounts the product
    fills itself (their balance is what each customer, supplier or authority is owed, and a loan inside one would be read as that)."""
    rows = fetch_all(lambda: db.table("chart_of_accounts").select("id, client_id, account_code, account_name, account_type, is_active, system_account_key").eq("firm_id", firm_id)
                     .in_("account_type", ["Liability", "Expense"]), label="loan_ledger_choices")
    ours = sorted((r for r in rows if r.get("client_id") in (None, client_id) and r.get("is_active") is not False and not r.get("system_account_key")),
                  key=lambda r: (str(r["account_name"]), str(r["id"])))
    said = [(r["account_type"], {"id": r["id"], "account_code": r.get("account_code"), "account_name": r["account_name"]}) for r in ours]
    return {"loan": [a for t, a in said if t == "Liability"], "interest": [a for t, a in said if t == "Expense"]}


def view(db, firm_id: str, loan: Mapping) -> dict:
    """The loan's schedule as a screen shows it, or `schedule: None`."""
    client_id, loan_id = str(loan["client_id"]), str(loan["id"])
    held = next((s for s in _schedules(db, firm_id, client_id) if str(s["loan_id"]) == loan_id), None)
    if held is None:
        return {"id": loan_id, "client_id": client_id, "schedule": None, "instalments": [], "said": []}
    rows = _instalments(db, firm_id, client_id, [loan_id])
    paid = _paid_on(db, firm_id, client_id, rows)
    names = _names(db, firm_id, [str(held["principal_account_id"]), str(held["interest_account_id"])])
    return {
        "id": loan_id, "client_id": client_id,
        "schedule": {"source": held["source"], "source_words": SOURCE_WORDS[held["source"]], "note": WORKED_OUT_NOTE if held["source"] == WORKED_OUT else None,
                     "principal_account_id": held["principal_account_id"], "principal_account_name": names.get(str(held["principal_account_id"])),
                     "interest_account_id": held["interest_account_id"], "interest_account_name": names.get(str(held["interest_account_id"])),
                     "lender_is_a_bank": held["lender_is_a_bank"], "annual_rate_bps": held["annual_rate_bps"], "file_name": held["file_name"],
                     "made_on": made.isoformat() if (made := ist_date_of(held.get("made_at"))) else None},
        "instalments": [{"id": r["id"], "instalment_no": r["instalment_no"], "due_on": str(r["due_on"])[:10], "instalment_paise": r["instalment_paise"],
                         "principal_paise": r["principal_paise"], "interest_paise": r["interest_paise"], "balance_paise": r["balance_paise"],
                         "paid_on": paid.get(str(r.get("bank_transaction_id") or ""))} for r in rows],
        "said": [],
    }


def owed_today(db, firm_id: str, loan_ids: Sequence[str], today: Optional[date] = None) -> dict[str, int]:
    """{loan: what its schedule says is owed today}. Only the instalments of the two months around today are read, so a long register costs a short read; a loan with none
    of them there is left out."""
    if not loan_ids:
        return {}
    today = today or ist_today()
    rows = fetch_all_in(lambda: privileged_for(db).table("loan_instalments").select("id, loan_id, due_on, principal_paise, balance_paise").eq("firm_id", firm_id)
                        .gte("due_on", (today - timedelta(days=31)).isoformat()).lte("due_on", (today + timedelta(days=31)).isoformat()),
                        "loan_id", list(loan_ids), label="loan_instalments_around_today")
    out: dict[str, int] = {}
    for r in sorted(rows, key=lambda x: str(x["due_on"])):
        due, loan = str(r["due_on"])[:10] <= today.isoformat(), str(r["loan_id"])
        if due:
            out[loan] = int(r["balance_paise"])
        elif loan not in out:
            out[loan] = int(r["balance_paise"]) + int(r["principal_paise"])
    return out


# ── the bank line ───────────────────────────────────────────────────────────

def open_instalments(db, firm_id: str, client_id: str, lines: Sequence[Mapping]) -> list[dict]:
    """The instalments not in the books that are due around the debits in `lines`, each with its loan's name and its two ledgers. Read once a chunk; a client with no
    schedule costs one small read. A read that fails is reported and offers nothing: the line still needs the CA as it did before."""
    days = [str(t.get("transaction_date"))[:10] for t in lines if int(t.get("debit_paise") or 0) > 0 and int(t.get("credit_paise") or 0) == 0 and t.get("transaction_date")]
    if not days:
        return []
    try:
        held = {str(s["loan_id"]): s for s in _schedules(db, firm_id, client_id)}
        if not held:
            return []
        first = date.fromisoformat(min(days)) - timedelta(days=CHALLAN_WINDOW_DAYS)
        last = date.fromisoformat(max(days)) + timedelta(days=CHALLAN_WINDOW_DAYS)
        rows = fetch_all(lambda: privileged_for(db).table("loan_instalments").select(
            "id, loan_id, instalment_no, due_on, instalment_paise, principal_paise, interest_paise, balance_paise, bank_transaction_id")
            .eq("firm_id", firm_id).eq("client_id", client_id).gte("due_on", first.isoformat()).lte("due_on", last.isoformat()), label="loan_instalments_due")
        paid = _paid_on(db, firm_id, client_id, rows)
        lenders = {str(r["id"]): r["lender_name"] for r in fetch_all_in(
            lambda: privileged_for(db).table("loans").select("id, lender_name").eq("firm_id", firm_id).eq("client_id", client_id), "id", sorted(held), label="loan_lenders")}
        names = _names(db, firm_id, [str(s[k]) for s in held.values() for k in ("principal_account_id", "interest_account_id")])
        return [{"id": r["id"], "loan_id": r["loan_id"], "instalment_no": r["instalment_no"], "due_on": date.fromisoformat(str(r["due_on"])[:10]),
                 "instalment_paise": r["instalment_paise"], "principal_paise": r["principal_paise"], "interest_paise": r["interest_paise"],
                 "lender_name": lenders.get(str(r["loan_id"]), "the lender"), "lender_is_a_bank": s["lender_is_a_bank"],
                 "principal_account_id": s["principal_account_id"], "principal_account_name": names.get(str(s["principal_account_id"]), "the loan's ledger"),
                 "interest_account_id": s["interest_account_id"], "interest_account_name": names.get(str(s["interest_account_id"]), "the interest ledger")}
                for r in rows if str(r.get("bank_transaction_id") or "") not in paid for s in [held[str(r["loan_id"])]]]
    except Exception as e:
        capture_soft_failure(e, operation="loan_schedule.open_instalments", firm_id=firm_id, client_id=client_id)
        return []


def parts_of(db, firm_id: str, client_id: str, instalment_id: Optional[str]) -> list[dict]:
    """The split an instalment puts on its line: what repays the loan, then the interest. Asked again when the line is passed, because the schedule may have changed since
    it was offered."""
    rows = (privileged_for(db).table("loan_instalments").select("id, loan_id, instalment_no, principal_paise, interest_paise").eq("id", instalment_id or "")
            .eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or [] if instalment_id else []
    held = next((s for s in _schedules(db, firm_id, client_id) if rows and s["loan_id"] == rows[0]["loan_id"]), None)
    if not rows or held is None:
        raise HTTPException(status_code=422, detail="The loan's schedule has changed since this was proposed. Refresh the proposals and look at the line again.")
    r = rows[0]
    return [p for p in ({"account_id": held["principal_account_id"], "amount_paise": int(r["principal_paise"]), "narration": f"Loan instalment {r['instalment_no']}, principal"},
                        {"account_id": held["interest_account_id"], "amount_paise": int(r["interest_paise"]), "narration": f"Loan instalment {r['instalment_no']}, interest"})
            if p["amount_paise"] > 0]


def tie_a_passed_line(db, firm_id: str, client_id: str, line: Mapping) -> None:
    """A line that has just been passed is tied to the instalment whose split it carries. Nothing is said where there is none; a failure is reported and undoes nothing."""
    try:
        parts = {str(p["account_id"]): int(p["amount_paise"]) for p in (
            privileged_for(db).table("bank_transaction_splits").select("account_id, amount_paise").eq("firm_id", firm_id).eq("bank_transaction_id", line["id"]).execute().data or [])}
        if not parts and line.get("account_id"):
            parts = {str(line["account_id"]): int(line.get("debit_paise") or 0)}
        for i in open_instalments(db, firm_id, client_id, [line]) if parts else []:
            its = {str(i[a]): int(i[p]) for a, p in (("principal_account_id", "principal_paise"), ("interest_account_id", "interest_paise")) if int(i[p]) > 0}
            on = date.fromisoformat(str(line["transaction_date"])[:10])
            if its == parts and abs((on - i["due_on"]).days) <= CHALLAN_WINDOW_DAYS:
                (privileged_for(db).table("loan_instalments").update({"bank_transaction_id": line["id"]}).eq("id", i["id"]).eq("firm_id", firm_id)
                 .eq("client_id", client_id).execute())
                return
    except Exception as e:
        capture_soft_failure(e, operation="loan_schedule.tie", firm_id=firm_id, transaction_id=str(line.get("id")))


def untie_an_undone_line(db, firm_id: str, client_id: str, line_id: str) -> None:
    """A line taken back out of the books pays nothing, and may be coded to something else next."""
    try:
        (privileged_for(db).table("loan_instalments").update({"bank_transaction_id": None}).eq("bank_transaction_id", line_id).eq("firm_id", firm_id)
         .eq("client_id", client_id).execute())
    except Exception as e:
        capture_soft_failure(e, operation="loan_schedule.untie", firm_id=firm_id, transaction_id=line_id)


# ── the year end ────────────────────────────────────────────────────────────

def _in_the_books(db, firm_id: str, client_id: str, account_ids: Sequence[str], year_end: date) -> dict[str, int]:
    """What each ledger owes at the year end, from the monthly balances the database keeps."""
    rows = fetch_all_in(lambda: db.table("account_period_balances").select("id, account_id, debit_paise, credit_paise").eq("firm_id", firm_id).eq("client_id", client_id)
                        .lte("period_month", year_end.isoformat()), "account_id", list(account_ids), label="loan_ledgers_at_year_end")
    out = dict.fromkeys(account_ids, 0)
    for r in rows:
        out[str(r["account_id"])] += int(r["credit_paise"] or 0) - int(r["debit_paise"] or 0)
    return out


def at_the_year_end(db, firm_id: str, client_id: str, financial_year: str) -> dict:
    """What each loan's schedule says at the end of the year, the ledgers beside them, and the loans with none."""
    start, end = (date.fromisoformat(d) for d in fy_bounds(financial_year))
    loans = fetch_all(lambda: privileged_for(db).table("loans").select("id, lender_name, status, disbursement_date").eq("firm_id", firm_id).eq("client_id", client_id), label="loans_at_year_end")
    held = {str(s["loan_id"]): s for s in _schedules(db, firm_id, client_id)}
    by_loan: dict[str, list[S.Instalment]] = {}
    for r in _instalments(db, firm_id, client_id, sorted(held)) if held else []:
        by_loan.setdefault(str(r["loan_id"]), []).append(_as_instalment(r))
    rows: list[dict] = []
    without: list = []
    owed_by_ledger: dict = {}
    for loan in sorted(loans, key=lambda x: (x["lender_name"], str(x["id"]))):
        loan_id = str(loan["id"])
        if str(loan.get("disbursement_date") or "")[:10] > end.isoformat():
            continue
        if loan_id not in held:
            if loan["status"] != "closed":
                without.append(loan["lender_name"])
            continue
        said = S.at_year_end(by_loan.get(loan_id, []), start, end)
        if said is None:
            continue
        ledger = str(held[loan_id]["principal_account_id"])
        owed_by_ledger.setdefault(ledger, []).append((loan["lender_name"], said.balance_paise))
        rows.append({"loan_id": loan_id, "lender_name": loan["lender_name"], "source_words": SOURCE_WORDS[held[loan_id]["source"]], "balance_paise": said.balance_paise,
                     "due_within_twelve_months_paise": said.due_within_twelve_months_paise, "due_later_paise": said.due_later_paise,
                     "interest_in_the_year_paise": said.interest_in_the_year_paise, "principal_in_the_year_paise": said.principal_in_the_year_paise,
                     "interest_not_yet_due_paise": said.interest_not_yet_due_paise, "interest_not_yet_due_days": said.interest_not_yet_due_days})
    books, names = _in_the_books(db, firm_id, client_id, sorted(owed_by_ledger), end) if owed_by_ledger else {}, _names(db, firm_id, sorted(owed_by_ledger))
    ledgers = [{"account_id": a, "account_name": names.get(a, "The loan's ledger"), "lenders": [n for n, _b in who], "schedules_paise": sum(b for _n, b in who),
                "books_paise": books[a], "difference_paise": books[a] - sum(b for _n, b in who)} for a, who in owed_by_ledger.items()]
    notes = ([CURRENT_MATURITIES] if any(r["due_within_twelve_months_paise"] and r["due_later_paise"] for r in rows) else []) + (
        [NOT_YET_DUE] if any(r["interest_not_yet_due_paise"] for r in rows) else [])
    return {"financial_year": financial_year, "as_at": end.isoformat(), "loans": rows, "ledgers": sorted(ledgers, key=lambda x: x["account_name"]), "without_a_schedule": without, "notes": notes}
