"""What a client's ledger holds as depreciation for a year, and whether there was anything to depreciate. The movement it is set beside is
`domain/reporting/fixed_asset_movement`'s arithmetic."""
from __future__ import annotations

import logging
from typing import Optional

from domain.accounting import control_accounts
from services.phase2_journal_service import phase2_journal_service

_logger = logging.getLogger("caflow.depreciation_in_the_books")


def _depreciation_balances(db, firm_id: str, client_id: str, account_id: str, fy_start: str, fy_end: str) -> list[dict]:
    """The pre-aggregated monthly rows of the depreciation account for the year (`account_period_balances`)."""
    return (db.table("account_period_balances")
            .select("debit_paise,credit_paise,period_month")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("account_id", account_id)
            .gte("period_month", fy_start).lte("period_month", fy_end)
            .execute().data or [])


def posted_depreciation_paise(db, firm_id: str, client_id: str,
                              fy_start: Optional[str], fy_end: Optional[str]) -> Optional[int]:
    """What was actually POSTED as depreciation in the year, or None.

    THE POINT OF THE CHANGE (FA-05). This figure used to be
    `sum(_annual_depreciation_for_period(a, fy_end_month))` — the THEORETICAL
    full-year charge for every asset on the register, whatever had actually been
    posted, and with no pro-rata for an asset bought in December. A note is a
    disclosure of the books; a charge that need not match anything in the P&L is
    not one. So it is read off the ledger.

    Read from `account_period_balances` (migrations 227/228), which is twelve
    pre-aggregated rows rather than every depreciation journal of the year —
    CLAUDE.md's reporting rule, and the reason that table exists.

    None means the Depreciation Expense account could not be resolved or the
    cache had nothing for the year. The caller reports that as a GAP; a zero
    would be a claim that nothing was charged.
    """
    try:
        account_id = phase2_journal_service._find_account(
            db, firm_id, client_id, "%Depreciation Expense%")
    except Exception:                                             # noqa: BLE001
        return None
    if not account_id or not fy_start or not fy_end:
        return None
    rows = _depreciation_balances(db, firm_id, client_id, account_id, fy_start, fy_end)
    if not rows:
        return None
    # An expense account: debits are the charge, credits are reversals of it.
    return sum(int(r.get("debit_paise") or 0) - int(r.get("credit_paise") or 0)
               for r in rows)


def has_nothing_to_depreciate(db, firm_id: str, client_id: str, fy_start: str, fy_end: str) -> bool:
    """True only when the client has no fixed asset on the register AND the ledger, which was read, has no depreciation for the year.

    `posted_depreciation_paise` answers None both for a Depreciation Expense account that cannot be resolved and for an account with
    nothing posted in the year, and every client's standard chart carries the account, so the second is the commonest "nothing" there
    is: an individual with a small business and no assets reads None. With no register row there is nothing to depreciate and the
    ledger holds no depreciation: the charge is nil, which is a reading and not a failure to read (POST-A-268). The register is the
    owner of "what is there to depreciate", and it is asked here, in the module that owns depreciation.

    Anything else answers False and stays "could not be read": a register row (a charge is expected and has not been posted), a
    posting in the year, and above all a look that FAILS, because not being able to look is never the same as there being nothing to
    find. A deleted register row is not one."""
    try:
        rows = (db.table("fixed_assets").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
                .is_("deleted_at", None).limit(1).execute().data) or []
        if rows:
            return False
        # The chart is asked directly and not through `_find_account`, which raises "not found" for a lookup that FAILED as well as for
        # an account that is not there. An INACTIVE account is looked at too (`_find_account` skips it): postings on one are depreciation
        # in the ledger, and not finding them would call the year nil.
        def chart():
            return db.table("chart_of_accounts").select("id").eq("firm_id", firm_id).or_(f"client_id.eq.{client_id},client_id.is.null")
        accounts = {a["id"] for a in (chart().eq("system_account_key", control_accounts.DEPRECIATION.key).execute().data or [])
                    + (chart().ilike("account_name", control_accounts.DEPRECIATION.pattern).execute().data or [])}
        for account_id in sorted(accounts):
            if _depreciation_balances(db, firm_id, client_id, account_id, fy_start, fy_end):
                return False
        return True
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("nothing-to-depreciate check for %s: %s", client_id, e)
        return False
