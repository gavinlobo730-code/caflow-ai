"""
Year End Financial Statements Service — Schedule III engine.
Generates Balance Sheet and Profit & Loss per Companies Act 2013, Schedule III.

All values in integer paise (BIGINT). Never float.
Balance Sheet must balance: total_assets == total_equity_and_liabilities.
Reference: Companies Act 2013, Schedule III, Part I (Balance Sheet) and Part II (P&L).
"""
import hashlib
import json
import os
from typing import Any, Dict, cast

_USE_MOCK = not os.environ.get("SUPABASE_URL")

# ── Schedule III line codes ───────────────────────────────────────────────────
# Companies Act 2013, Schedule III. The taxonomy itself lives in
# domain/reporting/year_end_lines beside the function that classifies an account
# into it — re-exported here because a dozen modules import these names from
# this service and the names are what they are.
from domain.reporting.year_end_lines import (        # noqa: E402
    BS_ASSET_LINES,
    BS_EQUITY_LIABILITY_LINES,
    CREDIT_NORMAL_LINES as _CREDIT_NORMAL_LINES,
    PL_EXCEPTIONAL_LINES,
    PL_EXPENSE_LINES,
    PL_INCOME_LINES,
    PL_TAX_LINES,
    is_balance_sheet_line,
    normal_balance_for,
    schedule_line_for_account,
)
# CLAUDE.md's reporting rule: no report may fetch rows proportional to
# transaction volume. fetch_all/fetch_all_in are the shared keyset pager —
# see their own module docstring for why keyset and why a short page is the
# only honest end-of-data signal.
from core.db_paging import fetch_all, fetch_all_in          # noqa: E402
from domain.money_sentence import rupee_text


def _mock_statements(client_id: str, firm_id: str, fy_start: str, fy_end: str) -> Dict[str, Any]:
    """
    Return representative mock Schedule III data for dev/test.
    All values in integer paise. Never float.
    """
    balance_sheet: dict[str, Any] = {
        "equity_and_liabilities": {
            line: 0 for line in BS_EQUITY_LIABILITY_LINES
        },
        "assets": {
            line: 0 for line in BS_ASSET_LINES
        },
    }
    profit_loss: dict[str, Any] = {
        "income": {line: 0 for line in PL_INCOME_LINES},
        "expenses": {line: 0 for line in PL_EXPENSE_LINES},
        "profit_before_exceptional_paise": 0,
        "exceptional_items_paise": 0,
        "profit_before_tax_paise": 0,
        "tax_expense_paise": 0,
        "profit_after_tax_paise": 0,
    }

    # Representative mock values (integer paise). These figures are chosen so
    # the sheet BALANCES, which it previously did not: share capital 1,00,000 +
    # reserves 50,000 + payables 25,000 + borrowings 30,000 + other 5,000 came
    # to 2,10,000 against assets of 2,10,000, and then a mock PAT of 62,000 was
    # added to reserves without any asset to match it — so mock mode served an
    # is_balanced=False balance sheet and, unlike the real path, never
    # validated, so nothing ever said so. Dev, demo and every test that runs
    # without SUPABASE_URL saw it.
    #
    # Now the assets carry the year's profit too: the 62,000 earned is held as
    # cash, so cash_and_bank is 50,000 + 62,000.
    balance_sheet["equity_and_liabilities"]["share_capital"]         = 100_000_00  # 1,00,000 rupees in paise
    balance_sheet["equity_and_liabilities"]["reserves_and_surplus"]  = 50_000_00
    balance_sheet["equity_and_liabilities"]["trade_payables"]        = 25_000_00
    balance_sheet["equity_and_liabilities"]["short_term_borrowings"] = 30_000_00
    balance_sheet["equity_and_liabilities"]["other_current_liabilities"] = 5_000_00

    balance_sheet["assets"]["tangible_assets"]         = 80_000_00
    balance_sheet["assets"]["trade_receivables"]       = 60_000_00
    balance_sheet["assets"]["cash_and_bank"]           = 50_000_00
    balance_sheet["assets"]["inventories"]             = 20_000_00

    # The surplus already on the books before this year — the mock's own
    # brought-forward figure, held in the 50,000 of reserves seeded above.
    surplus_brought_forward = 50_000_00

    profit_loss["income"]["revenue_from_operations"] = 200_000_00
    profit_loss["income"]["other_income"]            = 5_000_00
    profit_loss["expenses"]["employee_benefit_expense"]      = 80_000_00
    profit_loss["expenses"]["other_expenses"]                = 50_000_00
    profit_loss["expenses"]["depreciation_and_amortisation"] = 10_000_00
    profit_loss["expenses"]["finance_costs"]                 = 3_000_00

    total_income   = sum(profit_loss["income"].values())
    total_expenses = sum(profit_loss["expenses"].values())
    pbt  = total_income - total_expenses
    # Mock mode mirrors the real path: the charge is whatever is provided for,
    # and nothing is provided for here. See the long note in
    # generate_financial_statements — a flat percentage of book profit is not
    # a tax computation under any Indian rate.
    tax  = 0
    pat  = pbt - tax

    profit_loss["profit_before_exceptional_paise"] = pbt   # the sample books hold no exceptional item
    profit_loss["profit_before_tax_paise"] = pbt
    profit_loss["tax_expense_paise"]       = tax
    profit_loss["profit_after_tax_paise"]  = pat

    # The year's profit lands in reserves AND in the asset that holds it. Only
    # the first half used to happen, which is what unbalanced the mock.
    balance_sheet["equity_and_liabilities"]["reserves_and_surplus"] += pat
    balance_sheet["assets"]["cash_and_bank"] += pat

    # Compute totals (all integer paise)
    total_equity_liabilities = sum(balance_sheet["equity_and_liabilities"].values())
    total_assets             = sum(balance_sheet["assets"].values())

    # Build trial balance for hashing
    raw_balances = {
        **{f"el_{k}": v for k, v in balance_sheet["equity_and_liabilities"].items()},
        **{f"a_{k}": v  for k, v in balance_sheet["assets"].items()},
    }

    return {
        "balance_sheet": {
            **balance_sheet,
            "total_equity_and_liabilities_paise": total_equity_liabilities,
            "total_assets_paise":                 total_assets,
            "is_balanced":                        total_equity_liabilities == total_assets,
            "surplus_brought_forward_paise": surplus_brought_forward,
            "profit_for_the_year_paise":     pat,
            "surplus_carried_forward_paise": surplus_brought_forward + pat,
        },
        "profit_loss":          profit_loss,
        # Mock mode returns the same SHAPE as the real path, key for key. It
        # used to omit "comparatives" entirely; both current readers reach for
        # it defensively (.get / ?? null) so nothing crashed, but a mock whose
        # shape differs from production is a mock that hides the bugs it exists
        # to surface. There is no preceding period to invent here, and
        # Schedule III para 5 excepts the first statements after
        # incorporation — so it is an explicit None, not a column of zeros.
        "comparatives":         None,
        # No ledger to inspect in mock mode, so nothing that looks like a
        # hand-posted close. Present so the shape matches the real path —
        # test_mock_mode_returns_the_same_shape_as_the_real_path.
        "closing_entry_dates":  [],
        # Schedule III para 4 applies to the mock statements too — a demo that
        # presents to the rupee shows a presentation the statute no longer
        # permits. Struck by the same helper as the real path, so the two
        # cannot drift.
        "rounding": _rounding_block(
            total_income,
            None,
            {
                "bs_eq_lib": balance_sheet["equity_and_liabilities"],
                "bs_assets": balance_sheet["assets"],
                "pl_income": profit_loss["income"],
                "pl_expense": profit_loss["expenses"],
                "total_eq_lib": total_equity_liabilities,
                "total_assets": total_assets,
                "total_income": total_income,
                "total_expense": total_expenses,
                "before_exceptional": pbt, "exceptional": 0,
                "pbt": pbt, "tax": tax, "pat": pat,
                "surplus_brought_forward": surplus_brought_forward,
                "surplus_carried_forward": surplus_brought_forward + pat,
            },
            None,
        ),
        "trial_balance_hash":   compute_trial_balance_hash(raw_balances),
        "fy_start":             fy_start,
        "fy_end":               fy_end,
        "client_id":            client_id,
        "firm_id":              firm_id,
    }


def _closing_entries_in(raw_lines: list, mapping_lookup: dict,
                        settled_pl_accounts: set) -> list:
    """Posted entries in this window that look like a CLOSING or appropriation
    journal — every line lands on either a Profit & Loss account or an equity
    account, with at least one of each.

    Why this is reported and NOT excluded. A closing entry is dated at the year
    end, so it falls INSIDE that year's own P&L window and cancels the revenue
    and expenses it closes: a firm that closes its books by hand gets a nil
    Statement of Profit and Loss for that year, while the Balance Sheet stays
    correct and nothing raises. That is a silent wrong number, and it is why
    this is surfaced.

    It is not silently netted out instead, because the shape below is a
    heuristic and no field on journal_entries marks a close (entry_type is
    CHECK-constrained to Sales/Purchase/Payment/Receipt/Journal/Contra/Opening
    by migration 003, none of which means "closing"). A heuristic that misfires
    would delete a real transaction from the P&L and report a plausible figure
    instead of an obviously nil one — the worse failure of the two. Excluding
    them properly means marking them at the point they are posted, which is a
    schema change and a CA-facing affordance, not a guess made at read time.

    settled_pl_accounts is what keeps this off ordinary partnership entries.
    Shape alone is NOT enough: "Dr Partners' Remuneration / Cr Partner's
    Current Account" and "Dr Interest on Partner's Capital / Cr Partner's
    Capital" both put a Profit & Loss leg against an equity leg and nothing
    else, and a partnership or LLP posts them every year — flagging those would
    tell a CA their P&L is suspect when it is fine. What distinguishes a close
    is not which accounts it touches but its EFFECT: a close brings the
    accounts it closes to nil, so every Profit & Loss account the entry touches
    must have a cumulative balance of zero as at the period end. Remuneration
    leaves the expense account carrying a balance, so it never qualifies.

    The rule fails SAFE. An account closed in one year and traded again later
    carries a balance again, so an older close stops being recognised rather
    than a live transaction being wrongly named one.
    """
    by_entry: dict = {}
    for line in raw_lines:
        entry = line.get("journal_entries") or {}
        key = (entry.get("entry_date"), line.get("journal_entry_id"))
        by_entry.setdefault(key, []).append(line)

    found = []
    for (entry_date, _eid), entry_lines in by_entry.items():
        has_pl = has_equity = False
        for line in entry_lines:
            mapping = mapping_lookup.get(line["account_id"])
            schedule_line = mapping["schedule_line"] if mapping else "other_current_assets"
            if schedule_line in PL_INCOME_LINES or schedule_line in PL_EXPENSE_LINES \
                    or schedule_line in PL_TAX_LINES or schedule_line in PL_EXCEPTIONAL_LINES:
                if line["account_id"] not in settled_pl_accounts:
                    # This account still carries a balance, so whatever this
                    # entry did, it did not close it.
                    has_pl = has_equity = False
                    break
                has_pl = True
            elif schedule_line in ("reserves_and_surplus", "share_capital"):
                has_equity = True
            else:
                # Any asset or liability leg means this is an ordinary
                # transaction, not a close.
                has_pl = has_equity = False
                break
        if has_pl and has_equity:
            found.append(entry_date)
    return sorted(set(found))


def _rounding_block(total_income_paise: int, requested_unit, cur, prior) -> dict:
    """The Schedule III para 4 presentation unit, and the statements rounded to
    it.

    Rounding is MANDATORY since the 24 March 2021 amendment — "may be rounded
    off" became "shall" — and the least coarse unit the statute offers is the
    nearest hundred, so presenting figures to the rupee (which is what the PDF
    did) is no longer one of the choices.

    A unit the CA asks for is honoured only if para 4 permits it for this total
    income; an impermissible one is REFUSED rather than quietly swapped, because
    silently presenting in a different unit from the one requested is how a
    statement ends up captioned wrongly.

    The proviso — "once a unit of measurement is used, it shall be used
    uniformly in the Financial Statements" — is why one unit is chosen here and
    handed to every section, including the comparative period. Rounding the
    comparative to its own year's unit would put two scales in one table.
    """
    from domain.reporting.schedule_iii import (
        ROUNDING_LABELS, default_rounding_unit, permitted_rounding_units,
        round_section, round_to_unit,
    )

    permitted = permitted_rounding_units(total_income_paise)
    if requested_unit is None:
        unit = default_rounding_unit(total_income_paise)
    elif requested_unit in permitted:
        unit = requested_unit
    else:
        raise ValueError(
            f"Schedule III General Instructions para 4 does not permit rounding "
            f"to {requested_unit!r} at a total income of {rupee_text(total_income_paise)}; "
            f"permitted units are {permitted}."
        )

    def _period(st: dict) -> dict:
        return {
            "balance_sheet": {
                "equity_and_liabilities": round_section(st["bs_eq_lib"], unit),
                "assets":                 round_section(st["bs_assets"], unit),
                "total_equity_and_liabilities": round_to_unit(st["total_eq_lib"], unit),
                "total_assets":                 round_to_unit(st["total_assets"], unit),
                "surplus_brought_forward": round_to_unit(st["surplus_brought_forward"], unit),
                "profit_for_the_year":     round_to_unit(st["pat"], unit),
                "surplus_carried_forward": round_to_unit(st["surplus_carried_forward"], unit),
            },
            "profit_loss": {
                "income":         round_section(st["pl_income"], unit),
                "expenses":       round_section(st["pl_expense"], unit),
                "total_income":   round_to_unit(st["total_income"], unit),
                "total_expense":  round_to_unit(st["total_expense"], unit),
                "profit_before_exceptional": round_to_unit(st["before_exceptional"], unit),
                "exceptional_items": round_to_unit(st["exceptional"], unit),
                "profit_before_tax": round_to_unit(st["pbt"], unit),
                "tax_expense":       round_to_unit(st["tax"], unit),
                "profit_after_tax":  round_to_unit(st["pat"], unit),
            },
        }

    return {
        "unit": unit,
        "label": ROUNDING_LABELS[unit],
        "permitted_units": permitted,
        "total_income_paise": total_income_paise,
        "current": _period(cur),
        "comparative": None if prior is None else _period(prior),
    }


def _exceptional(balances: Dict[str, int]) -> int:
    """The exceptional items among one period's line balances: a charge is positive, a gain negative (Part II, VI)."""
    return sum(balances.get(line, 0) for line in PL_EXCEPTIONAL_LINES)


def _prior_period(fy_start: str, fy_end: str) -> tuple[str, str]:
    """The immediately preceding reporting period, as ISO dates.

    Derived by shifting both ends back one year rather than assuming an
    April-to-March window, so a client on a non-standard first period still
    gets the period that actually precedes it.
    """
    from datetime import date as _date

    def _shift(iso: str) -> str:
        d = _date.fromisoformat(str(iso)[:10])
        try:
            return d.replace(year=d.year - 1).isoformat()
        except ValueError:
            # 29 February: the preceding year has no such day.
            return d.replace(year=d.year - 1, day=28).isoformat()

    return _shift(fy_start), _shift(fy_end)


def _balances_to(*, supabase: Any, client_id: str, firm_id: str, fy_end: str) -> list:
    """Every monthly balance of the client up to the year's end, account by account."""
    # ── 1. Read pre-aggregated monthly balances, not the ledger's own lines ──
    #
    # This used to keyset-page EVERY posted journal_lines row up to fy_end,
    # with an embedded journal_entries!inner(...) join, then aggregate the
    # four windows below in Python — a read proportional to the CLIENT'S
    # WHOLE POSTED HISTORY, not to the size of the handful of totals this
    # step produces. Measured against a client with ~33,000 posted lines:
    # ~34 sequential Singapore-to-Mumbai round trips and 100+ seconds,
    # aborted client-side with no retry — exactly the CLAUDE.md rule this
    # broke: "No report may fetch rows proportional to transaction volume."
    # generate_financial_statements is the ONLY implementation behind the
    # live statements screen, the snapshot, notes auto-generate, all three
    # exports and the MCA filing demo, so this one function blocked every
    # year-end output for any client with real volume.
    #
    # account_period_balances (migrations 227/228) is the same pre-aggregated
    # per-account, per-CALENDAR-MONTH table routers/year_end_statements.py's
    # schedules endpoint already reads for exactly this reason — read that
    # code first, it is the established pattern this follows. One query,
    # bounded by ACCOUNTS x MONTHS rather than by transaction count, filtered
    # to firm+client and everything posted on or before fy_end; the four
    # windows below split that single result by period_month in Python
    # rather than by four more round trips. Its triggers are additive-only
    # over POSTED, non-deleted lines — the same is_posted/deleted_at filter
    # the deleted per-line fetch applied — and a manual journal's edit or
    # discard REBUILDS it and asserts no drift (migrations 266/275/276), so
    # it is exact for the same reason the schedules endpoint already trusts
    # it, not an approximation.
    #
    # period_month is entry_date truncated to the CALENDAR month, so summing
    # it against fy_start/fy_end by simple comparison is only exact when both
    # fall on month boundaries. Every real caller's fy_start/fy_end come from
    # routers/year_end.py's _parse_financial_year, which always returns
    # 1 April / 31 March — so that holds for every engagement this function
    # is ever actually called for.
    def _fetch_balances() -> list:
        def make_query():
            return (
                supabase
                .table("account_period_balances")
                .select("id, account_id, period_month, debit_paise, credit_paise")
                .eq("firm_id", firm_id)
                .eq("client_id", client_id)
                .lte("period_month", fy_end)
            )
        return fetch_all(
            make_query, key="id",
            label="year_end_financial_service.account_period_balances")

    all_balances = _fetch_balances()          # every bucket <= fy_end
    return all_balances


def _totals(rows: list) -> tuple[Dict[str, int], Dict[str, int]]:
    debit_totals: Dict[str, int] = {}
    credit_totals: Dict[str, int] = {}
    for row in rows:
        acct = row["account_id"]
        debit_totals[acct] = debit_totals.get(acct, 0) + int(row["debit_paise"] or 0)
        credit_totals[acct] = credit_totals.get(acct, 0) + int(row["credit_paise"] or 0)
    return debit_totals, credit_totals


def _schedule_lines(*, supabase: Any, firm_id: str, all_account_ids: set[str]) -> dict[str, dict]:
    """The Schedule III line of every account with a posting: what the firm recorded for it, and for the rest what the account itself says."""
    # ── 3. Decide each account's schedule line ───────────────────────────────
    #
    # A ROW IN account_group_mappings IS AN OVERRIDE, NOT THE ONLY SOURCE.
    #
    # This step used to read that table and nothing else, and send every
    # account it did not find to `other_current_assets`. Measured on
    # production, the table holds ZERO rows — it is written only by a GET on
    # routers/year_end_mappings that no screen has ever called — so EVERY
    # account took that branch. Both sides of the Balance Sheet then came to
    # Σ(debit − credit) over the whole ledger, which for a balanced ledger is
    # nil: total assets 0, total equity and liabilities 0, revenue 0, every
    # expense 0, and the `total_assets == total_equity_and_liabilities` check
    # at the end of this function PASSING. A Balance Sheet of zeros that
    # certifies it balances is the worst shape a wrong number can take, because
    # the one guard that exists confirms it.
    #
    # The line is now DERIVED from the account itself —
    # domain/reporting/year_end_lines.schedule_line_for_account, the same
    # function the mappings router uses and the same Schedule III vocabulary
    # the live Balance Sheet classifies with — and a stored mapping row
    # overrides it where a firm has recorded one. So the CA's own
    # `schedule_iii_mapping`, which production HAS on 50 accounts, reaches the
    # year-end statements instead of being ignored for want of a cache nobody
    # filled.
    #
    # chart_of_accounts, NOT the `accounts` view: the view is `SELECT *` frozen
    # at migration 016 and does not carry `schedule_iii_mapping` (migration
    # 057). Reading it would silently drop the CA's decision — the same defect
    # by a different route. Rows here are bounded by the number of ACCOUNTS,
    # not by transaction volume, so this obeys the reporting rule.
    mappings_res = (
        supabase
        .table("account_group_mappings")
        .select("account_id, schedule_line, normal_balance")
        .eq("firm_id", firm_id)
        .execute()
    )
    mapping_lookup: Dict[str, dict] = {
        m["account_id"]: m for m in (mappings_res.data or [])
    }

    unmapped = [a for a in all_account_ids if a not in mapping_lookup]
    if unmapped:
        accounts_res = (
            supabase
            .table("chart_of_accounts")
            .select("id, account_type, account_subtype, schedule_iii_mapping")
            .eq("firm_id", firm_id)
            .in_("id", unmapped)
            .execute()
        )
        for acct in (accounts_res.data or []):
            # A STORED ROW WINS IN CODE, not merely because the query above
            # filtered it out. The `.in_(unmapped)` filter and this check say
            # the same thing, and only one of them is still true if somebody
            # later widens the query to fetch the whole chart in one go.
            if acct["id"] in mapping_lookup:
                continue
            line = schedule_line_for_account(
                acct.get("account_type"), acct.get("account_subtype"),
                acct.get("schedule_iii_mapping"))
            mapping_lookup[acct["id"]] = {
                "account_id":     acct["id"],
                "schedule_line":  line,
                "normal_balance": normal_balance_for(line),
                "derived":        True,
            }
    return mapping_lookup


def _lines_of_a_possible_close(
        *, supabase: Any, client_id: str, firm_id: str, fy_start: str, fy_end: str, all_account_ids: set[str], mapping_lookup: dict[str, dict]
) -> list:
    """Every line of the year's entries that touch an equity account: the only ones that can be a hand-posted close."""
    # ── 3b. Closing-entry candidates — the one place this still needs LINES ──
    #
    # account_period_balances is a per-account, per-month total; it cannot
    # say which ENTRY a rupee came from, and _closing_entries_in needs entry
    # groupings (every line on one journal_entry_id) to tell a hand-posted
    # close from an ordinary transaction. It does NOT need the whole year's
    # lines to do that: by _closing_entries_in's own test, a close must carry
    # at least one EQUITY leg (reserves_and_surplus or share_capital), so
    # every entry that could possibly qualify is found by asking only for
    # lines on an equity account dated inside this year — bounded by how
    # often a client's equity accounts are posted to (a capital contribution,
    # a hand-posted close), never by the ledger's transaction count — and
    # only THOSE entries' full lines are then re-fetched to run the
    # heuristic. Two small, answer-sized reads stand in for the one that used
    # to replay the whole year to find a handful of dates.
    equity_account_ids = sorted({
        acct_id for acct_id in all_account_ids
        if (mapping_lookup.get(acct_id) or {}).get("schedule_line")
           in ("reserves_and_surplus", "share_capital")
    })

    def _closing_candidate_lines() -> list:
        if not equity_account_ids:
            return []

        def _candidates_query():
            return (
                supabase
                .table("journal_lines")
                .select(
                    "id, journal_entry_id, account_id, "
                    "journal_entries!inner(client_id, firm_id, entry_date, "
                    "is_posted, deleted_at)"
                )
                .eq("journal_entries.client_id", client_id)
                .eq("journal_entries.firm_id", firm_id)
                .eq("journal_entries.is_posted", True)
                .is_("journal_entries.deleted_at", "null")
                .gte("journal_entries.entry_date", fy_start)
                .lte("journal_entries.entry_date", fy_end)
            )

        candidate_rows = fetch_all_in(
            _candidates_query, "account_id", equity_account_ids, key="id",
            label="year_end_financial_service.closing_candidates")
        entry_ids = {r["journal_entry_id"] for r in candidate_rows}
        if not entry_ids:
            return []

        # Re-fetch the CANDIDATE entries' full lines — every account they
        # touch, not only the equity leg that found them — because
        # _closing_entries_in has to see the whole entry to tell a close
        # (every leg is P&L or equity) from an entry that merely touches
        # equity alongside an asset or liability.
        def _full_lines_query():
            return (
                supabase
                .table("journal_lines")
                .select(
                    "id, journal_entry_id, account_id, "
                    "journal_entries!inner(client_id, firm_id, entry_date, "
                    "is_posted, deleted_at)"
                )
                .eq("journal_entries.client_id", client_id)
                .eq("journal_entries.firm_id", firm_id)
                .eq("journal_entries.is_posted", True)
                .is_("journal_entries.deleted_at", "null")
            )

        return fetch_all_in(
            _full_lines_query, "journal_entry_id", entry_ids, key="id",
            label="year_end_financial_service.closing_candidate_lines")

    closing_candidate_lines = _closing_candidate_lines()
    return closing_candidate_lines


# ── 5. Build structured Schedule III output ──────────────────────────────
# One period's statement, so the comparative column is produced by this
# same function on the same rules.
def _statement(sb, sb_cumulative):
    bs_eq_lib = {line: sb.get(line, 0) for line in BS_EQUITY_LIABILITY_LINES}
    bs_assets  = {line: sb.get(line, 0) for line in BS_ASSET_LINES}
    pl_income  = {line: sb.get(line, 0) for line in PL_INCOME_LINES}
    pl_expense = {line: sb.get(line, 0) for line in PL_EXPENSE_LINES}

    total_eq_lib  = sum(bs_eq_lib.values())   # integer paise
    total_assets  = sum(bs_assets.values())   # integer paise
    total_income  = sum(pl_income.values())   # integer paise
    total_expense = sum(pl_expense.values())  # integer paise

    # Part II, V to VII: the exceptional items come off after the expenses and before the tax (POST-C-151). A charge is positive.
    pbt = total_income - total_expense - _exceptional(sb)   # integer paise

    # THE TAX CHARGE IS READ, NEVER INVENTED.
    #
    # This used to be `tax = max(0, pbt * 25 // 100)` — a flat 25% with no
    # basis in any statute. No Indian rate is 25% of book profit: a company
    # pays 30%, or 22% under §115BAA, or 15% under §115BAB, each plus
    # surcharge and 4% cess, with MAT under §115JB where applicable; a
    # proprietorship's profit is taxed in the PROPRIETOR's hands at individual
    # slabs and is not a charge on the business at all. And because the figure
    # was struck from BOOK profit it carried none of the disallowances,
    # depreciation differences or regime choices that produce a real one.
    #
    # It corrupted more than its own line. PAT flows into reserves below, so
    # the balance sheet's equity inherited the invention — and any real tax
    # provision already sitting in the GL was mapped to other_expenses, so it
    # reduced PBT as an operating cost and was then taxed again at 25%.
    #
    # Schedule III Part II item VII wants "Tax expense: (1) Current tax
    # (2) Deferred tax". For a company that has provided for tax, that is a
    # posted GL figure, so it is read from the ledger like every other line.
    # Where nothing is mapped the charge is nil and the note below says so —
    # a stated nil a CA can act on, rather than a plausible number they cannot
    # tell from a real one.
    pl_tax = {line: sb.get(line, 0) for line in PL_TAX_LINES}
    tax = sum(pl_tax.values())                # integer paise
    pat = pbt - tax                           # integer paise

    # ── The surplus carried into equity is CUMULATIVE, not this year's ───
    #
    # This used to add `pat` — the CURRENT year's profit alone. Every
    # balance-sheet line is struck cumulatively (§2 above picks the
    # cumulative window for them), so assets and liabilities carried every
    # prior year's postings while equity carried only the latest year's
    # profit. Every entry that reaches the GL is balanced, so over every
    # line up to fy_end:
    #
    #     A = L + [ I - E - X ]  =  L + PAT(<= fy_end)
    #
    # while the statement reported L + PAT(this year). The sheet was
    # therefore out by PAT(< fy_start) — the sum of EVERY prior period's
    # profit after tax, accumulating year on year — and the ValueError
    # below fired. A client's second year of trading could not produce
    # financial statements at all: HTTP 422 from the statements endpoint,
    # the snapshot, the PDF and the audit pack alike.
    #
    # Schedule III, Division I, Part I wants exactly the cumulative figure.
    # "Reserves and Surplus" carries the sub-head "Surplus, i.e., balance
    # in Statement of Profit and Loss", and a balance is what has
    # accumulated, not what one year added. So the old line was wrong on
    # the statute's own terms before it was wrong arithmetically.
    #
    # DERIVING this rather than posting a closing journal into the GL is
    # deliberate, and it is what the other reporting engine already does
    # (domain/reporting/builders.balance_sheet computes net profit from the
    # same cumulative line set it uses for assets and injects a synthetic
    # equity row, which is why that engine never had this bug). Deriving is
    # also SELF-CORRECTING for a firm that posts its own closing entries by
    # hand: such an entry debits income by I_c, credits expenses by E_c and
    # credits an equity account by P = I_c - E_c, so cumulative PAT falls by
    # exactly P at the moment posted equity rises by exactly P. The total is
    # invariant, which is why there is no double count — the objection that
    # kept this unfixed. test_a_manually_posted_closing_entry_is_not_double_counted
    # pins it.
    cum_income = sum(sb_cumulative.get(line, 0) for line in PL_INCOME_LINES)
    cum_expense = sum(sb_cumulative.get(line, 0) for line in PL_EXPENSE_LINES)
    cum_tax = sum(sb_cumulative.get(line, 0) for line in PL_TAX_LINES)
    cumulative_pat = cum_income - cum_expense - _exceptional(sb_cumulative) - cum_tax   # integer paise

    bs_eq_lib["reserves_and_surplus"] = (
        bs_eq_lib.get("reserves_and_surplus", 0) + cumulative_pat)
    total_eq_lib += cumulative_pat
    closing_reserves = bs_eq_lib["reserves_and_surplus"]

    return {
        "bs_eq_lib": bs_eq_lib, "bs_assets": bs_assets,
        "pl_income": pl_income, "pl_expense": pl_expense, "pl_tax": pl_tax,
        "total_eq_lib": total_eq_lib, "total_assets": total_assets,
        "total_income": total_income, "total_expense": total_expense,
        "before_exceptional": total_income - total_expense, "exceptional": _exceptional(sb),
        "pbt": pbt, "tax": tax, "pat": pat,
        # The movement, so the equity figure is auditable rather than a
        # single number a CA has to take on trust. Schedule III's Reserves
        # and Surplus note is written in exactly this shape: opening
        # balance, add profit for the period, closing balance.
        #
        # Struck from the reserves figure ACTUALLY SHOWN, not from
        # cumulative_pat. For a firm that has closed its own books,
        # cumulative profit is nil — the close moved it into a posted
        # equity account — while reserves carries the whole surplus. Taking
        # the closing figure from cumulative_pat therefore printed
        # "0 + 0 = 0" beside a reserves line of 20,000: a note that does
        # not tie to the face of the balance sheet, which is worse than no
        # note. Carried forward is the line above; brought forward is what
        # it was before this year's profit.
        "surplus_brought_forward": closing_reserves - pat,
        "surplus_carried_forward": closing_reserves,
    }


def _comparatives(*, prior: Any | None, prior_fy_end: str, prior_fy_start: str) -> dict | None:
    """The preceding period as the statements carry it, or None where there was none (the first statements after incorporation)."""
    return None if prior is None else {
        "fy_start": prior_fy_start,
        "fy_end":   prior_fy_end,
        "balance_sheet": {
            "equity_and_liabilities": prior["bs_eq_lib"],
            "assets":                 prior["bs_assets"],
            "total_equity_and_liabilities_paise": prior["total_eq_lib"],
            "total_assets_paise":                 prior["total_assets"],
            "surplus_brought_forward_paise": prior["surplus_brought_forward"],
            "profit_for_the_year_paise":     prior["pat"],
            "surplus_carried_forward_paise": prior["surplus_carried_forward"],
            # Reported, never raised on: a preceding period that does not
            # balance is a fact about history the CA needs to see, and
            # refusing to render the CURRENT year over it would withhold
            # the statements they came for.
            "is_balanced": abs(prior["total_assets"] - prior["total_eq_lib"]) <= 1,
        },
        "profit_loss": {
            "income":                  prior["pl_income"],
            "expenses":                prior["pl_expense"],
            "total_income_paise":      prior["total_income"],
            "total_expense_paise":     prior["total_expense"],
            "profit_before_exceptional_paise": prior["before_exceptional"],
            "exceptional_items_paise": prior["exceptional"],
            "profit_before_tax_paise": prior["pbt"],
            "current_tax_paise":       prior["pl_tax"].get("current_tax", 0),
            "deferred_tax_paise":      prior["pl_tax"].get("deferred_tax", 0),
            "tax_expense_paise":       prior["tax"],
            "tax_expense_is_provided": prior["tax"] != 0,
            "profit_after_tax_paise":  prior["pat"],
        },
    }


def generate_financial_statements(
    supabase,
    client_id: str,
    firm_id: str,
    fy_start: str,
    fy_end: str,
    rounding_unit: str | None = None,
    *,
    with_accounts: bool = False,
) -> Dict[str, Any]:
    """
    Generate Schedule III financial statements from the General Ledger.
    Companies Act 2013, Schedule III, Parts I and II.

    All values returned in integer paise. Never float.
    Reconciles with Trial Balance — raises ValueError if BS does not balance
    (within 1 paise tolerance for rounding guards).

    Steps:
    1. Read account_period_balances (pre-aggregated per account per month) for
       this client+firm, bounded by accounts x months, never by transaction
       count.
    2. Aggregate balance per account_id (integer paise), per window.
    3. Apply account_group_mappings (firm_id + account_id → schedule_line).
    4. Aggregate by schedule_line.
    5. Validate: total_assets == total_equity_and_liabilities (1 paise tolerance).
    """
    if _USE_MOCK:
        return _mock_statements(client_id, firm_id, fy_start, fy_end)

    all_balances = _balances_to(supabase=supabase, client_id=client_id, firm_id=firm_id, fy_end=fy_end)

    prior_fy_start, prior_fy_end = _prior_period(fy_start, fy_end)

    def _bucket_month(row: dict) -> str:
        return str(row.get("period_month") or "")[:10]

    # Four windows, two per period. A Balance Sheet is CUMULATIVE to its
    # period end; a P&L is WINDOWED to its own year — the F10 rule, made on
    # the monthly buckets now rather than on the ledger's own rows.
    fy_window_balances = [r for r in all_balances if _bucket_month(r) >= fy_start]
    prior_window_balances = [r for r in all_balances
                             if prior_fy_start <= _bucket_month(r) <= prior_fy_end]
    prior_cumulative_balances = [r for r in all_balances
                                 if _bucket_month(r) <= prior_fy_end]

    # Schedule III excepts "the first Financial Statements laid before the
    # Company after incorporation". With no bucket on or before the
    # preceding period's end there IS no such period, and a column of zeros
    # would assert one that was nil — a different and false claim. The
    # comparatives are omitted instead.
    has_prior_period = bool(prior_cumulative_balances)

    # ── 2. Aggregate integer paise balance per account_id, per window ───────
    # All arithmetic in integer paise — never float. account_period_balances
    # is itself a sum of the posted lines, so summing it here is associative
    # with summing the lines directly: these totals are identical to what the
    # deleted per-line replay produced — pinned by
    # test_a_monthly_preaggregate_matches_the_per_line_replay_it_replaces.
    fy_debit_totals, fy_credit_totals = _totals(fy_window_balances)
    cum_debit_totals, cum_credit_totals = _totals(all_balances)
    pr_fy_debit, pr_fy_credit = _totals(prior_window_balances)
    pr_cum_debit, pr_cum_credit = _totals(prior_cumulative_balances)

    # Every account with ANY posted activity <= fy_end is a key of the
    # cumulative totals (_totals sets both dicts' keys even where one side is
    # zero), and every other window is a date-bounded SUBSET of that same
    # range — so the cumulative pair alone already carries every account id
    # any window could contribute.
    all_account_ids = set(cum_debit_totals) | set(cum_credit_totals)

    mapping_lookup = _schedule_lines(supabase=supabase, firm_id=firm_id, all_account_ids=all_account_ids)

    closing_candidate_lines = _lines_of_a_possible_close(
        supabase=supabase, client_id=client_id, firm_id=firm_id, fy_start=fy_start, fy_end=fy_end, all_account_ids=all_account_ids,
        mapping_lookup=mapping_lookup)

    # ── 4. Aggregate by schedule_line (integer paise) ────────────────────────
    # One period's aggregation, so the PRECEDING period is computed by the
    # same code rather than a second implementation of the same rules. Two
    # implementations of a statutory format drift, and a comparative column
    # is only readable beside the current one if both are struck identically.
    def _aggregate(bs_dr, bs_cr, pl_dr, pl_cr):
        schedule_balances: Dict[str, int] = {}
        raw_balances: Dict[str, int] = {}

        for acct_id in all_account_ids:
            mapping = mapping_lookup.get(acct_id)
            if not mapping:
                # Step 3 gives EVERY account id a mapping, stored or derived,
                # so reaching here means the id has no chart_of_accounts row in
                # this firm at all — a journal line against a foreign or
                # deleted account. other_current_assets keeps it on the balance
                # sheet so the statement still foots and the figure is visible
                # rather than dropped.
                schedule_line  = "other_current_assets"
                normal_balance = "debit"
            else:
                schedule_line  = mapping["schedule_line"]
                normal_balance = mapping.get("normal_balance", "debit")

            if is_balance_sheet_line(schedule_line):
                dr = bs_dr.get(acct_id, 0)
                cr = bs_cr.get(acct_id, 0)
            else:
                dr = pl_dr.get(acct_id, 0)
                cr = pl_cr.get(acct_id, 0)

            # Compute balance using normal balance convention (integer paise)
            if normal_balance == "credit" or schedule_line in _CREDIT_NORMAL_LINES:
                # Liabilities / income / equity: balance = credit - debit
                balance = cr - dr
            else:
                # Assets / expenses: balance = debit - credit
                balance = dr - cr

            schedule_balances[schedule_line] = schedule_balances.get(schedule_line, 0) + balance
            raw_balances[acct_id] = balance

        return schedule_balances, raw_balances

    schedule_balances, raw_balances = _aggregate(
        cum_debit_totals, cum_credit_totals, fy_debit_totals, fy_credit_totals)

    # The same aggregation with the CUMULATIVE window on BOTH sides, so the P&L
    # lines come back accumulated to fy_end instead of windowed to this year.
    # That is what the surplus carried into equity is struck from — see
    # _statement below. It reuses the totals already computed above, so it
    # costs no extra ledger read; test_one_ledger_read_serves_both_periods
    # still passes.
    cumulative_balances, _cum_raw = _aggregate(
        cum_debit_totals, cum_credit_totals, cum_debit_totals, cum_credit_totals)

    # Entries inside this year's window that look like a hand-posted close.
    # Reported, never netted out — see _closing_entries_in.
    #
    # A Profit & Loss account is "settled" when its cumulative balance at the
    # period end is nil, which is what a close does to the accounts it closes.
    # Computed from the totals already to hand, so no extra ledger read.
    settled_pl_accounts = {
        acct for acct in all_account_ids
        if cum_debit_totals.get(acct, 0) == cum_credit_totals.get(acct, 0)
    }
    closing_dates = _closing_entries_in(
        closing_candidate_lines, mapping_lookup, settled_pl_accounts)

    cur = _statement(schedule_balances, cumulative_balances)
    bs_eq_lib, bs_assets = cur["bs_eq_lib"], cur["bs_assets"]
    pl_income, pl_expense, pl_tax = cur["pl_income"], cur["pl_expense"], cur["pl_tax"]
    total_eq_lib, total_assets = cur["total_eq_lib"], cur["total_assets"]
    total_income, total_expense = cur["total_income"], cur["total_expense"]
    pbt, tax, pat = cur["pbt"], cur["tax"], cur["pat"]

    # The comparative period, struck by the same _aggregate/_statement pair on
    # the same mappings — only the date windows differ.
    prior, _prior_cum_raw = None, cast(dict[str, Any], {})
    if has_prior_period:
        prior_balances, _prior_raw = _aggregate(
            pr_cum_debit, pr_cum_credit, pr_fy_debit, pr_fy_credit)
        prior_cumulative, _prior_cum_raw = _aggregate(
            pr_cum_debit, pr_cum_credit, pr_cum_debit, pr_cum_credit)
        prior = _statement(prior_balances, prior_cumulative)

    # ── Validate BS balance (within 1 paise tolerance) ────────────────────────
    diff = abs(total_assets - total_eq_lib)
    if diff > 1:
        # This raise used to fire for every multi-year client, because equity
        # carried only one year's profit — and it blamed account_group_mappings
        # for a shortfall the mappings had nothing to do with, sending CAs to
        # check a table that was correct. With the surplus now cumulative, the
        # identity A = L + PAT(<= fy_end) holds for ANY posted ledger by double
        # entry alone, so reaching here means a mapping genuinely contradicts
        # itself — most often a normal_balance that disagrees with its
        # schedule_line, which flips one account's sign without flipping its
        # side.
        raise ValueError(
            f"Balance Sheet does not balance: "
            f"Assets={rupee_text(total_assets)}, "
            f"Equity+Liabilities={rupee_text(total_eq_lib)}, "
            f"Difference={rupee_text(diff)}. "
            f"Every posted entry balances, and prior years' surplus is carried "
            f"into equity, so this is a mapping fault rather than missing "
            f"history: check account_group_mappings for firm {firm_id} for a "
            f"normal_balance that disagrees with its schedule_line."
        )

    # ── Rounding off — Schedule III General Instructions para 4 ─────────────
    # The figures stay in integer paise, exactly as every other caller of this
    # service expects; what is added is the UNIT the statements must be
    # presented in, and the same figures already rounded to it. Doing the
    # rounding here rather than in the PDF and the web page keeps one
    # implementation of a statutory rule — CLAUDE.md, zero business logic in
    # the frontend — and, more practically, keeps the two renderings from
    # disagreeing about a figure a CA has signed.
    #
    # The basis is TOTAL INCOME, which para 4 has used since the 24 March 2021
    # amendment; the pre-2021 text said turnover, and the difference bites a
    # company whose other income carries it over the threshold its revenue
    # alone never reaches.
    rounding = _rounding_block(total_income, rounding_unit, cur, prior)

    return {
        # POST-B-173: the per-account balances, asked for by the firm's and proprietor's layout only (`_accounts_block`).
        **(_accounts_block(all_account_ids, mapping_lookup, raw_balances, _prior_cum_raw if has_prior_period else {},
                           fy_debit_totals, fy_credit_totals) if with_accounts else {}),
        "rounding": rounding,
        "balance_sheet": {
            "equity_and_liabilities": bs_eq_lib,
            "assets":                 bs_assets,
            "total_equity_and_liabilities_paise": total_eq_lib,
            "total_assets_paise":                 total_assets,
            "is_balanced":                        diff == 0,
            # Schedule III's Reserves and Surplus note is opening balance, add
            # profit for the period, closing balance. Carrying the movement
            # makes the equity figure checkable instead of a number the CA has
            # to take on trust — reserves_and_surplus above is the CLOSING
            # balance, and these say how it got there.
            "surplus_brought_forward_paise": cur["surplus_brought_forward"],
            "profit_for_the_year_paise":     pat,
            "surplus_carried_forward_paise": cur["surplus_carried_forward"],
        },
        # Dates in this period carrying an entry that closes Profit & Loss
        # accounts into equity. Such an entry is dated at the year end, so it
        # sits INSIDE this year's P&L window and cancels the revenue and
        # expenses it closes — the Statement of Profit and Loss below then
        # reads nil while the Balance Sheet stays correct and nothing raises.
        # Empty for the overwhelming majority of clients, who do not close
        # their own books. Non-empty means the P&L figures need a CA's eye
        # before they are relied on. See _closing_entries_in for why this is
        # reported rather than netted out.
        "closing_entry_dates": closing_dates,
        "profit_loss": {
            "income":                  pl_income,
            "expenses":                pl_expense,
            "total_income_paise":      total_income,
            "total_expense_paise":     total_expense,
            "profit_before_exceptional_paise": cur["before_exceptional"],
            "exceptional_items_paise": cur["exceptional"],
            "profit_before_tax_paise": pbt,
            "current_tax_paise":       pl_tax.get("current_tax", 0),
            "deferred_tax_paise":      pl_tax.get("deferred_tax", 0),
            "tax_expense_paise":       tax,
            "tax_expense_is_provided": tax != 0,
            "profit_after_tax_paise":  pat,
        },
        # Schedule III, Division I, General Instructions para 5: the
        # corresponding amounts for the immediately preceding reporting period
        # must be given for every item, including notes. Without them the
        # output is not a Schedule III financial statement and cannot be laid
        # before members, attached to AOC-4, or handed to an auditor.
        #
        # Carried alongside rather than folded into each line so every existing
        # reader of balance_sheet/profit_loss keeps working unchanged. None
        # means there is genuinely no preceding period (the first statements
        # after incorporation), which para 5 excepts — not that it was nil.
        "comparatives": _comparatives(prior=prior, prior_fy_end=prior_fy_end, prior_fy_start=prior_fy_start),
        "trial_balance_hash": compute_trial_balance_hash(raw_balances),
        "fy_start":           fy_start,
        "fy_end":             fy_end,
        "client_id":          client_id,
        "firm_id":            firm_id,
    }


def _accounts_block(account_ids, mapping_lookup: dict, raw_balances: dict, opening_raw: dict,
                    fy_debit: dict, fy_credit: dict) -> Dict[str, Any]:
    """The per-account balances the statements' line totals are the sums of, for a layout that rearranges them (POST-B-173,
    domain/reporting/non_corporate.py). Normal-signed exactly as `_aggregate` signs them: a profit and loss line is the year's
    window and a balance-sheet line is cumulative to the year end, with its opening (cumulative to the day before the year)
    and the year's own debits and credits beside it. Only `with_accounts=True` adds it, so no other caller's answer, snapshot
    or hash changes."""
    return {"accounts": [
        {
            "account_id":      acct_id,
            "schedule_line":   (mapping_lookup.get(acct_id) or {}).get("schedule_line", "other_current_assets"),
            "balance_paise":   raw_balances.get(acct_id, 0),
            "opening_paise":   opening_raw.get(acct_id, 0),
            "fy_debit_paise":  fy_debit.get(acct_id, 0),
            "fy_credit_paise": fy_credit.get(acct_id, 0),
        }
        for acct_id in sorted(account_ids)
    ]}


def compute_trial_balance_hash(balances: dict) -> str:
    """
    SHA-256 of sorted trial balance dict.
    Detects GL changes after snapshot — used for integrity verification.
    All values must be integer paise before calling this function.
    """
    serialized = json.dumps(sorted(balances.items()), separators=(',', ':'))
    return hashlib.sha256(serialized.encode()).hexdigest()
