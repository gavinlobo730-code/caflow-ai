"""
Accounting router — Chart of Accounts, Journal Entries, Ledger, Trial Balance, P&L, Balance Sheet.
"""
import os
import logging
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Annotated, Literal, Optional
from datetime import datetime, timezone
from models.answers import answers
from models.statement_answers import BalanceSheet, CashFlow, JournalEntryDetail, JournalQueue, LedgerAccount, ProfitLoss, TrialBalance
from models.common import api_response
from models.accounting import AccountIn, AccountType, AccountUpdateIn, JournalEntryIn, JournalEntryUpdateIn, JournalReversalIn, LedgerUseIn
from domain.accounting import journal_source as JS
from domain.accounting.voucher_numbers import cited_as
from domain.accounting_service import accounting_service
from domain.reporting import ReportingService
from domain.reporting.cash_flow import HOW_THE_CASH_IS_SORTED
from domain.reporting.cash_book import (
    explain_negative, first_negative_day, is_cash_account,
)
from services.journal_posting_service import journal_posting_service
from services import journal_approval_rule, journal_party_service
from core.exceptions import (NotFoundError, ValidationError, log_door_failure, postgres_message,
                             document_failure_detail)
from core.observability import capture_posting_failure, capture_soft_failure
from core.permissions import rbac
from core.auth import require_a_fresh_authenticator_code
from core.validators import real_day_problem
from middleware.rate_limit import ai_limit
# filter_by_client is not called by anything below any more (its one call site
# was the retired GET /journal list route, apex-sales-purchases-01) but stays
# imported: tests/test_accounting_client_scope.py's shared `deny` fixture
# monkeypatches `acct.filter_by_client` for the whole file, and
# monkeypatch.setattr raises if the attribute is not already there.
from core.authz import assert_client_access, can_access_client, filter_by_client, effective_client_ids  # noqa: F401  (tests/conftest monkeypatches acct.filter_by_client)
from services.audit_service import log_event
from services.timeline_service import timeline_service
from services.period_validation_service import period_validation_service
from services import ageing_schedule_service, control_ledger_service, ratio_analysis_service, budget_service
from models.equity_shares import EquitySharesIn
from models.fy import FYLabel, OptionalFYLabel
from core.ist_clock import ist_fy_label
from core import db_provider
from core.query_day import query_day
from models.iso_date import OptionalIsoDate
from services import idempotency  # POST-B-279: a save sent again with the same key makes no second document


def _reporting_service(current_user: Optional[dict] = None) -> ReportingService:
    """
    Trial Balance / P&L / Balance Sheet engine. Reads the production ledger via
    Supabase when configured (firm- and client-scoped), else the in-memory seed
    for dev/demo. Cash and accrual are computed by one code path over one source
    — IT Act §145; cash basis is management reporting only (GST stays invoice-based).

    THE CALLER'S SCOPE IS BUILT INTO THE SOURCE (ACC-17). Every reporting
    endpoint below treats `client_id=None` as "all clients", and for a Partner
    that is right — `_FIRMWIDE_ROLES` is `{Role.PARTNER}`. For an Executive or a
    Manager it was not: omitting `client_id` returned the consolidated books of
    every client in the practice, and the Schedule III screen offers exactly
    that as an "All Clients" option. Passing `effective_client_ids` here makes
    "all clients" mean "all clients this caller may read", which is what
    /journals and /ledger-span already do — the inconsistency was inside one
    router.

    `current_user` is optional only so a non-request caller (a job, a service)
    can build an unscoped engine deliberately; every route below passes it.
    """
    from services.reporting_engine import scoped_reporting_service
    return scoped_reporting_service(current_user)



router = APIRouter(prefix="/api/accounting", tags=["accounting"])
_logger = logging.getLogger("caflow.accounting")


@router.get("/accounts")
def list_accounts(
    client_id: Optional[str] = Query(None, description="A client's chart, plus the firm-level accounts it shares"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The caller's own chart of accounts.

    THIS USED TO SERVE DEMO DATA TO EVERY FIRM AND CLIENT. It called
    accounting_service.list_accounts(), which returns the module-level
    MOCK_ACCOUNTS list — no firm_id, no client_id, no database. Driving a full
    year through the API found it returning 22 accounts for a client whose
    chart_of_accounts table held zero rows. Nothing in the frontend calls it
    (the screens read chart_of_accounts directly through PostgREST), so what it
    cost was an endpoint that lied rather than a screen that did — but an
    endpoint that lies is worth less than no endpoint.

    The client_id filter is `client_id = X OR client_id IS NULL`, transcribed
    from SupabaseLedgerSource._accounts, because chart_of_accounts.client_id
    NULL means a firm-level account every client shares (migration 057) and
    seed_firm_coa creates exactly those. Returning only the client's own rows
    would show an empty chart for every client of a normally-seeded firm — a
    different wrong answer from the one this replaces.

    Falls back to the in-memory seed only when there is no database at all,
    which is dev and demo, the same gate _reporting_service() uses.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    db = _prod_db()
    if db is None:
        return api_response(True, accounting_service.list_accounts())
    q = (db.table("chart_of_accounts")
         .select("id, account_code, account_name, account_type, account_subtype, "
                 "parent_id, client_id, is_active")
         .eq("firm_id", current_user["firm_id"]))
    if client_id:
        q = q.or_(f"client_id.eq.{client_id},client_id.is.null")
    return api_response(True, q.order("account_code").execute().data or [])


@router.get("/accounts/recent")
def recent_accounts(
    client_id: str = Query(..., description="CA client ID — required"),
    used_on: Literal["journal", "bill"] = Query(..., description="journal: a journal line's picker; bill: a bill line's"),
    limit: int = Query(8, ge=1, le=20),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The accounts this client used most recently on a manual journal or a bill line, newest first, for the top of
    the account picker (POST-A-155).

    Read off the client's own newest documents (`domain/account_recent`): ids only, each once. The picker reorders
    its list with them and pre-selects nothing.
    """
    assert_client_access(current_user, client_id)
    db = _prod_db()
    if db is None:
        return api_response(True, {"ids": [], "documents_read": 0, "window": 0})
    from domain.account_recent import read_recent_accounts
    try:
        return api_response(True, read_recent_accounts(db, used_on, current_user["firm_id"], client_id, limit))
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 — a failed read is said, never answered as "nothing used recently"
        _logger.error("recent_accounts: %s", e)
        raise HTTPException(status_code=500, detail="The recently used accounts could not be read.") from e


@router.post("/accounts")
def create_account(
    data: AccountIn,
    client_id: Optional[str] = Query(None, description="Omit for a firm-level account every client shares"),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Add an account to the caller's chart.

    Also used to write to MOCK_ACCOUNTS and report success, so an account
    "created" through the API existed only until the process restarted, and
    never for the firm that asked. It writes the real table now.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    # Asked before either store is written, so mock mode refuses what production refuses.
    if not (data.code or "").strip():
        raise HTTPException(
            status_code=422,
            detail="An account code is required — it is what the chart is ordered "
                   "and matched by, and UNIQUE (firm_id, client_id, account_code) "
                   "enforces it.")
    db = _prod_db()
    if db is None:
        # The mock store keys an account by the TABLE's column names and is handed the same fields the insert below writes; it was
        # handed the model's own (`code`, `name`) and answered every create with a KeyError, a 500 (found seeding the demo firm, PRE-A-004).
        try:
            return api_response(True, accounting_service.create_account({
                "account_code": data.code.strip(), "account_name": data.name,
                "account_type": data.account_type.value if hasattr(data.account_type, "value") else str(data.account_type),
                "account_subtype": (data.account_subtype or "").strip() or None, "parent_id": data.parent_id,
                "parent_group": (data.parent_group or "").strip() or None,
                "sub_group": (data.sub_group or "").strip() or None,
                "schedule_iii_mapping": (data.schedule_iii_mapping or "").strip() or None,
                "is_active": data.is_active,
                "client_id": client_id, "firm_id": current_user.get("firm_id")}))
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
    try:
        # Payload written INLINE with literal keys — see
        # services/ageing_schedule_service._write for why.
        res = db.table("chart_of_accounts").insert({
            "firm_id": current_user["firm_id"],
            "client_id": client_id,
            "account_code": data.code.strip(),
            "account_name": data.name,
            "account_type": data.account_type.value if hasattr(data.account_type, "value") else str(data.account_type),
            "parent_id": data.parent_id,
            # ACC-09: written for the first time here. Migration 057 added them
            # and only the CSV import ever set them, so every account created
            # through the API landed under "Ungrouped → General".
            "parent_group": (data.parent_group or "").strip() or None,
            "sub_group": (data.sub_group or "").strip() or None,
            # ACC-11: written for the first time here. Only the CSV importer
            # ever set it, so every account created through the product had
            # none — and since the year-end statements began deriving their
            # Schedule III line from the account, "none" means the coarse
            # fallback: a bank account presented as Other Current Assets.
            "account_subtype": (data.account_subtype or "").strip() or None,
            # And the explicit override, which ACC-10 made correctable but not
            # settable — so a CA who knew where the account belonged had to
            # save it wrong first.
            "schedule_iii_mapping": (data.schedule_iii_mapping or "").strip() or None,
            "is_active": data.is_active,
        }).execute()
    except Exception as e:                                      # noqa: BLE001
        log_door_failure(_logger, e, "create_account failed for firm %s", current_user.get("firm_id"))
        raise HTTPException(status_code=422,
                            detail=document_failure_detail(e, action="create the account")) from e
    if not res.data:
        raise HTTPException(status_code=502, detail="The account was not written.")
    return api_response(True, res.data[0])


#: Fields AccountUpdateIn accepts that chart_of_accounts has no column for.
#: `description` is the whole set today; accepting one and silently dropping it
#: is the lie this endpoint was fixed for, so it is refused rather than ignored.
class AccountImportRow(BaseModel):
    """One account of an imported chart: the columns the import screen reads from the file (POST-A-619)."""
    account_code: str
    account_name: str
    # The database's own five words. This said "asset" and "income": the screen sends "Asset" and "Revenue", so every import was refused.
    account_type: AccountType
    account_subtype: Optional[str] = None
    parent_group: Optional[str] = None
    sub_group: Optional[str] = None
    tax_category: Optional[str] = None
    schedule_iii_mapping: Optional[str] = None


class AccountImportIn(BaseModel):
    accounts: list[AccountImportRow] = Field(..., min_length=1, max_length=2000)


def _clean(v: Optional[str]) -> Optional[str]:
    return (v or "").strip() or None


def _firm_chart_codes(db, firm_id: str) -> set[str]:
    """Every code in the firm's SHARED chart (the accounts no client owns), read in pages: the import's duplicate check, so a
    code past PostgREST's cut must still be seen."""
    from core.db_paging import fetch_all
    held = fetch_all(lambda: db.table("chart_of_accounts").select("id, account_code")
                     .eq("firm_id", firm_id).is_("client_id", "null"),
                     label="the firm's shared chart", strict=True)
    return {(r.get("account_code") or "").strip().upper() for r in held}


def _insert_into_firm_chart(db, firm_id: str, rows: list[AccountImportRow]) -> None:
    """The new accounts, in ONE statement, as accounts of the firm's shared chart (no client)."""
    db.table("chart_of_accounts").insert([{
        "firm_id": firm_id,
        "client_id": None,
        "account_code": r.account_code.strip(),
        "account_name": r.account_name.strip(),
        "account_type": r.account_type.value,
        "account_subtype": _clean(r.account_subtype),
        "parent_group": _clean(r.parent_group),
        "sub_group": _clean(r.sub_group),
        "tax_category": _clean(r.tax_category),
        "schedule_iii_mapping": _clean(r.schedule_iii_mapping),
        "is_active": True,
    } for r in rows]).execute()


def _mock_firm_chart(firm_id: str, rows: list[AccountImportRow] | None = None) -> set[str]:
    """Mock mode: the codes of the firm's shared chart, after adding `rows` where the single create keeps them."""
    for r in rows or []:
        accounting_service.create_account({
            "account_code": r.account_code.strip(), "account_name": r.account_name.strip(),
            "account_type": r.account_type.value, "account_subtype": _clean(r.account_subtype),
            "parent_group": _clean(r.parent_group), "sub_group": _clean(r.sub_group),
            "schedule_iii_mapping": _clean(r.schedule_iii_mapping), "is_active": True,
            "client_id": None, "firm_id": firm_id})
    return {(a.get("account_code") or "").strip().upper() for a in accounting_service.list_accounts()
            if a.get("firm_id") in (None, firm_id) and not a.get("client_id")}


@router.post("/accounts/import")
def import_accounts(body: AccountImportIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Add an imported chart of accounts to the firm's SHARED chart, in one statement (POST-A-619, 12-12-2026, IST).

    The import screen used to read the chart and insert the new rows itself over PostgREST, so rbac() and the person's
    own grid never ran. The rules are the screen's, now the server's: a code the firm's shared chart already holds is
    skipped and counted, a code given twice in the file is refused before anything is written (the table's unique code
    would refuse the whole statement anyway, with no word of which code), and the new rows go in one statement, so a
    refusal adds nothing and the count is never "all but one". The request names no client: the shared chart is the firm's.
    """
    firm_id = current_user["firm_id"]
    seen: set[str] = set()
    twice: list[str] = []
    for row in body.accounts:
        code = row.account_code.strip()
        if not code:
            raise HTTPException(status_code=422, detail="Every account needs a code: it is what the chart is ordered and matched by.")
        if code.upper() in seen:
            twice.append(code)
        seen.add(code.upper())
    if twice:
        raise HTTPException(status_code=422, detail=(
            f"The file gives the same account code more than once ({', '.join(sorted(set(twice)))}). "
            "Each code may appear once; nothing was imported."))
    db = _prod_db()
    existing = _firm_chart_codes(db, firm_id) if db is not None else _mock_firm_chart(firm_id)
    new = [r for r in body.accounts if r.account_code.strip().upper() not in existing]
    skipped = len(body.accounts) - len(new)
    if new and db is None:
        try:
            _mock_firm_chart(firm_id, new)
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
    elif new:
        try:
            _insert_into_firm_chart(db, firm_id, new)
        except Exception as e:                                      # noqa: BLE001
            log_door_failure(_logger, e, "import_accounts failed for firm %s", firm_id)
            raise HTTPException(status_code=422,
                                detail=document_failure_detail(e, action="import the chart of accounts")) from e
    log_event(firm_id, "chart_of_accounts", firm_id, "import", actor_id=current_user.get("auth_user_id"),
              new_data={"inserted": len(new), "skipped": skipped, "codes": [r.account_code.strip() for r in new][:200]})
    return api_response(True, {"inserted": len(new), "attempted": len(new), "skipped": skipped})


_NO_COLUMN = frozenset({"description"})


def _assert_account_scope(current_user: dict, account_id: str) -> dict:
    """Resolve a Chart-of-Accounts row and check the caller may reach its client.

    chart_of_accounts.client_id is NULLABLE (migration 003: NULL = firm-level
    template) — can_access_client(user, None) is always True, so a firm-level
    account is never refused. ONE fixed message covers missing and hidden alike
    (year_end.py's `_assert_engagement_scope` shape), not the id-embedded
    NotFoundError text this endpoint used before.
    """
    try:
        account = accounting_service.get_account(account_id)
    except NotFoundError as _cause:
        raise HTTPException(status_code=404, detail="Account not found.") from _cause
    if not can_access_client(current_user, account.get("client_id")):
        raise HTTPException(status_code=404, detail="Account not found.")
    return account


@router.get("/emi")
def loan_emi(
    principal_paise: Annotated[int, Query(gt=0, le=10**15)],
    annual_rate_bps: Annotated[int, Query(ge=0, le=100_000)],
    months: Annotated[int, Query(gt=0, le=1200)],
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The loans screen's EMI calculator, worked here and not in the browser (POST-A-266).

    A guide, not a figure anything is built from: nothing stores it, and the screen says the loan agreement's
    instalment is the one to record. `domain/loans/emi.py` holds the arithmetic and says what it does not know.
    """
    from domain.loans.emi import emi_paise
    try:
        emi = emi_paise(principal_paise, annual_rate_bps, months)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return api_response(True, {
        "emi_paise": emi,
        "principal_paise": principal_paise,
        "annual_rate_bps": annual_rate_bps,
        "months": months,
        "basis": "Reducing balance, interest monthly at the annual rate over 12, rounded to the paisa once.",
    })


@router.get("/schedule-iii/captions")
def schedule_iii_captions(current_user: dict = Depends(rbac("accounting", "read"))):
    """The Schedule III captions a mapping may be set to, grouped by statement.

    THE SCREEN MUST NOT CARRY ITS OWN LIST, which is what this endpoint is for.

    Until 11-09-2026 apps/web/app/accounting/schedule-iii-mapping/page.tsx held
    a hardcoded SCHEDULE_III_SECTIONS array, and it had drifted from the engine
    in two directions at once. It offered five captions the classifier had never
    heard of — Capital Work in Progress, Goodwill & Intangibles, Long-term and
    Short-term Provisions, Deferred Tax Asset — so a CA could pick one and the
    statement would ignore it; and it spelled five others differently, which is
    how NINE of the fifty mapped accounts in production ended up discarded.

    A menu the engine cannot honour is worse than no menu: the CA believes the
    decision was recorded. So the list is served from the vocabulary that does
    the classifying, and there is no second copy to drift.

    A caption joins the list by being PRESENTED: the statement builders, the
    year-end lines, the ratios, the return's Part A and the PDF each learn it,
    and tests/test_one_schedule_iii_vocabulary.py fails one that is only a
    string here. Every caption Division I prints is on it since POST-A-595.
    """
    from domain.reporting.schedule_iii import (
        BALANCE_SHEET_CAPTIONS, PROFIT_LOSS_CAPTIONS, RESIDUAL_CAPTIONS,
        accepted_stored_spellings)
    return api_response(True, {
        "sections": [
            {"heading": "Balance Sheet", "items": list(BALANCE_SHEET_CAPTIONS)},
            {"heading": "Profit & Loss", "items": list(PROFIT_LOSS_CAPTIONS)},
        ],
        # So the screen can mark them: a balance on one of these is there
        # because nobody decided, not because somebody chose it.
        "residual": sorted(RESIDUAL_CAPTIONS),
        # Spellings a STORED mapping may still carry and the engine still reads (the older spellings, and the Fixed Assets
        # heading that resolves from the account's own subtype). The picker never offers them; a CSV import may carry them (an
        # export of an older chart does) and the database accepts them (migration 520), so the import screen checks against
        # the menu AND this list (POST-A-164).
        "also_accepted": sorted(set(accepted_stored_spellings()) - set(BALANCE_SHEET_CAPTIONS) - set(PROFIT_LOSS_CAPTIONS)),
    })


def _account_in_reach(db, account_id: str, current_user: dict) -> dict:
    """The account an edit is about, or 404 where it is another firm's or a client's this person cannot reach."""
    # Firm-scoped on the write itself: the service-role key bypasses RLS, so
    # this filter is the isolation (CLAUDE.md), and a foreign-firm account id
    # must not be readable OR writable through here.
    row = (db.table("chart_of_accounts")
           .select("id, client_id, account_type").eq("id", account_id)
           .eq("firm_id", current_user["firm_id"]).limit(1).execute().data)
    if not row:
        raise HTTPException(status_code=404, detail="Account not found.")
    if not can_access_client(current_user, row[0].get("client_id")):
        raise HTTPException(status_code=404, detail="Account not found.")
    return row[0]


@router.get("/ledger-uses")
def list_ledger_uses(current_user: dict = Depends(rbac("accounting", "read"))):
    """Each thing the product posts by itself, and the practice's ledger it finds for it: marked, found by its name, none, or two that could
    be it (POST-B-174). The practice's own chart only; a client's own ledgers are found beside it."""
    db = _prod_db()
    return api_response(True, control_ledger_service.uses(db, current_user["firm_id"]) if db is not None else [])


@router.put("/ledger-uses")
def say_what_a_ledger_is_for(data: LedgerUseIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Mark the ledger the product should post something to. Refused where the ledger it finds now holds entries, because those would stay
    behind (`control_ledger_service.say_what_it_is_for`)."""
    db = _prod_db()
    if db is None:
        raise HTTPException(status_code=422, detail="There is no chart of accounts to mark.")
    _account_in_reach(db, data.account_id, current_user)
    try:
        control_ledger_service.say_what_it_is_for(db, firm_id=current_user["firm_id"], account_id=data.account_id, key=data.key)
    except control_ledger_service.CannotBeThatLedger as why:
        raise HTTPException(status_code=422, detail=str(why)) from why
    return api_response(True, control_ledger_service.uses(db, current_user["firm_id"]))


@router.patch("/accounts/{account_id}")
def update_account(account_id: str, data: AccountUpdateIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Rename an account, recode it, or retire it.

    Wrote to MOCK_ACCOUNTS before, so the change was reported as saved and was
    not — for anyone, including the firm that asked."""
    db = _prod_db()
    if db is None:
        _assert_account_scope(current_user, account_id)
        try:
            return api_response(True, accounting_service.update_account(
                account_id, data.model_dump(exclude_none=True)))
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    fields = data.model_dump(exclude_none=True)
    if not fields:
        raise HTTPException(status_code=422, detail="Nothing to change.")
    account = _account_in_reach(db, account_id, current_user)

    # One literal-payload branch per field combination, so
    # tests/test_backend_columns_exist_pg.py can read every column name.
    update: dict = {}
    if "name" in fields:
        update["account_name"] = fields["name"]
    if "code" in fields:
        update["account_code"] = fields["code"]
    if "is_active" in fields:
        update["is_active"] = fields["is_active"]
    if "parent_id" in fields:
        if fields["parent_id"] == account_id:
            raise HTTPException(status_code=422,
                                detail="An account cannot be its own parent.")
        update["parent_id"] = fields["parent_id"]
    if "parent_group" in fields:
        update["parent_group"] = (fields["parent_group"] or "").strip() or None
    if "sub_group" in fields:
        update["sub_group"] = (fields["sub_group"] or "").strip() or None
    if "account_subtype" in fields:
        # ACC-11. Correctable as well as settable: every account created
        # before this existed carries no subtype and presents under the
        # coarse fallback until one is given.
        update["account_subtype"] = (fields["account_subtype"] or "").strip() or None
    if "schedule_iii_mapping" in fields:
        # ACC-10. The model has already refused anything that is not a Schedule
        # III caption, so what arrives here is either a caption or "" meaning
        # "clear it and go back to the subtype scan".
        update["schedule_iii_mapping"] = fields["schedule_iii_mapping"] or None
    if "ind_as_line" in fields:
        from services import ind_as_service
        update["ind_as_line"] = ind_as_service.chosen_line(fields["ind_as_line"], account.get("account_type"))
    if not update:
        # `description` has no column on chart_of_accounts — accepting it and
        # silently dropping it is the same lie this endpoint is being fixed for.
        # THE LIST IS BUILT FROM THE MODEL, not written out. It was a literal
        # sentence, and test_a_field_with_no_column_is_refused_rather_than_
        # dropped asserts the PROPERTY — that the refusal names everything the
        # endpoint can actually change — precisely so the message stays true.
        # It went stale the first time a field was added after that test
        # (account_subtype, ACC-11), which is the drift the test's own comment
        # predicted. Derived, it cannot.
        changeable = [f for f in AccountUpdateIn.model_fields if f not in _NO_COLUMN]
        raise HTTPException(
            status_code=422,
            detail=(f"Only {', '.join(changeable[:-1])} and {changeable[-1]} "
                    f"can be changed on an account."))
    try:
        res = (db.table("chart_of_accounts").update(update)
               .eq("id", account_id).eq("firm_id", current_user["firm_id"]).execute())
    except Exception as e:                                      # noqa: BLE001
        log_door_failure(_logger, e, "update_account failed for %s", account_id)
        raise HTTPException(status_code=422,
                            detail=document_failure_detail(e, action="update the account")) from e
    if not res.data:
        raise HTTPException(status_code=404, detail="Account not found.")
    return api_response(True, res.data[0])


# GET /journal (a date-windowed LIST across every entry) is RETIRED
# (apex-sales-purchases-01). It answered from `accounting_service.
# list_journal_entries`, which reads MOCK_JOURNAL_ENTRIES only and never the
# real database, in every deployment — so six document-view drawers'
# journal-drill-through (Sales Invoice, Purchase Bill, Debit Note, Purchase
# Credit Note, Sales Credit Note, Sales Debit Note) searched a result that was
# always empty and rendered "line detail unavailable here" for a posting that,
# read the right way (GET /journal/{entry_id} below), was right there. Those
# six now call that endpoint directly with the document's own
# `journal_entry_id` — no list, no date window, no search. Nothing else in
# `apps/web` called this route (the Journal tab reads `journal_entries`
# straight over PostgREST, and `lib/api/index.ts`'s own `accounting.journal()`
# helper had no caller either — deleted alongside this).
#
# The underlying domain function is NOT deleted: `services/intelligence_
# service.compute_journal_suggestions` (GET /api/intelligence/journal-
# suggestions) still calls `accounting_service.list_journal_entries` directly
# in Python, and removing it would break that endpoint outright. That endpoint
# carries the identical defect — it too never sees a posted database entry —
# but that is a separate, unfixed finding and out of scope here; fixing it
# needs its own date-windowed, DB-backed read and is not a one-line change.


@router.post("/journal")
def create_journal_entry(
    data: JournalEntryIn,
    current_user: dict = Depends(rbac("accounting", "write")),
    idempotency_key: Annotated[Optional[str], Header(alias=idempotency.HEADER)] = None,
):
    """The same save sent again with the same key returns the first answer and makes no second document (POST-B-279,
    `services/idempotency.run_once`); without a key it runs as before. The client's scope is asked before the key is claimed."""
    assert_client_access(current_user, data.client_id)
    return idempotency.run_once(idempotency.store(), key=idempotency_key, current_user=current_user, operation="manual_journal.create",
                                body=data.model_dump(), make=lambda: _create_journal_entry(data, current_user))


def _create_journal_entry(data: JournalEntryIn, current_user: dict):
    """Create a manual journal entry (draft or posted).

    Production posts through the SINGLE posting kernel (manual_journal_service →
    phase2_journal_service._create_journal) — the same engine every other workflow
    uses (no alternative posting path). Dev/demo (no SUPABASE_URL) keeps the
    in-memory engine so existing tests are unaffected.
    """
    assert_client_access(current_user, data.client_id)
    # One rule at both doors that put a manual journal on the books (POST-A-456): a new entry sent as posted asks what posting a saved
    # draft asks. A draft is saved by anyone who may write.
    if str(data.status or "").lower() == "posted":
        journal_approval_rule.assert_may_post(current_user)
    try:
        payload = data.model_dump()
        payload["firm_id"] = current_user["firm_id"]
        db = _prod_db()
        if db is None:
            entry = accounting_service.create_journal_entry(payload)  # dev/demo in-memory
        else:
            from services import named_row_ownership
            from services.manual_journal_service import manual_journal_service
            # A stored document named on the entry has to be this client's (POST-A-163).
            named_row_ownership.attachments_are_the_clients(db, current_user["firm_id"], data.client_id, data.attachments)
            # created_by FKs to public.users.id (internal id), not the Supabase auth id.
            entry = manual_journal_service.create(
                db, current_user["firm_id"], payload, actor_id=current_user.get("id")
            )
    except HTTPException:
        raise
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except Exception as exc:
        # Anything else is a server-side failure the CA cannot act on, and until
        # now it reached them as a bare 500 "Internal server error" with nothing
        # logged beyond the traceback. That is what made the 42501 permission
        # error behind task #270 cost a database-log dive to identify: the API
        # said nothing, and the one tool built to catch exactly this class of
        # failure was never called.
        #
        # capture_posting_failure tags the Sentry event with the document, so
        # the next one is traceable to the entry that caused it rather than to
        # a stack trace alone.
        capture_posting_failure(
            exc, operation="create_journal_entry",
            firm_id=current_user.get("firm_id"), client_id=data.client_id,
            reference_no=data.reference_no, entry_date=data.entry_date,
            status=data.status,
        )
        # MUST stay a non-2xx. lib/api/index.ts request() only throws on !res.ok,
        # so the 200 + {"success": false} shape used elsewhere in this codebase
        # would leave the journal editor reporting "Journal entry posted",
        # writing a timeline event and navigating away, having posted nothing.
        #
        # "was not written" is safe to assert: the kernel's insert goes through
        # post_journal_atomic, which is one transaction — it either wrote the
        # entry and every line, or nothing at all.
        raise HTTPException(
            status_code=500,
            detail="Could not post this journal entry — nothing was written to the "
                   "ledger. The failure has been logged for the team.",
        ) from exc

    # Audit deliberately sits OUTSIDE the block above. It is not part of the
    # posting transaction, and a failed audit write must never be reported to
    # the CA as a failed post: the entry is on the books by this point, and
    # telling them otherwise invites a retry of something that already happened.
    try:
        log_event(current_user["firm_id"], "journal_entry", entry.get("id", ""), "create",
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  new_data=entry)
    except Exception as exc:  # noqa: BLE001 — never fail a completed post on its audit
        capture_posting_failure(
            exc, operation="create_journal_entry.audit",
            firm_id=current_user.get("firm_id"), client_id=data.client_id,
            journal_entry_id=entry.get("id"),
        )
    return api_response(True, entry)


# Production Supabase client, or None in mock/dev (no SUPABASE_URL).
#
# Every caller (journal get/edit/discard/post/reverse, the journals queue)
# is already rbac()-gated, so this is the privileged path. get_supabase()
# is the RLS-enforced `authenticated` client under USE_USER_JWT, which has
# no write grant on journal_entries/journal_lines/audit_log at all — by
# design, so a direct PostgREST write can never bypass the posting kernel —
# so every edit/post/discard 500'd with "The server is not permitted to
# write this table." Same fix as routers/fixed_assets.py (PR #626).
_prod_db = db_provider.service_db_or_none


class OpeningBalancePostIn(BaseModel):
    client_id: str
    opening_date: OptionalIsoDate = None  # defaults to the client's FY start


@router.post("/opening-balances")
def post_opening_balances_endpoint(
    data: OpeningBalancePostIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Internal/backfill: (re)post a client's opening-balance journal from master
    records. Opening balances now post AUTOMATICALLY when a customer/vendor/bank
    opening balance is created or edited; this endpoint is retained only for
    one-off backfill of records entered before auto-posting existed. Idempotent;
    refuses to write into a locked financial year."""
    assert_client_access(current_user, data.client_id)
    from services.opening_balance_service import post_opening_balances
    try:
        result = post_opening_balances(
            firm_id=current_user["firm_id"],
            client_id=data.client_id,
            opening_date=data.opening_date,
            # created_by FKs to public.users.id (internal), not the Supabase auth id.
            created_by=current_user.get("id"),
        )
        if result.get("posted") and result.get("journal_entry_id"):
            log_event(
                current_user["firm_id"], "journal_entry", result["journal_entry_id"],
                "opening_balance_post", actor_id=current_user.get("auth_user_id"),
                actor_email=current_user.get("email"), new_data=result,
            )
        return api_response(True, result)
    except HTTPException:
        raise
    except ValueError as e:
        # e.g. required COA account missing
        raise HTTPException(status_code=422, detail=str(e)) from e


class TrialBalanceRowIn(BaseModel):
    account_name: str
    account_type: str
    debit_paise: int
    credit_paise: int
    account_code: Optional[str] = None


class TrialBalanceImportIn(BaseModel):
    client_id: str
    rows: list[TrialBalanceRowIn]
    opening_date: OptionalIsoDate = None   # defaults to the client's FY start
    preview: bool = False                # validate only; post nothing


def _tb_rows(data: "TrialBalanceImportIn"):
    from domain.accounting.trial_balance import TrialBalanceRow
    return [TrialBalanceRow(account_name=r.account_name, account_type=r.account_type,
                            debit_paise=r.debit_paise, credit_paise=r.credit_paise,
                            account_code=r.account_code) for r in data.rows]


@router.post("/trial-balance/import")
def import_trial_balance_endpoint(
    data: TrialBalanceImportIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Bring an imported trial balance into the client's ledger as ONE balanced
    opening journal entry.

    A trial balance only means anything once it is in the General Ledger — the
    reporting engine reads journals, not account-master fields. Refuses an
    unbalanced trial balance rather than posting lopsided lines, and refuses to
    write into a locked financial year. Idempotent: re-importing an unchanged
    trial balance posts nothing.

    preview=true validates and returns the totals without touching the database,
    so the wizard can show what is wrong before anything is committed."""
    assert_client_access(current_user, data.client_id)
    from domain.accounting.trial_balance import TrialBalanceError
    from services.trial_balance_import_service import (
        import_trial_balance, preview_trial_balance,
    )
    try:
        if data.preview:
            return api_response(True, preview_trial_balance(_tb_rows(data)))
        result = import_trial_balance(
            firm_id=current_user["firm_id"],
            client_id=data.client_id,
            rows=_tb_rows(data),
            opening_date=data.opening_date,
            # created_by FKs to public.users.id (internal), not the Supabase auth id.
            created_by=current_user.get("id"),
        )
        if result.get("posted") and result.get("journal_entry_id"):
            log_event(
                current_user["firm_id"], "journal_entry", result["journal_entry_id"],
                "trial_balance_import", actor_id=current_user.get("auth_user_id"),
                actor_email=current_user.get("email"), new_data=result,
            )
        return api_response(True, result)
    except HTTPException:
        raise
    except TrialBalanceError as e:
        # The trial balance itself is inadmissible — the message names the row
        # and the problem, and is meant to be shown to the CA verbatim.
        raise HTTPException(status_code=422, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


class VoucherLegIn(BaseModel):
    """One spreadsheet line of a voucher, as typed (accounting-17).

    The date, the voucher type and the account are TEXT: reading them is the
    server's rule (`domain/spreadsheet_cells`, `domain/accounting/voucher_import`)
    and a browser that did it would be a second implementation. An amount is
    paise, 0 where the cell was blank and None where it held something that is
    not an amount, so the row still arrives and is refused BY NUMBER. `row` is the
    number the person saw in the preview.
    """
    row: int
    voucher_no: str = ""
    #: a spreadsheet cell as typed, read by the server's rule row by row (`domain/accounting/voucher_import`) so one bad row is refused BY NUMBER and not the batch (POST-A-380: bare on purpose)
    date: str = ""
    voucher_type: str = ""
    account: str = ""
    debit_paise: Optional[int] = 0
    credit_paise: Optional[int] = 0
    narration: Optional[str] = None
    line_narration: Optional[str] = None


class VoucherImportIn(BaseModel):
    client_id: str
    #: REQUIRED, no default: `posted` puts the vouchers on the books now and
    #: `draft` leaves them off-books for review. An import that did either by
    #: omission is the shape `run_status` on the payroll bank advice refuses.
    status: Literal["draft", "posted"]
    legs: list[VoucherLegIn]
    #: Judge every voucher and post nothing.
    dry_run: bool = False


@router.post("/vouchers/import")
def import_vouchers_endpoint(
    data: VoucherImportIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Bring a spreadsheet of journals, payments, receipts and contras into the
    books, voucher by voucher (accounting-17).

    Every voucher is judged before any is posted; each bad voucher comes back
    under its number with ALL its problems; the good ones post through
    `manual_journal_service.create` — the ONE posting kernel, so the balance
    assertion, the period locks and the `(client, reference_no, entry_date)`
    dedupe apply as on the editor — and uploading the same file again posts
    nothing twice. `domain/accounting/voucher_import` carries the argument; this
    decides nothing, and it posts nothing a person could not have typed.
    """
    assert_client_access(current_user, data.client_id)
    # An import sent as posted puts manual journals on the books, so it is the same door as a new entry sent as posted and asks the
    # same rule (POST-A-456). Asked on a dry run too, so a preview never promises a post the real call would refuse; drafts are
    # saved by any writer, as at the editor.
    if data.status == "posted":
        journal_approval_rule.assert_may_post(current_user)
    from domain.accounting import voucher_import as vi
    legs = [vi.Leg(**l.model_dump()) for l in data.legs]
    db = _prod_db()
    if db is None:
        # No database: the same SHAPE as the real answer, claiming nothing was
        # posted (there is nowhere to post it).
        return api_response(True, {
            "status": data.status, "dry_run": data.dry_run, "vouchers": 0,
            "created": 0, "would_create": 0, "already_recorded": 0, "rejected": 0,
            "created_paise": 0, "would_create_paise": 0, "results": []})
    from services import voucher_import_service
    try:
        out = voucher_import_service.import_vouchers(
            db, current_user["firm_id"], data.client_id, legs=legs,
            status=data.status,
            # created_by FKs to public.users.id (internal), not the Supabase auth id.
            actor_id=current_user.get("id"), dry_run=data.dry_run)
    except HTTPException:
        raise
    # Audit deliberately OUTSIDE the work above, and one line for the import: the
    # table triggers record every entry and its lines, and a failed audit write
    # must never be reported as a failed post (the vouchers are on the books).
    if not data.dry_run and out["created"]:
        try:
            log_event(current_user["firm_id"], "journal_entry", data.client_id,
                      "voucher_import",
                      actor_id=current_user.get("auth_user_id"),
                      actor_email=current_user.get("email"),
                      new_data={"status": data.status, "vouchers": out["vouchers"],
                                "created": out["created"],
                                "already_recorded": out["already_recorded"],
                                "rejected": out["rejected"],
                                "created_paise": out["created_paise"]})
        except Exception as exc:  # noqa: BLE001 — never fail a completed post on its audit
            capture_posting_failure(
                exc, operation="import_vouchers.audit",
                firm_id=current_user.get("firm_id"), client_id=data.client_id)
    return api_response(True, out)


class YearLockIn(BaseModel):
    financial_year: FYLabel           # e.g. "2025-26"
    lock: bool                    # True = lock, False = unlock
    # The firm lock PIN, verified server-side against a salted hash (domain/firm/lock_pin). Bounded because
    # it is hashed on every attempt; the same ceiling is what a PIN may be when it is SET.
    pin: Optional[str] = Field(default=None, max_length=128)


@router.get("/journal/{entry_id}", responses=answers(JournalEntryDetail))
def get_journal_entry(
    entry_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """One entry with its lines, and whether it may still be edited.

    The response carries `editable` and `lock_reason` so the editor can show the
    CA why a period is closed instead of only refusing the save. Both come from
    the same database function the write path enforces with, so the screen and
    the ledger cannot disagree.
    """
    db = _prod_db()
    if not db:
        raise HTTPException(404, detail="Journal entry not found.")
    _assert_journal_scope_db(db, current_user, entry_id)
    from services.manual_journal_service import manual_journal_service
    return api_response(True, manual_journal_service.get(
        db, current_user["firm_id"], entry_id))


@router.patch("/journal/{entry_id}")
def update_journal_entry(
    entry_id: str,
    data: JournalEntryUpdateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Correct a journal entry — draft or posted.

    A POSTED entry may be corrected until the CA locks the financial year or a
    return covering the period has been filed. That is what the proviso to Rule
    3(1) of the Companies (Accounts) Rules 2014 contemplates: an edit log of
    each change made in books of account, not a book that cannot change. See
    migration 266.

    The correction goes through edit_posted_journal, which re-checks the period,
    enforces Dr = Cr in integer paise, rewrites the lines, rebuilds the
    reporting passbook and asserts no drift — atomically. Every change lands in
    audit_log via the table triggers, header and lines alike.

    Deleting a posted entry remains impossible; that is still a reversal.
    """
    db = _prod_db()
    if not db:
        raise HTTPException(404, detail="Journal entry not found.")
    _assert_journal_scope_db(db, current_user, entry_id)
    from services.manual_journal_service import manual_journal_service

    before = manual_journal_service.get(db, current_user["firm_id"], entry_id)
    # Correcting an entry ON THE BOOKS is held to the posting rule (POST-A-456): where the firm has a Partner approve every manual journal,
    # a member who may not approve cannot change the figures of one that was approved. A draft is corrected by anyone who may write.
    if before.get("is_posted"):
        journal_approval_rule.assert_may_change_posted(current_user)
    else:
        from services import named_row_ownership
        named_row_ownership.attachments_are_the_clients(db, current_user["firm_id"], str(before.get("client_id") or ""), data.attachments)
    entry = manual_journal_service.update(
        db, current_user["firm_id"], entry_id,
        data.model_dump(exclude_none=True), actor_id=current_user.get("id"),
    )
    # The DB triggers write the row-level edit log; this records the request
    # that caused it, with the actor's email — the two together answer "who
    # changed what, when" without joining across systems.
    log_event(current_user["firm_id"], "journal_entry", entry_id, "update",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=before, new_data=entry)
    return api_response(True, entry)


@router.delete("/journal/{entry_id}")
def discard_journal_entry(
    entry_id: str,
    with_pair: bool = Query(
        False,
        description="Delete a reversed entry together with its reversal. Without "
                    "it either half alone is refused, naming the other.",
    ),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Delete a MANUAL journal entry — draft, or posted while its period is open.

    A DRAFT is off-books (is_posted = false, in no report, in no return), so
    discarding one changes no balance.

    A POSTED entry may also be discarded, but only while nothing downstream has
    consumed it. Migration 266 established the principle for editing: absolute
    immutability is stricter than Indian law, because the proviso to Rule 3(1)
    of the Companies (Accounts) Rules 2014 requires an EDIT LOG of each change
    — which presumes entries can change. What ends the right is a human act,
    not the software's opinion: the CA locks the year, or a return covering the
    period is filed. Migration 275 gives discarding that same gate.

    Three limits, enforced in discard_posted_journal:
      * manual entries only — an auto-posted journal is corrected by correcting
        its document, or the document is left pointing at nothing;
      * the period must be open, judged by journal_period_lock_reason, the SAME
        function the edit path calls, so the two rules cannot drift apart;
      * half a reversal pair, never. Migration 276 lets the PAIR go together on
        with_pair, since a pair strands nothing and nets to zero; without it,
        either half alone is refused by a message naming the other.

    Soft delete throughout: deleted_at is set and the row and its lines survive,
    which is what keeps the edit log meaningful — a deletion that records
    nothing of what was deleted is not an edit log. Every read path already
    filters deleted_at, including the passbook rebuild, so the entry leaves
    every surface at once. This is TallyPrime's shape too: Edit Log keeps the
    deleted voucher, the books do not.
    """
    db = _prod_db()
    if not db:
        raise HTTPException(status_code=404, detail="Journal entry not found.")
    _assert_journal_scope_db(db, current_user, entry_id)

    row = (db.table("journal_entries")
           .select("id, is_posted, reference_no, client_id, narration, source_type")
           .eq("id", entry_id).eq("firm_id", current_user["firm_id"])
           .is_("deleted_at", "null").limit(1).execute().data or [None])[0]
    if not row:
        raise HTTPException(status_code=404, detail="Journal entry not found.")

    deleted: list[str] = [entry_id]
    if row.get("is_posted"):
        # Deleting an entry on the books is held to the posting rule, as a correction is (POST-A-456).
        journal_approval_rule.assert_may_change_posted(current_user)
        # Every check lives in the SQL function: it holds FOR UPDATE on the row
        # AND on its counterpart, consults the period gate for each date, writes
        # the deletion record, and rebuilds the passbook in one transaction.
        # Doing any of it here would race the others.
        try:
            res = db.rpc("discard_posted_journal", {
                "p_firm": current_user["firm_id"],
                "p_client": row.get("client_id"),
                "p_entry_id": entry_id,
                "p_actor": current_user.get("id"),
                "p_with_pair": with_pair,
            }).execute()
            # A pair deletes two rows from one call. The caller has to be told,
            # or a screen refresh looks like a second entry vanished on its own.
            payload = getattr(res, "data", None)
            if isinstance(payload, dict) and isinstance(payload.get("deleted_ids"), list):
                deleted = [str(i) for i in payload["deleted_ids"]]
        except HTTPException:
            raise
        except Exception as exc:
            # The function's messages are written FOR the CA — "GSTR-3B covering
            # this date was filed on 18 Jul 2026", "This entry was reversed by
            # REV-0007. Delete the two together." — so they are surfaced rather
            # than replaced, and postgres_message unwraps the APIError so the
            # sentence arrives on its own rather than inside a dict repr behind
            # a SQLSTATE. That sentence is the difference between a rule that
            # reads as protective and one that reads as broken.
            _logger.exception("discard_posted_journal failed for %s", entry_id)
            raise HTTPException(status_code=422, detail=postgres_message(exc)) from exc
    else:
        # A draft is off-books, so nothing above applies — but the deletion
        # record still has to hold the money. The same snapshot the posted path
        # writes, taken BEFORE the row goes: trg_audit_capture would fire on
        # this UPDATE with the header alone, and trg_audit_capture_line not at
        # all, because a soft delete never touches journal_lines.
        snapshot = row
        try:
            snap = db.rpc("journal_entry_snapshot", {
                "p_firm": current_user["firm_id"],
                "p_client": row.get("client_id"),
                "p_entry_id": entry_id,
            }).execute()
            if isinstance(getattr(snap, "data", None), dict):
                snapshot = snap.data
        except Exception as exc:
            # Fail soft, and say so. A draft is in no report and no return, so
            # a thinner record is not worth refusing the deletion over — but it
            # is worth knowing about, which is the lesson of the health engine.
            capture_soft_failure(exc, operation="accounting.draft_discard_snapshot",
                                 firm_id=current_user.get("firm_id"), entry_id=entry_id)

        db.table("journal_entries").update(
            {"deleted_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", entry_id).eq("firm_id", current_user["firm_id"]).execute()

        # Posted deletions are logged by the RPC, inside the transaction that
        # performs them — logging again here would put a second, thinner row in
        # the trail for one action. Drafts have no such row, so this is theirs.
        log_event(current_user["firm_id"], "journal_entry", entry_id, "delete",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"), old_data=snapshot,
                  metadata={"source": "discard_journal_entry", "draft": True})

    return api_response(True, {
        "id": entry_id,
        "discarded": True,
        "deleted_ids": deleted,
    })


@router.get("/year-lock")
def get_year_lock(current_user: dict = Depends(rbac("accounting", "read"))):
    """Current year-lock state for the firm: {locked_financial_years, pin_set}.
    The PIN itself is never returned to the client."""
    db = _prod_db()
    if not db:
        return api_response(True, {"locked_financial_years": [], "pin_set": False})
    from services.year_lock_service import get_state
    return api_response(True, get_state(db, current_user["firm_id"]))


@router.post("/year-lock")
def set_year_lock(data: YearLockIn, current_user: dict = Depends(rbac("accounting", "approve"))):
    """Lock / unlock a financial year — Partner only (accounting.approve), audited.
    The ONLY sanctioned writer of firms.locked_financial_years; a DB trigger
    (migration 136) blocks every other session from changing it directly."""
    db = _prod_db()
    if not db:
        return api_response(True, {
            "locked_financial_years": [data.financial_year] if data.lock else [],
            "pin_set": bool(data.pin),
        })
    from services.year_lock_service import set_lock
    state = set_lock(
        db, current_user["firm_id"], data.financial_year, data.lock,
        pin=data.pin, actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
    )
    return api_response(True, state)


class YearLockPinResetIn(BaseModel):
    reason: str


@router.post("/year-lock/pin-reset")
def reset_year_lock_pin(data: YearLockPinResetIn, current_user: dict = Depends(rbac("accounting", "approve"))):
    """Reset a forgotten year-lock PIN (POST-B-335): whoever may lock a year (accounting approve, a Partner's by default), with an
    authenticator code entered in the last five minutes and a typed reason. The stored PIN is removed, never shown; the next lock
    sets a new one. Its own audit event; the other Partners are told in the product."""
    require_a_fresh_authenticator_code(current_user)
    db = _prod_db()
    if not db:
        return api_response(True, {"pin_set": False, "partners_told": 0})
    from services.year_lock_service import reset_pin
    return api_response(True, reset_pin(
        db, current_user["firm_id"], data.reason,
        actor_id=current_user.get("auth_user_id"), actor_user_id=current_user.get("id"),
        actor_email=current_user.get("email"), actor_name=current_user.get("full_name"),
    ))


@router.get("/journals", responses=answers(JournalQueue))
def list_journals_queue(
    client_id: Optional[str] = Query(None),
    status: str = Query("draft", pattern="^(draft|posted|all)$"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Phase 3.5 journal approval queue — Draft / Posted, with source + totals.
    Backed by the production ledger (real journal_entries), the single source for
    both manual and auto-generated (e.g. bank) drafts."""
    if client_id:
        assert_client_access(current_user, client_id)
    db = _prod_db()
    if not db:
        return api_response(True, [])
    return api_response(True, journal_posting_service.list_journals(
        db, current_user["firm_id"], client_id, status,
        allowed_client_ids=effective_client_ids(current_user)))


def _assert_journal_scope_db(db, current_user: dict, entry_id: str) -> None:
    """Row-addressed by entry_id, so M2 assignment scope has to be checked here.

    ONE fixed message for missing-row, wrong-firm and right-firm-but-unassigned
    alike — the same convention _assert_draft_scope uses, so a hidden entry and
    a non-existent one are indistinguishable from outside.

    The _db suffix is load-bearing. This module guards journal entries against
    TWO different engines — this one reads the production Supabase ledger, while
    _assert_journal_scope below reads the legacy in-memory accounting_service —
    and they take different arguments. Both were briefly called
    _assert_journal_scope; Python bound the name to whichever was defined last,
    so GET and PATCH /journal/{entry_id} raised TypeError on every request while
    the whole suite stayed green, because nothing exercised those two routes
    through the router. Keep the names distinct.
    """
    row = (db.table("journal_entries").select("client_id")
           .eq("id", entry_id).eq("firm_id", current_user["firm_id"])
           .is_("deleted_at", None).limit(1).execute().data or [None])[0]
    if not row or not can_access_client(current_user, row.get("client_id")):
        raise HTTPException(status_code=404, detail="Journal entry not found.")


def _assert_draft_scope(db, current_user: dict, journal_id: str) -> None:
    """Row-addressed by journal_id, so the firm AND the assignment scope are checked here.

    This used to close the firm boundary only, on the argument that `approve` is Partner-only and a Partner is firm-wide. Since
    POST-A-456 the route admits `accounting` `write`, which a Manager holds on the clients they are assigned, so the assignment is
    asked, and a MISSING row is refused here too rather than left to the service's own read: a guard that passes when its read found
    nothing protects the route only while another read happens to find nothing as well. Same fixed text as
    journal_posting_service.post_draft's missing-row branch, so a hidden journal and a missing one read identically."""
    row = (db.table("journal_entries").select("client_id")
           .eq("id", journal_id).eq("firm_id", current_user["firm_id"])
           .limit(1).execute().data or [None])[0]
    if not row or not can_access_client(current_user, row.get("client_id")):
        raise HTTPException(status_code=404, detail="Journal entry not found.")


class JournalApprovalIn(BaseModel):
    approval_required: bool


@router.get("/journal-parties")
def journal_parties(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
    kind: Annotated[Optional[Literal["customer", "vendor"]], Query(description="Leave out for the two accounts alone")] = None,
):
    """Which of the client's accounts take a customer or a supplier on a manual journal's line, and the client's customers or suppliers (POST-B-180)."""
    assert_client_access(current_user, client_id)
    db = _prod_db()
    if db is None:
        return api_response(True, {"accounts": {"customer": None, "vendor": None}, "parties": None})
    return api_response(True, journal_party_service.journal_party_choices(db, current_user["firm_id"], client_id, kind))


@router.get("/journal-parties/{party_id}/open-documents")
def journal_party_open_documents(
    party_id: str,
    client_id: str = Query(...),
    kind: Literal["customer", "vendor"] = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The open invoices of a customer, or bills of a supplier, that a manual journal's line can settle (POST-B-186)."""
    assert_client_access(current_user, client_id)
    db = _prod_db()
    if db is None:
        return api_response(True, {"documents": [], "in_foreign_currency": 0, "stopped_at": None})
    return api_response(True, journal_party_service.documents_a_journal_can_settle(db, current_user["firm_id"], client_id, kind, party_id))


@router.get("/journal-approval")
def get_journal_approval(current_user: dict = Depends(rbac("accounting", "read"))):
    """Whether this firm has a Partner approve every manual journal, and what THE CALLER may do under it (POST-A-456).

    The journal editor and the Approvals queue offer Post only where `may_post` is true, so a screen never offers a button the
    posting doors refuse; the answer is `services/journal_approval_rule.describe`, the function those doors ask."""
    return api_response(True, journal_approval_rule.describe(current_user))


@router.put("/journal-approval")
def set_journal_approval(body: JournalApprovalIn, current_user: dict = Depends(rbac("settings", "write"))):
    """A Partner turns the firm's manual-journal approval on or off (POST-A-456). `settings` `write`, a Partner's, because it changes who
    may post for every client of the firm. Scoped to the caller's own firm: the request names none. Audited with what it was before."""
    firm_id = current_user["firm_id"]
    before = journal_approval_rule.approval_required(firm_id)
    stored = journal_approval_rule.set_required(firm_id, body.approval_required)
    try:
        log_event(firm_id, "firm", firm_id, "manual_journal_approval_change",
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  old_data={"manual_journals_need_approval": before},
                  new_data={"manual_journals_need_approval": stored})
    except Exception as exc:  # noqa: BLE001 — the setting is stored; a failed audit write is reported, never turned into a failed change
        capture_soft_failure(exc, operation="journal_approval.audit", firm_id=firm_id)
    return api_response(True, journal_approval_rule.describe(current_user))


@router.post("/journals/{journal_id}/post")
def post_draft_journal(journal_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Approve & post a DRAFT journal to the ledger (Phase 3.5), FY-lock enforced, audited. Fires deferred downstream actions
    (e.g. bank settlement) only after the journal is on the books.

    WHO: the rule the create door asks (POST-A-456, `services/journal_approval_rule`). The route admits `accounting` `write`; then, where
    the firm has a Partner approve every manual journal, only someone who may approve passes. It asked `approve` alone while the create
    door asked `write`, so a Manager posted the same entry by typing it again as new.
    CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT"""
    journal_approval_rule.assert_may_post(current_user)
    db = _prod_db()
    if not db:
        return api_response(True, {"id": journal_id, "is_posted": True})
    _assert_draft_scope(db, current_user, journal_id)
    # journal_entries.posted_by holds a public.users.id (same id space as
    # created_by, which is FK-enforced) — not the Supabase auth id.
    return api_response(True, journal_posting_service.post_draft(
        db, current_user["firm_id"], journal_id, actor_id=current_user.get("id"),
        actor_auth_id=current_user.get("auth_user_id")))

# PATCH /journal/{entry_id}/post AND ITS _assert_journal_scope ARE GONE (ACC-20).
#
# The route ran against `accounting_service`, the legacy IN-MEMORY engine —
# never Supabase-backed whatever SUPABASE_URL says — so in any real deployment
# its store is empty and every request 404'd. It had been that way since it was
# written, and nothing called it: `lib/api`'s `postJournalEntry` wrapper was
# referenced from nowhere, and the journal editor routes deliberately to
# `POST /journals/{journal_id}/post` with a comment saying why ("the legacy
# PATCH /journal/{id}/post is backed by the in-memory engine and would not touch
# this client's ledger at all").
#
# So this was two endpoints for one action, one of which could not perform it.
# `POST /journals/{journal_id}/post` above is the real one: it goes through
# journal_posting_service.post_draft, against the production ledger, FY-lock
# enforced and audited.
#
# `accounting_service.post_journal_entry` is NOT deleted — it is the in-memory
# engine's own method, and mock-mode tests exercise it directly. What is gone is
# the HTTP route that exposed it as if it were the production path.

@router.post("/journal/{entry_id}/reverse")
def reverse_journal_entry(
    entry_id: str,
    data: JournalReversalIn,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """
    Reverse a posted journal entry — Partner only.
    Creates a new equal-and-opposite journal entry linked to the original.
    The original entry is NOT modified (immutability preserved).
    Audit trail: reversal_of field links back to original entry id.
    """
    try:
        if not os.environ.get("SUPABASE_URL"):
            return api_response(True, {"id": "mock-reversal", "reversal_of": entry_id})
        from core.supabase_client import get_supabase
        from services.phase2_journal_service import phase2_journal_service
        db = get_supabase()
        firm_id = current_user["firm_id"]

        # FY-lock: a reversal is a new posting — block it if its date is in a locked year.
        period_validation_service.validate_posting_date(firm_id, data.reversal_date)

        # Original (firm-scoped) — only for the timeline reference; reverse_entry
        # re-validates existence/posted/not-already-reversed itself.
        orig = (db.table("journal_entries").select("client_id, reference_no, voucher_no, entry_type, source_type")
                .eq("id", entry_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0]

        # `approve` is Partner-only by RBAC (firm-wide), so M2 cannot be
        # bypassed by construction — this closes the firm-BOUNDARY half, the
        # billing.py/record_fee_receipt convention. Same fixed text
        # phase2_journal_service.reverse_entry already raises for a genuinely
        # missing/wrong-firm entry_id, so hidden vs. missing read identically.
        # A MISSING entry is the same 404 and is refused here, before anything else is read: the guard used to be `if orig and not
        # can_access_client(...)`, which passes when the read found nothing, so it protected the route only because the kernel's own
        # read, made with the same client, found nothing too.
        if not orig or not can_access_client(current_user, orig.get("client_id")):
            raise HTTPException(status_code=404, detail="Journal entry not found")

        from services.manual_journal_service import OLD_BOOKS_ENTRY
        # A voucher of the client's old books (POST-C-154): a bare reversal would put the ledger back and leave the party's statement where it was.
        if orig.get("source_type") == JS.CARRIED_OVER_VOUCHER:
            raise HTTPException(status_code=422, detail=OLD_BOOKS_ENTRY)

        # POST-A-969: undoing a refund also gives the receipt, the payment or the note its credit back.
        if orig.get("source_type") == JS.PARTY_REFUND:
            raise HTTPException(status_code=422, detail=(
                "This journal is credit that was paid back. Undo the refund on the customer's or the supplier's statement, under What they hold in credit, not by reversing the journal."))

        # task #102: a Receipt/Payment journal must be reversed through its own
        # cascade (POST /api/receipts/{id}/reverse or
        # POST /api/purchase-payments/{id}/reverse) — reversing the JOURNAL
        # alone here would leave the receipt/payment row un-flagged and its
        # invoice/bill allocations un-rolled-back, exactly the gap those
        # endpoints exist to close.
        # An entry typed on a foreign-currency bank account (POST-A-617) is a receipt or a payment voucher with no document behind it, so
        # the entry is what is reversed.
        if orig.get("entry_type") in ("Receipt", "Payment") and orig.get("source_type") != JS.FOREIGN_BANK_ENTRY:
            kind = "receipt" if orig["entry_type"] == "Receipt" else "purchase payment"
            endpoint = "/api/receipts/{id}/reverse" if orig["entry_type"] == "Receipt" else "/api/purchase-payments/{id}/reverse"
            raise HTTPException(
                status_code=422,
                detail=f"This journal belongs to a {kind} — reverse the {kind} itself via {endpoint}, not the journal directly.",
            )

        # POST-A-345. The move of an intangible asset's accumulated amortisation is undone by the route that also puts the asset's
        # ledger pointer back and re-checks that nothing has been posted since. A bare journal reversal would leave the asset pointing
        # at a ledger that no longer holds its credit, and the asset's next depreciation month would then credit it again.
        if orig.get("source_type") == JS.AMORTISATION_RECLASS:
            raise HTTPException(
                status_code=422,
                detail=("This journal moved an asset's accumulated amortisation into its own ledger. Undo it from the asset's "
                        "Depreciation tab (\"Moved by a reclassification\"), which also puts the asset back on the ledger it came "
                        "from, not by reversing the journal directly."))

        # POST-B-222. The register moved with this entry, so only its own taking back undoes both.
        if orig.get("source_type") == JS.ASSET_VALUATION:
            raise HTTPException(status_code=422, detail=(
                "This journal records fixed assets revalued or written down. Take the entry back under Fixed Assets, Value changes, which also puts the register back, not by reversing the "
                "journal directly."))

        # Single reversal path through the kernel (append-only; original untouched).
        rev_id = phase2_journal_service.reverse_entry(
            db, firm_id, entry_id, data.reversal_date,
            narration=data.narration or None, created_by=current_user.get("id"),
        )

    except HTTPException:
        raise
    except Exception as _cause:
        _logger.exception("reverse_journal_entry failed for entry %s", entry_id)
        raise HTTPException(status_code=500, detail="Unable to reverse journal entry. Please try again.") from _cause

    # OUTSIDE the try, deliberately. The reversal is posted and committed by
    # this point; an audit or timeline failure after it must not be reported to
    # the CA as a failed reversal. That inversion is what made the 42501 on the
    # is_reversed stamp look like "0 of 1 reversed" over a reversal that had in
    # fact posted — and it invites a retry of something that already happened.
    # Same fix as create_journal_entry (#271); this endpoint was missed.
    try:
        log_event(
            firm_id, "journal_entry", rev_id,
            "reverse", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"reversal_of": entry_id},
        )
        timeline_service.log(
            orig.get("client_id"), "accounting", "Journal Reversed",
            f"Reversal of {cited_as(orig.get('voucher_no'), orig.get('reference_no')) or entry_id[:8]} posted",
            "warning", firm_id=firm_id,
            entity_type="journal_entry", entity_id=rev_id,
            actor_id=current_user.get("auth_user_id"),
        )
    except Exception as exc:
        capture_soft_failure(exc, operation="accounting.reverse_journal_audit",
                             firm_id=firm_id, entry_id=entry_id, reversal_id=rev_id)
    return api_response(True, {"id": rev_id, "reversal_of": entry_id})


@router.get("/ledger", responses=answers(LedgerAccount))
def get_ledger(
    account_id: str = Query(...),
    client_id: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Per-account general ledger from the single reporting engine — opening,
    running and closing balances are computed server-side (firm/client scoped,
    posted-only). The browser only renders the result.

    PAGED, and it returns total_lines alongside the page. Trade Receivables for
    one production client is 5,659 lines; the reader wants about twenty of them,
    and the running balance still has to be the one that row would have had
    unpaged — which is why the window is computed in SQL over the account's
    whole history and only then sliced.

    client_id is checked when named, and when OMITTED the report is confined to
    the clients this caller may read (ACC-17). That used to aggregate across the
    whole firm: "accounting" read is _AT_LEAST_EXECUTIVE and _FIRMWIDE_ROLES is
    {Role.PARTNER}, so an Executive or a Manager assigned to three clients who
    omitted client_id got the consolidated trial balance, P&L, balance sheet and
    cash flow of every client in the practice — and the Schedule III screen
    offers "All Clients" as an ordinary control, so it did not even need a
    hand-made request. Intra-firm only; firm_id was always applied.

    The scope is built into the LEDGER SOURCE by _reporting_service rather than
    threaded through each report, because a source is created per request from
    the caller's own scope and a fetch added later then gets the rule for free.
    /journals and /ledger-span already narrowed this way — the inconsistency was
    inside this one router."""
    if client_id:
        assert_client_access(current_user, client_id)
    start_date = query_day(start_date, "start_date")
    end_date = query_day(end_date, "end_date")
    return api_response(True, _reporting_service(current_user).ledger(
        current_user["firm_id"], client_id, account_id, start_date, end_date,
        limit=limit, offset=offset,
    ))


#: The Day Book's ceiling for one read. `public.day_book_page` clamps to the same figure, and it is served to the
#: screen as `max_limit` so the browser carries no copy of it.
DAY_BOOK_MAX_LIMIT = 1000
_DAY = r"^\d{4}-\d{2}-\d{2}$"
#: A kind of document as `journal_entries.source_type` spells it (`sales_invoice`, `receipt`): lower-case words joined by an
#: underscore, nothing a filter could be steered with.
_SOURCE_KIND = r"^[a-z][a-z0-9_]*$"


@router.get("/day-book")
def get_day_book(
    client_id: str = Query(..., description="Whose books: required, a Day Book is one client's"),
    start_date: Annotated[Optional[str], Query(pattern=_DAY)] = None,
    end_date: Annotated[Optional[str], Query(pattern=_DAY)] = None,
    newest_first: bool = Query(True),
    limit: int = Query(500, ge=1, le=DAY_BOOK_MAX_LIMIT),
    offset: int = Query(0, ge=0),
    source: Annotated[Optional[str], Query(max_length=64, pattern=_SOURCE_KIND,
                                           description="Only the entries from this kind of document")] = None,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The Day Book: every POSTED entry of one client in a period, one page of it, with the whole period's
    entry count and totals and the documents the entries came from (POST-A-091). With `source`, only the
    entries that came from that kind of document, their count and their totals (POST-A-707, migration 821);
    `sources` still names every kind in the period.

    THE SCREEN AND THE PDF/EXCEL FILE READ THIS AND NOTHING ELSE. The screen used to read `journal_entries`
    with every entry's lines embedded, in the browser, which is a read proportional to the ledger to answer a
    list, and which left the export nothing to be the same as. The page is cut in the database
    (`public.day_book_page`, migration 517, with `builders.day_book` as its mock-mode twin) and each entry's
    debit and credit totals are summed there, so the lines never cross the wire.

    `has_more` is true when entries exist beyond this page in the period; the screen says so and the file is
    the whole period. `client_id` is required and checked against the caller's scope: a firm-wide Day Book
    would add together the books of unrelated businesses. A failed read is an error and never an empty book:
    with a database there is no fallback that reads the whole period."""
    assert_client_access(current_user, client_id)
    for label, day in (("start_date", start_date), ("end_date", end_date)):
        problem = real_day_problem(day, label)
        if problem:
            raise HTTPException(status_code=422, detail=problem)
    try:
        page = _reporting_service(current_user).day_book(
            current_user["firm_id"], client_id, start_date, end_date,
            newest_first=newest_first, limit=limit, offset=offset, source=source)
    except HTTPException:
        raise
    except Exception as exc:                                    # noqa: BLE001
        _logger.error("accounting.day_book failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="The Day Book could not be read. Please try again.") from exc
    shown = int(page.get("offset") or 0) + len(page.get("entries") or [])
    return api_response(True, {
        **page,
        "returned": len(page.get("entries") or []),
        "has_more": shown < int(page.get("total_entries") or 0),
        "max_limit": DAY_BOOK_MAX_LIMIT,
    })


@router.get("/cash-book")
def get_cash_book(
    client_id: str = Query(...),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The cash book: every Cash ledger, with the one rule a bank book lacks.

    NOT A SECOND LEDGER. Each account's lines and running balance come from the
    same reporting engine `/ledger` uses — computed in SQL over the account's
    whole history — because a second running-balance implementation for cash is
    exactly the drift CLAUDE.md's reporting section warns about.

    What is added is the NEGATIVE-BALANCE RULE, which is the whole cash-specific
    part of BANK-20. A bank account may go negative — that is an overdraft, and
    BANK-02 gave it a liability ledger. Physical cash may not: you cannot pay
    out a note you do not have, so a negative cash balance is never a fact about
    the world, only an error in the books. It is reported at the FIRST date it
    happens, not at the close, because a balance that dips and recovers within
    the month is invisible in a closing figure and is just as wrong.

    `client_id` is REQUIRED here, unlike /ledger. A firm-wide cash book would
    add together the physical cash of unrelated businesses, which is not a
    figure that means anything.
    """
    assert_client_access(current_user, client_id)
    start_date = query_day(start_date, "start_date")
    end_date = query_day(end_date, "end_date")
    db = _prod_db()
    firm_id = current_user["firm_id"]
    if not db:
        return api_response(True, {"accounts": [], "negative_days": [], "clean": True})

    accounts = (db.table("chart_of_accounts")
                .select("id, account_code, account_name, account_type, account_subtype")
                .eq("firm_id", firm_id).eq("is_active", True)
                .or_(f"client_id.eq.{client_id},client_id.is.null")
                .execute().data) or []
    cash_accounts = [a for a in accounts
                     if is_cash_account(a.get("account_type"), a.get("account_subtype"))]

    out, negatives = [], []
    for a in sorted(cash_accounts, key=lambda x: str(x.get("account_code") or "")):
        led = _reporting_service(current_user).ledger(
            firm_id, client_id, a["id"], start_date, end_date, limit=1000, offset=0)
        lines = led.get("lines") or []
        opening = int(led.get("opening_balance_paise") or 0)
        out.append({
            "account_id": a["id"],
            "account_code": a.get("account_code"),
            "account_name": a.get("account_name"),
            "opening_balance_paise": opening,
            "closing_balance_paise": int(led.get("closing_balance_paise") or 0),
            "total_lines": led.get("total_lines"),
            "lines": lines,
        })
        neg = first_negative_day(lines, account_id=a["id"],
                                 account_name=a.get("account_name") or "Cash",
                                 opening_balance_paise=opening)
        if neg:
            negatives.append({
                "account_id": neg.account_id,
                "account_name": neg.account_name,
                "on_date": neg.on_date,
                "balance_paise": neg.balance_paise,
                "entry_id": neg.entry_id,
                "narration": neg.narration,
                "what_to_check": explain_negative(neg),
            })

    return api_response(True, {
        "accounts": out,
        "negative_days": negatives,
        # An empty list means "checked and none", which is only an answer
        # alongside how many accounts were checked.
        "cash_accounts_checked": len(cash_accounts),
        "clean": not negatives,
    })


class ReportBasisIn(BaseModel):
    client_id: str
    basis: Literal["accrual", "cash"]


@router.get("/report-basis")
def get_report_basis(client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """The basis this client's statements open on, and what to say when one is shown on cash (`services/report_basis_service`, POST-B-187)."""
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import report_basis_service
    return api_response(True, report_basis_service.read(get_supabase(), firm_id=current_user["firm_id"], client_id=client_id))


@router.put("/report-basis")
def put_report_basis(data: ReportBasisIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Record the basis this client's statements open on. It changes what a report shows first, and no figure in the books."""
    assert_client_access(current_user, data.client_id)
    from core.supabase_client import get_supabase
    from services import report_basis_service
    firm_id = current_user["firm_id"]
    result = report_basis_service.choose(get_supabase(), firm_id=firm_id, client_id=data.client_id, basis=data.basis)
    was = result.pop("was")
    log_event(firm_id, "client", data.client_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"report_basis": was}, new_data={"report_basis": data.basis})
    return api_response(True, result)


class AccountingFrameworkIn(BaseModel):
    client_id: str
    #: Null takes back what was recorded.
    framework: Optional[Literal["as", "ind_as"]] = None
    #: The first financial year whose statements follow Ind AS. Required with ind_as, ignored with anything else.
    ind_as_from_fy: OptionalFYLabel = None


@router.put("/framework")
def put_accounting_framework(data: AccountingFrameworkIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Record which standards this client's statements follow. It changes the form its statements are drawn in, and no figure in the books."""
    assert_client_access(current_user, data.client_id)
    from core.supabase_client import get_supabase
    from services import ind_as_service
    firm_id = current_user["firm_id"]
    result, was = ind_as_service.record(get_supabase(), firm_id=firm_id, client_id=data.client_id, framework=data.framework,
                                        from_fy=data.ind_as_from_fy)
    log_event(firm_id, "client", data.client_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=was, new_data={"accounting_framework": result["framework"], "ind_as_from_fy": result["ind_as_from_fy"]})
    return api_response(True, result)


@router.get("/equity-shares")
def get_equity_shares(client_id: str, fy: Annotated[FYLabel, Query(description="The financial year, e.g. 2026-27")],
                      current_user: dict = Depends(rbac("accounting", "read"))):
    """What is recorded of a company's shares for its earnings per share in one financial year, and the year before (POST-C-151)."""
    assert_client_access(current_user, client_id)
    from services import earnings_per_share_service, ind_as_service
    db, firm_id = db_provider.service_db_or_503("Reading a company's shares"), current_user["firm_id"]
    is_company = ind_as_service.read(db, firm_id=firm_id, client_id=client_id)["is_company"]
    return api_response(True, earnings_per_share_service.view(db, firm_id=firm_id, client_id=client_id, is_company=is_company, fy=fy))


@router.put("/equity-shares")
def put_equity_shares(data: EquitySharesIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Record what a company states for its earnings per share in one financial year, or take it back with `facts: null`. It changes two
    lines at the foot of the statement of profit and loss and no figure in the books. Accounting Standard 20."""
    assert_client_access(current_user, data.client_id)
    from services import earnings_per_share_service, ind_as_service
    db, firm_id = db_provider.service_db_or_503("Recording a company's shares"), current_user["firm_id"]
    is_company = ind_as_service.read(db, firm_id=firm_id, client_id=data.client_id)["is_company"]
    now, was = earnings_per_share_service.record(
        db, firm_id=firm_id, client_id=data.client_id, is_company=is_company, fy=data.fy,
        values=data.facts.model_dump() if data.facts else None, recorded_by=current_user.get("id"))
    # The table has no audit trigger of its own that names the person, so the edit log is written here with what was held before.
    log_event(firm_id, "client", data.client_id, "equity_shares_recorded" if now else "equity_shares_cleared",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), old_data=was, new_data=now,
              metadata={"financial_year": data.fy})
    return api_response(True, earnings_per_share_service.view(db, firm_id=firm_id, client_id=data.client_id, is_company=is_company, fy=data.fy))


@router.get("/trial-balance", responses=answers(TrialBalance))
def get_trial_balance(
    as_of_date: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    basis: str = Query("accrual", pattern="^(accrual|cash)$"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """
    IT Act Section 145: method of accounting.
    Cash basis is derived from real allocation links (management reporting only);
    it never affects GST returns, which remain invoice-based per the CGST Act.

    `start_date` makes it a PERIOD trial balance (ACC-08): opening, the period's
    own movement and closing, with the Profit and Loss accounts showing the
    period alone rather than every year since the books began, and a derived
    `Surplus brought forward` row carrying the prior years' result. Omit it and
    the answer is inception-to-date, exactly as before. Cash basis cannot answer
    a period and says so in `period_gap` rather than quietly widening the window.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    as_of_date = query_day(as_of_date, "as_of_date")
    start_date = query_day(start_date, "start_date")
    tb = _reporting_service(current_user).trial_balance(
        current_user["firm_id"], client_id, as_of_date, basis=basis,
        start_date=start_date,
    )
    return api_response(True, tb)


@router.get("/ledger/parties")
def get_ledger_parties(
    account_id: str = Query(...),
    client_id: str = Query(...),
    as_of: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Who this control account is owed BY, or owed TO (ACC-13's other half).

    The ledger names the document behind each row (ACC-22); this names the
    PARTY behind the account. Trade Receivables showed one pooled figure and
    the per-customer view lived only on the separate Customer Statement
    screen, so when the two disagreed nothing said which entries were the
    difference.

    `client_id` is REQUIRED here, unlike /ledger, which confines an omitted
    one to the caller's own clients. A control account belongs to one client
    and a breakdown spanning several would sum parties across unrelated books
    — a figure that is not a balance of anything. It is checked against the
    caller's scope either way.

    The unattributed rows are part of the answer, not a gap in it: together
    with the party rows they equal the account's own balance, so they ARE the
    difference between this control account and the per-party statements.
    """
    assert_client_access(current_user, client_id)
    from services import party_ledger_service
    as_of = query_day(as_of, "as_of")
    return api_response(True, party_ledger_service.breakdown(
        _prod_db(), current_user["firm_id"], client_id, account_id, as_of))


@router.get("/ledger-span")
def get_ledger_span(
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """First and last posted entry dates — what "All Time" actually means.

    Guarded with accounting:read, matching trial-balance / profit-loss /
    balance-sheet: the span leaks when a client's books begin and end, which is
    the same class of fact as the reports themselves and must not be reachable
    through a looser permission just because the payload is two dates.
    """
    if client_id:
        assert_client_access(current_user, client_id)
        scoped = [client_id]
    else:
        ids = effective_client_ids(current_user)
        scoped = None if ids is None else sorted(ids)

    # MOCK MODE HAS NO LEDGER TO SPAN, AND SAYING SO IS NOT THE SAME AS FAILING.
    # Every other endpoint in this router goes through `_prod_db()`, which
    # returns None without SUPABASE_URL; this one called `get_supabase()`
    # directly, which RAISES "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be
    # set" (ACC-26). The blast radius was small — `useLedgerSpan.ts` catches it
    # and the period picker falls back to the financial year, and Render sets
    # the variable so production never saw it — but a 500 that the browser has
    # to swallow is not how this router answers "there is nothing here".
    # An empty span is exactly what the fallback wants and what an empty ledger
    # returns anyway.
    db = _prod_db()
    if db is None:
        return api_response(True, {"first_entry_date": None, "last_entry_date": None})
    from services.ledger_span_service import ledger_span
    return api_response(True, ledger_span(db, current_user["firm_id"], scoped))


@router.get("/profit-loss", responses=answers(ProfitLoss))
def get_profit_loss(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    basis: str = Query("accrual", pattern="^(accrual|cash)$"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """
    IT Act Section 44AA: professionals may use cash basis for record-keeping.
    basis=cash is management reporting only — never affects GST/ITR filings.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    start_date = query_day(start_date, "start_date")
    end_date = query_day(end_date, "end_date")
    pl = _reporting_service(current_user).profit_loss(
        current_user["firm_id"], client_id, start_date, end_date, basis=basis
    )
    return api_response(True, pl)


@router.get("/balance-sheet", responses=answers(BalanceSheet))
def get_balance_sheet(
    as_of_date: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    basis: str = Query("accrual", pattern="^(accrual|cash)$"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """
    Companies Act Section 128: balance sheet must use accrual for companies.
    basis=cash excludes unpaid A/R and A/P — for management view only.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    as_of_date = query_day(as_of_date, "as_of_date")
    bs = _reporting_service(current_user).balance_sheet(
        current_user["firm_id"], client_id, as_of_date, basis=basis
    )
    return api_response(True, bs)


@router.get("/schedule-iii")
def get_schedule_iii(
    fy_start: Optional[str] = Query(None),
    fy_end: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """
    Companies Act 2013 Section 129 read with Schedule III: financial statements
    presented in the prescribed form, Division I or, for a company recorded as
    following Ind AS, Division II. Amounts are the authoritative accrual P&L /
    Balance Sheet from the reporting engine; the statutory line-caption grouping
    is done server-side (never in the UI). client_id=None returns the firm-wide
    consolidation.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    # Division II for a client-year that follows Ind AS, Division I for every other (POST-B-342), and for one client trade payables in the
    # two parts the face prints, micro and small enterprises and the rest (POST-A-595).
    from services import ind_as_service
    return api_response(True, ind_as_service.schedule_iii(
        _reporting_service(current_user), firm_id=current_user["firm_id"], client_id=client_id, start=fy_start, end=fy_end))


class AgeingClassifyIn(BaseModel):
    """One classification. `target` names what is being classified, and the
    service allows only the fields that belong to it."""
    client_id: str
    target: str                                   # invoice | bill | vendor | account
    target_id: str
    is_disputed: Optional[bool] = None
    considered_doubtful: Optional[bool] = None
    credit_risk: Optional[Literal["increased", "impaired"]] = None      # a doubtful invoice's kind under Schedule III Division II; null un-says it
    msme_status: Optional[str] = None             # micro | small | medium | not_registered
    msme_registration_no: Optional[str] = None
    #: The payment period agreed with this supplier IN WRITING, under the
    #: proviso to MSMED §15 (migration 373). None un-records it, and §2(b)'s
    #: fifteen days applies — which is the statutory default, not an absence.
    msmed_agreement_days: Optional[int] = None
    unbilled_dues_side: Optional[str] = None      # receivable | payable
    # msme_status = None is a legitimate value (it puts a vendor back into the
    # unclassified gap), so the presence of the key has to be distinguishable
    # from its absence. Pydantic's exclude_unset does that for us in the handler.


@router.get("/registers/{kind}")
def get_document_register(
    kind: Literal["sales", "purchases"],
    fy: Annotated[FYLabel, Query(description="The financial year, e.g. 2026-27")],
    client_id: str = Query(..., description="Required: a register is one client's"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """A client's sales register (`sales`: its invoices) or purchase register (`purchases`: its bills) for a financial year,
    counted and summed per month, per customer or supplier and in all (POST-A-681). Summed by the database
    (`public.document_register`, migration 820) on the privileged client after the caller's access to the client is asked here;
    `covers` says in a sentence which documents are in it and which are not."""
    assert_client_access(current_user, client_id)
    from services import document_register_service
    return api_response(True, document_register_service.register(current_user["firm_id"], client_id, kind, fy))


@router.get("/final-accounts")
def get_final_accounts(
    fy: Annotated[FYLabel, Query(description="The financial year, e.g. 2026-27")],
    client_id: str = Query(..., description="Required: the final accounts are one client's"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """A partnership firm's, an LLP's or a proprietorship's final accounts in the practice layout (POST-B-173): the trading
    account, the profit and loss account, for a firm or an LLP the appropriation account, and the owners' or partners'
    accounts. It rearranges the Schedule III statements for the same year and adds nothing to them
    (domain/reporting/non_corporate.py says what it decides and what it does not). A company, or any other kind of client,
    is refused with a sentence, because its statements are the Schedule III ones. Read on the privileged client after the
    caller's access to the client is asked here."""
    assert_client_access(current_user, client_id)
    from services import non_corporate_layout_service
    return api_response(True, non_corporate_layout_service.layout(current_user["firm_id"], client_id, fy))


@router.get("/schedule-iii/ageing")
def get_schedule_iii_ageing(
    client_id: str = Query(..., description="Required — this is a note to ONE client's balance sheet"),
    as_of: Optional[str] = Query(None, description="Reporting date (YYYY-MM-DD); defaults to today"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """
    Trade Receivables and Trade Payables ageing schedules — the notes to the
    balance sheet required by Schedule III to the Companies Act 2013 as amended
    by MCA Notification G.S.R. 207(E) of 24 March 2021, Division I.

    The two tables are NOT the same shape: receivables age in five prescribed
    columns from six months, payables in four from one year, and the row sets
    differ. Only micro and small enterprises are row (i) "MSME" — MSMED s.22 and
    s.2(n) both stop at small — so a medium enterprise belongs in Others.

    An unclassified vendor is reported as an unclassified total and named in
    `payables.unclassified_vendors`, never folded into Others: IT Act s.43B(h)
    disallows a deduction for sums payable to a micro or small enterprise beyond
    the MSMED s.15 limit unless actually paid, so the classification changes the
    client's taxable income rather than only the presentation.

    Amounts are each document's balance outstanding today, aged against `as_of`.
    Asking for an earlier date returns a gap saying what that excludes.
    """
    assert_client_access(current_user, client_id)
    as_of = query_day(as_of, "as_of")
    from services import ind_as_service
    schedule = ageing_schedule_service.schedule(_prod_db(), current_user["firm_id"], client_id, as_of)
    return api_response(True, ind_as_service.on_ageing(schedule, current_user["firm_id"], client_id, as_of))


@router.post("/schedule-iii/ageing/classify")
def classify_for_ageing_schedule(
    data: AgeingClassifyIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """
    Record the disputed / doubtful / MSMED classification the ageing schedule
    needs, or mark a GL account as holding unbilled dues. Manager+
    (accounting.write), because the MSMED one is a judgement with a tax
    consequence under IT Act s.43B(h), not a display preference — and marking an
    account puts its balance into a statutory disclosure.
    """
    assert_client_access(current_user, data.client_id)
    fields = {k: v for k, v in data.model_dump(exclude_unset=True).items()
              if k not in ("client_id", "target", "target_id")}
    out = ageing_schedule_service.classify(
        _prod_db(), current_user["firm_id"], data.client_id,
        data.target, data.target_id, fields)
    # The edit log records what each column held before as well as what it holds now (POST-A-430): un-disputing an invoice, taking a supplier out of the
    # MSME classification or un-marking an account are decisions s.43B(h) and the ageing note are answered from, and the question later is what it had been.
    was = out.pop("was", None)
    log_event(current_user["firm_id"], data.target, data.target_id,
              "ageing_classification",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              old_data=was, new_data=out["set"], metadata={"client_id": data.client_id})
    return api_response(True, out)


class UnbilledReviewIn(BaseModel):
    """The statement that somebody has been through this client's chart of
    accounts. `reviewed: false` withdraws it."""
    client_id: str
    reviewed: bool = True
    note: Optional[str] = None


@router.put("/schedule-iii/ageing/unbilled-review")
def put_unbilled_review(
    data: UnbilledReviewIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """
    Record — or withdraw — the review that lets the unbilled-dues disclosure be
    printed at all.

    Both Schedule III ageing notes end "Unbilled dues shall be disclosed
    separately" (MCA G.S.R. 207(E), 24-03-2021). Which accounts hold them is
    marked per account through /ageing/classify; THIS says the marking is
    complete, and it is a separate act because it makes a different assertion.
    Marking accounts says "these hold unbilled dues". Only the review says "and
    there are no others" — which is what the note claims, and what makes a nil
    printable. Until it is recorded the figure is absent rather than zero,
    because an unreviewed nil asserts the client has none when the truth is
    that nobody has looked.

    Manager+ (accounting.write): it is part of a signed disclosure.
    """
    assert_client_access(current_user, data.client_id)
    out = ageing_schedule_service.review_unbilled(
        _prod_db(), current_user["firm_id"], data.client_id,
        data.reviewed, data.note, actor_id=current_user.get("id"))
    log_event(current_user["firm_id"], "client", data.client_id,
              "unbilled_dues_reviewed",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=out)
    return api_response(True, out)


class RatioExplanationIn(BaseModel):
    """One item (xii) explanation, or its removal. `explanation: null` deletes."""
    client_id: str
    fy: FYLabel
    ratio_key: str
    explanation: Optional[str] = None


class RatioInputsIn(BaseModel):
    """The figures item (xii) needs that the ledger does not hold. `null` puts
    the ratio back into its gap; 0 is a real answer and computes the ratio."""
    client_id: str
    fy: FYLabel
    principal_repaid_paise: Optional[int] = None


@router.get("/schedule-iii/ratios")
def get_schedule_iii_ratios(
    client_id: str = Query(..., description="Required — this is a note to ONE client's balance sheet"),
    fy: Annotated[OptionalFYLabel, Query(description="Financial year label, e.g. 2026-27; defaults to the current FY")] = None,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """
    The eleven Schedule III ratios — Division I, General Instructions,
    Additional Regulatory Information item (xii), as inserted by MCA
    Notification G.S.R. 207(E) dated 24 March 2021.

    Item (xii) requires more than the numbers: the items included in the
    numerator and denominator must be explained, and any change of MORE than
    25% from the preceding year needs its own explanation. So every ratio
    carries both amounts in paise and the words describing them, the preceding
    year is computed rather than left to the CA, and the ratios needing an
    explanation are flagged.

    Two of the eleven are reported as gaps rather than guessed: Debt Service
    Coverage until the principal repaid is recorded (the movement in the
    borrowing balance is drawdowns LESS repayments, and using it overstates
    cover), and Return on Investment where no income account is tagged as
    investment income (a zero would claim the investments earned nothing).

    Amounts are integer paise; ratios are basis points, 10,000 bps = 1.00.
    """
    assert_client_access(current_user, client_id)
    return api_response(True, ratio_analysis_service.ratio_note(
        _reporting_service(current_user), _prod_db(), current_user["firm_id"], client_id, fy))


@router.put("/schedule-iii/ratios/explanation")
def put_schedule_iii_ratio_explanation(
    data: RatioExplanationIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Record (or clear) why a ratio moved more than 25%. Manager+, because it
    is part of the signed disclosure rather than a display preference."""
    assert_client_access(current_user, data.client_id)
    if data.explanation is None:
        out = ratio_analysis_service.delete_explanation(
            _prod_db(), current_user["firm_id"], data.client_id, data.fy, data.ratio_key)
        action = "ratio_explanation_cleared"
    else:
        out = ratio_analysis_service.save_explanation(
            _prod_db(), current_user["firm_id"], data.client_id, data.fy,
            data.ratio_key, data.explanation, actor_id=current_user.get("id"))
        action = "ratio_explanation_recorded"
    log_event(current_user["firm_id"], "client", data.client_id, action,
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=out)
    return api_response(True, out)


@router.put("/schedule-iii/ratios/inputs")
def put_schedule_iii_ratio_inputs(
    data: RatioInputsIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Record the principal repaid on long-term borrowings during the year — the
    denominator half of the Debt Service Coverage Ratio the books cannot
    supply."""
    assert_client_access(current_user, data.client_id)
    out = ratio_analysis_service.save_principal_repaid(
        _prod_db(), current_user["firm_id"], data.client_id, data.fy,
        data.principal_repaid_paise, actor_id=current_user.get("id"))
    log_event(current_user["firm_id"], "client", data.client_id,
              "ratio_inputs_recorded", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=out)
    return api_response(True, out)


@router.get("/schedule-iii/trend")
def get_schedule_iii_trend(
    client_id: str = Query(..., description="Required — a trend is one client's history"),
    years: int = Query(5, ge=2, le=10, description="How many financial years, ending with `to_fy`"),
    to_fy: Annotated[OptionalFYLabel, Query(description="The most recent year, e.g. 2026-27; defaults to the current FY")] = None,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """
    The Schedule III captions and the item (xii) ratios across several financial
    years, with the movement between them.

    NOT A STATUTORY STATEMENT. Schedule III General Instructions para 5 requires
    the corresponding amounts for the IMMEDIATELY PRECEDING period — one
    comparative, which the balance sheet and statement of profit and loss carry.
    Nothing prescribes the form of a five-year trend and this one is unaudited;
    the payload says so on its face, so a reader cannot mistake it for the
    statements.

    Every figure is bucketed by the same functions the statements use, so a
    movement here is a movement in the business rather than a difference in
    method. A year with nothing recorded against it is left out rather than
    shown as zeros, and the response names which years were dropped.

    Amounts are integer paise; ratios are basis points, 10,000 bps = 1.00.
    """
    assert_client_access(current_user, client_id)
    end_fy = to_fy or ist_fy_label()
    ratio_analysis_service.fy_bounds(end_fy)        # validates, 422s if it does not
    from domain.reporting.trend import fy_labels_ending
    fy_labels = fy_labels_ending(years, end_fy)
    return api_response(True, _reporting_service(current_user).multi_year_trend(
        current_user["firm_id"], client_id, fy_labels))


class AccountBudgetIn(BaseModel):
    """One account's budget for one client-year, or its removal.

    `budget_paise: null` DELETES the row. Clearing the box is not the same as
    budgeting nil — see budget_service.clear_budget — so the two cannot share a
    representation, and 0 is a real figure that computes a real variance.
    """
    client_id: str
    fy: FYLabel
    account_id: str
    budget_paise: Optional[int] = None


@router.get("/budgets")
def get_budgets(
    client_id: str = Query(..., description="Budgets are per client, like every other report"),
    fy: Annotated[OptionalFYLabel, Query()] = None,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Budget versus actuals for one client and one financial year.

    The actuals come from `account_period_balances` through
    ReportingService.period_net_by_account — ONE bucket read covering all four
    quarters. `/accounting/budget` used to compute them in the browser with
    four unpaged reads of `journal_lines`, which PostgREST truncates at ~1000
    rows without saying so, and it did that firm-wide across every client's
    accounts at once (ACC-06).

    `client_id` is REQUIRED here, unlike the reporting endpoints that treat its
    absence as "all clients": account_period_balances.client_id is NOT NULL, so
    a firm-wide budget has nothing to be compared against.
    """
    assert_client_access(current_user, client_id)
    out = budget_service.budget_vs_actuals(
        _reporting_service(current_user), current_user["firm_id"], client_id,
        fy or ist_fy_label(), db=_prod_db())
    return api_response(True, out)


@router.put("/budgets")
def put_budget(
    data: AccountBudgetIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Record or clear one account's budget for the year."""
    assert_client_access(current_user, data.client_id)
    if data.budget_paise is None:
        removed = budget_service.clear_budget(
            current_user["firm_id"], data.client_id, data.account_id, data.fy,
            db=_prod_db())
        out = {"account_id": data.account_id, "fy": data.fy, "budget_paise": None,
               "removed": removed}
        action = "account_budget_cleared"
    else:
        out = budget_service.set_budget(
            current_user["firm_id"], data.client_id, data.account_id, data.fy,
            data.budget_paise, actor_id=current_user.get("id"), db=_prod_db())
        action = "account_budget_recorded"
    log_event(current_user["firm_id"], "client", data.client_id, action,
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=out)
    return api_response(True, out)


@router.get("/cash-flow", responses=answers(CashFlow))
def get_cash_flow(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    basis: str = Query("accrual", pattern="^(accrual|cash)$"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """
    Cash Flow Statement — AS-3 (indirect method), Companies Act 2013 Schedule III.
    Operating + Investing + Financing = net cash movement = closing − opening cash
    (guaranteed by double-entry; all integer paise). basis=cash is management
    reporting only (IT Act §145) and never affects GST/ITR filings.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    start_date = query_day(start_date, "start_date")
    end_date = query_day(end_date, "end_date")
    cf = _reporting_service(current_user).cash_flow_statement(
        current_user["firm_id"], client_id, start_date, end_date, basis=basis
    )
    return api_response(True, {**cf, "how_sorted": list(HOW_THE_CASH_IS_SORTED)})


@router.get("/statement-analysis")
async def get_statement_analysis(
    financial_year: Annotated[FYLabel, Query()],
    client_id: Optional[str] = Query(None),
    basis: str = Query("accrual", pattern="^(accrual|cash)$"),
    current_user: dict = Depends(rbac("accounting", "read")),
    _limit: None = Depends(ai_limit("intelligence")),
):
    """
    Short AI-generated narrative plus liquidity/profitability ratios for the
    P&L and Balance Sheet, computed from the SAME reporting engine as every
    other statement (domain/financial_analysis_service.compute_ratios never
    re-derives a money figure — it only aggregates the backend's own paise
    totals). Advisory only, for the CA's own review — never auto-filed or
    submitted anywhere.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    from domain.financial_analysis_service import generate_statement_analysis

    def _fy_range(fy: str) -> tuple[str, str]:
        y = int(fy.split("-")[0])
        return f"{y}-04-01", f"{y + 1}-03-31"

    def _shift_fy(fy: str, delta: int) -> str:
        y = int(fy.split("-")[0]) + delta
        return f"{y}-{str(y + 1)[-2:]}"

    start, end = _fy_range(financial_year)
    prev_fy = _shift_fy(financial_year, -1)
    prev_start, prev_end = _fy_range(prev_fy)

    svc = _reporting_service(current_user)
    firm_id = current_user["firm_id"]
    pl = svc.profit_loss(firm_id, client_id, start, end, basis=basis)
    bs = svc.balance_sheet(firm_id, client_id, end, basis=basis)
    prev_pl = svc.profit_loss(firm_id, client_id, prev_start, prev_end, basis=basis)

    result = await generate_statement_analysis(
        pl, bs, prev_pl, financial_year, prev_fy,
        firm_id=firm_id, user_id=current_user.get("id"))
    return api_response(True, result)
