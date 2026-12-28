"""Fetches the firm-wide risk register's inputs. The RULE is `domain/risk/register`.

WHAT THIS REPLACED

    `apps/web/app/risks/page.tsx` made six PostgREST reads of its own and
    derived nine kinds of statutory risk in the browser. `rbac()` never ran on
    any of them and neither did `core.authz`'s assignment scope, so an
    Executive who cannot see a client still read that client's compliance
    calendar, loans and fixed deposits. See the domain module for the two
    statutory figures that were wrong as a consequence.

SCOPE

    "All clients" means the CALLER's clients. `effective_client_ids` returns
    None for a firm-wide role and a concrete set otherwise; an EMPTY set means
    NOTHING, never "no filter" — ACC-17's rule, and getting it the other way
    round is a cross-client read.

READS

    Every one is paged through `core.db_paging.fetch_all`. The obligation store
    (`compliance_records`, the one deadline list since POST-B-326 retired
    `compliance_calendar`) carries a row per obligation per client per period, so a fifty-client book
    passes PostgREST's ~1000-row cap inside a year — and the cap is silent, so
    an unpaged read produces a register that is short by an unknown amount with
    nothing on the screen to say so. That is exactly the defect the browser's
    own Export had before it was paged.

    The obligations are read ONCE and used three times — overdue filings, TDS
    defaults and the recent-activity set — rather than once per question.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reads and reports. It
    # writes nothing, files nothing and reaches no portal.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_today
from domain.practice.compliance_overdue import as_calendar_entry
from domain.risk import register as rule
from domain.compliance import dates_in_force
from services import gratuity_provision_service

_logger = logging.getLogger("caflow.risk.register")

#: The advance-tax obligation the calendar records. One spelling, in the register's rule.
_ADVANCE_TAX_TYPE = rule.ADVANCE_TAX_TYPE


def _scoped(query, client_ids: Optional[set[str]]):
    """Narrow a firm-scoped query to the caller's own clients.

    None means no restriction; a non-empty set is an `.in_`. An EMPTY set never
    reaches here — `build_register` short-circuits, because `.in_` over an empty
    list is a query PostgREST answers inconsistently and the intended answer is
    'nothing', not 'everything'."""
    return query if client_ids is None else query.in_("client_id", sorted(client_ids))


def build_register(db, firm_id: str, client_ids: Optional[set[str]] = None) -> dict:
    """The register, as a plain dict for `api_response`."""
    as_at = ist_today()

    if client_ids is not None and not client_ids:
        empty = rule.RiskRegister()
        empty.notes.append(
            "No clients are assigned to you, so there is nothing to report. "
            "This is not the same as a clean register."
        )
        return _to_payload(empty, as_at)

    clients = fetch_all(
        lambda: _scoped_clients(
            db.table("clients").select("id, client_name, gstin, pan, is_internal").eq("firm_id", firm_id),
            client_ids,
        ),
        label="risk_register.clients",
    )
    # THE FIRM'S OWN PRACTICE IS NOT ON THE FIRM'S RISK REGISTER (Guardrail G2, POST-A-457). It is a `clients` row, so the reads below
    # find its calendar, its loans, its deposits and its notices like any client's, and the register listed it among the firm's
    # clients. Its own filings are on its own workspace and on Deadlines; here it is left out of every list the register is built from,
    # and the register says so when there was something of it to leave out.
    practice = {str(c["id"]) for c in clients if c.get("is_internal") is True}
    clients = [c for c in clients if str(c.get("id")) not in practice]

    # ONE calendar read, three questions. The window is the wider of "overdue"
    # (everything before today) and "recently active" (the last ninety days), so
    # a single fetch answers both; narrowing to only the overdue half would make
    # every client with nothing overdue look inactive.
    since = (as_at - timedelta(days=rule.INACTIVE_AFTER_DAYS)).isoformat()
    # The obligation store, each row put into the words the register's rule keys on by the one function that derives them (POST-B-326):
    # this read `compliance_calendar`, a second deadline table nothing kept in step with this one, so the register could call a return
    # overdue that Deadlines showed filed. A deleted obligation owes nothing.
    calendar = [as_calendar_entry(r) for r in fetch_all(
        lambda: _scoped(
            db.table("compliance_records")
            .select("id, client_id, obligation_type, compliance_type, due_date, status")
            .eq("firm_id", firm_id)
            .is_("deleted_at", "null"),
            client_ids,
        ),
        label="risk_register.compliance_records",
    )]

    recent = {
        str(e.get("client_id"))
        for e in calendar
        if (e.get("due_date") or "") >= since
    }

    advance = [e for e in calendar if (e.get("compliance_type") or "") == _ADVANCE_TAX_TYPE]
    tracked = {str(e.get("client_id")) for e in advance}
    filed_keys = {
        f"{e.get('client_id')}|{str(e.get('due_date') or '')[:10]}"
        for e in advance
        if (e.get("filing_status") or "") in rule.SETTLED_FILING_STATUSES      # filed, or recorded as not applicable: neither is a missed instalment
    }
    # The FY the register is being read in. §208's four dates are derived by
    # `compliance_engine`, never written out here — CLAUDE.md makes that module
    # the single source for every due date in this product. Taken as the dates in
    # force (POST-A-624): the calendar's stored instalments carry a recorded
    # extension's date, and the two are matched by date below.
    fy_end = as_at.year + 1 if as_at.month >= 4 else as_at.year
    installments = dates_in_force.advance_tax_due_dates(fy_end)

    # `dsc_records` carries no client_id — a DSC is held by a PERSON and
    # registered to the FIRM — so it is firm-scoped and never client-scoped, and
    # an assignment-scoped caller sees the firm's certificates because they are
    # the firm's. `deleted_at` is migration 351's soft delete.
    dsc_rows = fetch_all(
        lambda: db.table("dsc_records")
        .select("id, holder_name, expiry_date")
        .eq("firm_id", firm_id)
        .is_("deleted_at", "null"),
        label="risk_register.dsc_records",
    )

    # Read through the privileged client, naming the firm (POST-A-605): the signed-in role's grants on `loans` and `fixed_deposits` go in a later
    # migration, and a read on the caller's own session would then come back empty under USE_USER_JWT.
    loans = fetch_all(
        lambda: _scoped(
            privileged_for(db).table("loans")
            .select("id, client_id, lender_name, loan_type, outstanding_paise")
            .eq("firm_id", firm_id)
            .eq("status", "overdue"),
            client_ids,
        ),
        label="risk_register.loans",
    )

    deposits = fetch_all(
        lambda: _scoped(
            privileged_for(db).table("fixed_deposits")
            .select("id, client_id, bank_name, maturity_date, maturity_amount_paise, maturity_amount_is_estimate")
            .eq("firm_id", firm_id)
            .eq("status", "active"),
            client_ids,
        ),
        label="risk_register.fixed_deposits",
    )

    # Staged government notices nobody has approved (POST-A-052): the approval is what creates a task or an alert, so until
    # then this register is the only place a firm sees them. Assignment-scoped like every other read here.
    notices = fetch_all(
        lambda: _scoped(
            db.table("government_notices")
            .select("id, client_id, notice_type, authority, reference_no, issue_date, response_due_date, status, ca_approved")
            .eq("firm_id", firm_id)
            .eq("ca_approved", False)
            .in_("status", list(rule.NOTICE_STILL_OPEN)),
            client_ids,
        ),
        label="risk_register.government_notices",
    )

    # Clients with staff whose last ended year is silent on gratuity (POST-B-163), the practice's own left out like the rest of it.
    year = gratuity_provision_service.last_ended_year()
    here = {str(c["id"]) for c in clients}
    silent = [(client_id, year, placed.said) for client_id, placed in gratuity_provision_service.clients_that_are_silent(db, firm_id, year, leave_out=practice)
              if client_id in here]

    left_out = 0
    if practice:
        def _not_the_practice(rows: list[dict]) -> list[dict]:
            nonlocal left_out
            kept = [r for r in rows if str(r.get("client_id")) not in practice]
            left_out += len(rows) - len(kept)
            return kept
        calendar, loans, deposits, notices = (_not_the_practice(calendar), _not_the_practice(loans),
                                              _not_the_practice(deposits), _not_the_practice(notices))
        recent -= practice
        tracked -= practice
        filed_keys = {k for k in filed_keys if k.split("|", 1)[0] not in practice}

    reg = rule.build(
        calendar=calendar,
        clients=clients,
        client_ids_with_recent_entries=recent,
        advance_tax_installments=installments,
        advance_tax_tracked_client_ids=tracked,
        advance_tax_filed_keys=filed_keys,
        dsc_rows=dsc_rows,
        loans=loans,
        deposits=deposits,
        notices=notices,
        silent_on_gratuity=silent,
        as_at=as_at,
    )
    if left_out:
        reg.notes.append(
            "The firm's own practice is not on this register: it is not one of the firm's clients. Its own deadlines are on its "
            "workspace and on Deadlines."
        )
    return _to_payload(reg, as_at)


def _scoped_clients(query, client_ids: Optional[set[str]]):
    """`clients` is keyed on `id`, not `client_id` — the one table where the
    scope column has a different name, which is why `_scoped` is not reused."""
    return query if client_ids is None else query.in_("id", sorted(client_ids))


def _to_payload(reg: rule.RiskRegister, as_at) -> dict:
    return {
        "as_at": as_at.isoformat(),
        "counts": reg.counts,
        "notes": reg.notes,
        "gaps": reg.gaps,
        "rows": [
            {
                "client_id": r.client_id,
                "client_name": r.client_name,
                "risk_type": r.risk_type,
                "description": r.description,
                "severity": r.severity,
                "action": r.action,
                "days_overdue": r.days_overdue,
                "amount_paise": r.amount_paise,
                "date": r.on_date,
            }
            for r in reg.rows
        ],
    }
