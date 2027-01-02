"""Whether a client's payroll is switched on, where it stands this month, and its registrations."""

from fastapi import HTTPException
from typing import Optional
from datetime import datetime, timezone
import logging
from models.calendar_month import OptionalMonthLabel
from models.payroll import StatutoryIdentityIn, PTRegistrationIn, PayrollEnablementIn
from core.authz import assert_client_access
from core.ist_clock import ist_today, ist_fy_label
from core.observability import capture_soft_failure
from core.permissions import can_user
from domain import compliance_engine as ce
from services.timeline_service import timeline_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import personal_data_access
from services.payroll_access_service import assert_payroll_enabled
from domain.payroll import wage_base
from domain.payroll import identity as identity_domain
from core import db_provider
from models.fy import OptionalFYLabel
from services.payroll import contributions, payroll_scope, pt_schedule

_logger = logging.getLogger("caflow.payroll")
_db = db_provider.service_db


def payroll_wage_definition(*, client_id: str, current_user: dict):
    """The one point the definition of wages leaves to the employer: its two readings with their sources, and the recorded answer (POST-A-768)."""
    assert_client_access(current_user, client_id)
    return {
        "client_id": client_id,
        "employer_pf_in_half_test": contributions._client_pf(_db(), current_user["firm_id"], client_id).employer_pf_counted,
        "question": wage_base.EMPLOYER_PF_QUESTION,
        "readings": list(wage_base.EMPLOYER_PF_READINGS),
        "note": wage_base.EMPLOYER_PF_NOTE,
    }


def payroll_client_states(*, month: OptionalMonthLabel = None, client_id: Optional[str] = None, current_user: dict):
    """Where every client of this firm stands on one payroll month.

    THE PRACTICE'S OWN LINE IS IN THE ANSWER ONLY WHEN THE PRACTICE ASKS (POST-A-532). A client's Payroll page reads its
    own line here to say whether payroll is switched on. The list leaves the practice out (G2), so the practice's own
    page found no line and said "Payroll is off" while every write succeeded. Named by a Partner, the practice's line
    is added; the firm-wide queue (no client named) never carries it.

    THE FIRM GRAIN. Every other payroll read in this router answers for ONE
    client, because that is where a month is completed. This one answers for the
    firm, because that is where a month is FOUND — and a CA firm's client list
    is the screen they actually open first.

    TWO QUERIES FOR THE WHOLE FIRM, not two per client. Both tables hold at most
    one row per client, so this is a few kilobytes whatever the firm's size; the
    per-client loop that would otherwise sit here is the shape
    docs/architecture/10-payroll.md's reporting rule exists to forbid.

    A client with payroll switched off is REPORTED, not omitted. "We do not run
    payroll for them" and "we do and have not started" are different answers,
    and a list that shows only the second cannot tell a CA which is which.

    SCOPED TO THE CALLER'S CLIENTS, not merely to their firm. This is the one
    payroll endpoint that answers for many clients at once, so it is also the
    one where firm scoping alone would be a leak: an Executive assigned to four
    clients would otherwise read the headcount and net pay of all forty. The
    filter is filter_by_client (core/authz.py), the same helper every other
    firm-wide list in this codebase uses, applied to the assembled rows rather
    than to each query — the rows are already keyed by client_id, and filtering
    once is both cheaper and impossible to apply to only half the data.
    """
    db = _db()
    firm_id = current_user["firm_id"]
    month = (month or ist_today().strftime("%Y-%m")).strip()

    enabled = {}
    for row in ((db.table("client_payroll_settings")
                 .select("client_id, payroll_enabled, inputs_due_day")
                 .eq("firm_id", firm_id).execute().data) or []):
        enabled[str(row.get("client_id"))] = row

    runs = {}
    for row in ((db.table("payroll_runs")
                 .select("client_id, status, headcount, total_net_paise")
                 .eq("firm_id", firm_id).eq("month", month)
                 .execute().data) or []):
        runs[str(row.get("client_id"))] = row

    # The NAME, because a queue keyed by UUID is not a queue anybody can work.
    # A third small query for the whole firm rather than one per row, and rather
    # than making the browser fetch `clients` itself — this endpoint returns
    # finished rows, which is what docs/architecture/10-payroll.md's reporting
    # rule asks of a screen a bureau opens every morning.
    names = {}
    for row in ((db.table("clients").select("id, client_name")
                 .eq("firm_id", firm_id).execute().data) or []):
        names[str(row.get("id"))] = row.get("client_name")

    out = []
    for cid in sorted(set(enabled) | set(runs)):
        setting = enabled.get(cid) or {}
        run = runs.get(cid)
        out.append({
            "client_id": cid,
            # A client row that exists in payroll but not in `clients` is a
            # deleted client with payroll history. Named as such rather than
            # blank, because a blank cell reads as a rendering fault.
            "client_name": names.get(cid) or "(client no longer on file)",
            "payroll_enabled": bool(setting.get("payroll_enabled")),
            "inputs_due_day": setting.get("inputs_due_day"),
            # None means no run for this month — which for an ENABLED client is
            # "not started" and for a disabled one is simply not applicable.
            # Left as None rather than invented, so the screen can say which.
            "run_status": (run or {}).get("status"),
            "headcount": (run or {}).get("headcount"),
            "total_net_paise": (run or {}).get("total_net_paise"),
        })
    clients = payroll_scope._the_firms_clients_only(current_user, out)
    practice_client_id = payroll_scope._the_practice_when_named(current_user, client_id)
    if practice_client_id:
        clients = clients + [c for c in out if c["client_id"] == practice_client_id]
    return {"month": month, "clients": clients}


def payroll_employee_exceptions(*, financial_year: OptionalFYLabel = None, current_user: dict):
    """Which employees will make a statutory output fail, before it is built.

    THE EXCEPTION INDEX (docs/architecture/10-payroll.md, the People screen).

    Every statutory file payroll produces already refuses the rows it cannot
    honestly carry — the ECR a member with no UAN, the ESIC return an employee
    with no IP number, Form 24Q a deductee with no valid PAN (§206AA). Each
    refusal is correct and each happens AT FILE-BUILD TIME: on the 7th, when
    the CA is trying to file, having already finalised the run and posted the
    journal. The information was on the employee master all along.

    This asks the same questions of the roster instead, for the whole firm, at
    any time. It computes nothing and writes nothing.

    THE FIRM GRAIN, and therefore filter_by_client. Like /client-states this is
    one of the few payroll reads that answers for many clients at once, so firm
    scoping alone would be a leak: an Executive assigned to four clients would
    otherwise read the roster of all forty.

    FOUR QUERIES FOR THE WHOLE FIRM, not four per employee. What crosses the
    wire is bounded by headcount, not by transaction volume.
    """
    db = _db()
    firm_id = current_user["firm_id"]
    fy = financial_year or ist_fy_label()

    from domain.payroll import exceptions as exceptions_domain

    # Only clients payroll is actually switched on for. A client the firm does
    # not run payroll for has no statutory output to block, and listing their
    # staff would bury the employees somebody has to chase.
    enabled = {str(r.get("client_id")) for r in
               ((db.table("client_payroll_settings")
                 .select("client_id, payroll_enabled")
                 .eq("firm_id", firm_id).execute().data) or [])
               if r.get("payroll_enabled")}
    if not enabled:
        return {"financial_year": fy, "exceptions": [],
                                   "summary": {}, "employees_checked": 0}

    employees = (db.table("payroll_employees")
                 .select("id, client_id, name, pan, uan, esi_number, date_of_birth, "
                         "bank_account_no, bank_ifsc, pf_applicable, esi_applicable, "
                         "pt_applicable, pt_state, pt_local_body, status")
                 .eq("firm_id", firm_id).execute().data) or []
    # A leaver is not an exception. They are off the roster, their history stays
    # readable, and chasing a resigned employee for a UAN is noise.
    employees = [e for e in employees
                 if str(e.get("client_id")) in enabled
                 and (e.get("status") or "active") == "active"]

    names = {}
    for row in ((db.table("clients").select("id, client_name")
                 .eq("firm_id", firm_id).execute().data) or []):
        names[str(row.get("id"))] = row.get("client_name")

    # WHICH EMPLOYEES ARE ON THE OLD REGIME, because a missing date of birth
    # blocks nothing for anybody else — §115BAC(1A) has one ladder for every
    # individual regardless of age. One query for the firm's declarations rather
    # than one per client.
    old_regime: set = set()
    try:
        for row in ((db.table("payroll_it_declarations")
                     .select("employee_id, regime, fy")
                     .eq("firm_id", firm_id).eq("fy", fy).execute().data) or []):
            if str(row.get("regime") or "").lower() == "old":
                old_regime.add(str(row.get("employee_id")))
    except Exception:                                        # noqa: BLE001
        # No declarations table reachable means nobody has intimated the old
        # regime, which is the §115BAC(1A) default and the safe reading: it
        # reports FEWER date-of-birth gaps, never invented ones.
        _logger.exception("could not read declarations for the exception index")

    covered = frozenset(pt_schedule._states_the_firm_covers(pt_schedule._read_firm_pt_slabs(db, firm_id), ist_today()))
    out = []
    for emp in employees:
        for gap in exceptions_domain.for_employee(
                emp, fy=fy, old_regime=str(emp.get("id")) in old_regime, pt_covered=covered):
            gap["client_id"] = str(emp.get("client_id"))
            gap["client_name"] = names.get(str(emp.get("client_id"))) or ""
            out.append(gap)

    out = payroll_scope._the_firms_clients_only(current_user, out)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record_for_clients(current_user, (x.get("client_id") for x in out), kind="payroll",
                                            what="the employees with missing details", route="/api/payroll/employee-exceptions")
    return {
        "financial_year": fy,
        "exceptions": out,
        "summary": exceptions_domain.summarise(out),
        # The denominator. "14 employees need a UAN" means something different
        # out of 20 than out of 400, and a list with no total invites the first
        # reading.
        "employees_checked": len(payroll_scope._the_firms_clients_only(
            current_user, [{"client_id": str(e.get("client_id"))} for e in employees])),
    }


def put_payroll_enablement(*, body: PayrollEnablementIn, current_user: dict):
    """Switch payroll on or off for one client. PARTNER ONLY.

    THE COST BRAKE (migration 332, docs/architecture/10-payroll.md). Payroll is
    bundled into the subscription rather than priced per employee, so what bounds
    the firm's cost is a decision somebody made rather than how many clients
    happen to exist. It also keeps payroll off the screen for the clients that
    have none, which is most of them.

    A SEPARATE ENDPOINT FROM /attendance/settings, which writes the same row.
    That one is Manager+ — a Manager agreeing an input cut-off with a client is
    doing their job. This one commits the firm to running payroll for a client,
    which is a commercial act. Migration 332 also revokes the column from
    `authenticated` outright, so the browser cannot reach it through PostgREST
    under any policy and this is the only door.

    SWITCHING OFF DESTROYS NOTHING. Every payroll record stays readable — Form
    16s, the ECR history, payslips the employee portal serves — and only WRITES
    are refused. A switch that lost history would be one nobody dared use.
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)

    db = _db()
    firm_id = current_user["firm_id"]
    # UTC on disk, as every timestamptz in this schema is. CLAUDE.md's IST rule
    # is about REPORTING a time, not storing one.
    stamped = datetime.now(timezone.utc).isoformat()

    # Inline, not a payload variable, so the fixed column names are readable to
    # tests/test_backend_columns_exist_pg.py — see its MAX_UNREADABLE note.
    row = (db.table("client_payroll_settings")
           .upsert({"firm_id": firm_id, "client_id": body.client_id,
                    "payroll_enabled": body.enabled,
                    "payroll_enabled_by": current_user.get("id"),
                    "payroll_enabled_on": stamped,
                    "updated_by": current_user.get("id")},
                   on_conflict="firm_id,client_id").execute().data or [{}])[0]

    timeline_service.log(
        body.client_id, "work",
        "Payroll " + ("Enabled" if body.enabled else "Disabled"),
        ("Payroll switched on for this client"
         if body.enabled else
         "Payroll switched off for this client. Existing records stay readable."),
        "info", firm_id=firm_id, entity_type="client", entity_id=body.client_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return {
        "client_id": body.client_id,
        "payroll_enabled": row.get("payroll_enabled"),
        "payroll_enabled_by": row.get("payroll_enabled_by"),
        "payroll_enabled_on": row.get("payroll_enabled_on"),
    }


# ── The client's own statutory registrations ─────────────────────────────────
# Migration 325. Three finished returns below — the ECR, the ESIC contribution
# file and Form 24Q — are returns BY AN ESTABLISHMENT, and until now nothing
# here held the number that identifies it. routers/tds.py still shows the hole:
# Compute24QRequest takes tan, deductor_name, deductor_pan and deductor_address
# in the request BODY, because there was nowhere to read them from.
#
# See domain/payroll/identity.py for why only the TAN is format-checked, and
# why a missing EPF or ESIC code is reported BESIDE a file rather than folded
# into its problems list.
_IDENTITY_COLUMNS = ("tan", "epf_establishment_code", "esic_employer_code", "lin", "note")


def _read_statutory_identity(db, firm_id: str, client_id: str) -> tuple[dict, list[dict]]:
    """The client's entity registrations and its per-state PT registrations.

    Returns ({}, []) rather than None when nothing is recorded: an absent row
    and a row with every field blank mean the same thing here, and callers all
    ask "is this identifier present", never "does a row exist".
    """
    try:
        # Columns named rather than "*" so tests/test_backend_columns_exist_pg.py
        # checks them against the real schema — a select list is the only place
        # in this file that names the five identifier columns literally.
        ident = (db.table("client_statutory_identity")
                 .select("tan, epf_establishment_code, esic_employer_code, lin, note")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .maybe_single().execute().data) or {}
        pt = (db.table("client_pt_registrations")
              .select("state, ptrc_number, ptec_number, note, return_frequency, return_frequency_fy")
              .eq("firm_id", firm_id).eq("client_id", client_id)
              .order("state").execute().data) or []
    except Exception:
        # Degrades to "nothing recorded", which reports gaps rather than
        # emitting a return with a blank TAN. The other direction — treating a
        # failed read as "the identifier is fine" — is the one that files.
        _logger.exception("statutory identity read failed for client=%s", client_id)
        return ({}, [])
    return (ident, pt)


def get_statutory_identity(*, client_id: str, current_user: dict):
    """What this client files its statutory returns under, and what is missing.

    The `fields` block is the Setup screen's own description of itself — name,
    label and what each identifier is for — so the form and the API cannot
    drift into disagreeing about which registrations exist.
    """
    assert_client_access(current_user, client_id)
    ident, pt = _read_statutory_identity(_db(), current_user["firm_id"], client_id)
    return {
        "client_id": client_id,
        "identity": {k: ident.get(k) for k in _IDENTITY_COLUMNS},
        # What was recorded before its shape was checked and could not be recorded today, named beside its box (POST-A-911).
        "identity_problems": identity_domain.stored_problems(ident),
        "pt_registrations": pt,
        "pt_filing_frequency": _pt_filing_frequency(),
        "fields": [{"name": n, "label": lab, "used_for": use}
                   for n, lab, use in identity_domain.ENTITY_FIELDS],
    }


def _pt_filing_frequency() -> dict:
    """What the Setup screen asks about a registration whose due dates turn on how often the employer files: the year asked about and, for each
    state that asks it, the choices and the rule in words. Served, so the screen holds no copy of the rule."""
    label = {ce.PT_MONTHLY: "Monthly", ce.PT_QUARTERLY: "Quarterly", ce.PT_YEARLY: "Yearly"}
    return {
        "states": sorted(ce.PT_STATES_ASKING_HOW_OFTEN),
        "financial_year": ist_fy_label(),
        "asks": [{"state": state, "choices": [{"value": k, "label": label[k]} for k in kinds],
                  "note": f"{ce.PT_HOW_OFTEN_RULE[state]} It is asked again each year, and the due dates on the compliance calendar follow it."}
                 for state, kinds in sorted(ce.PT_HOW_OFTEN.items())],
    }


# What put_statutory_identity may record for a client payroll is not switched
# on for: the TAN serves every TDS statement, and a note is not a registration.
_NOT_PAYROLL_REGISTRATIONS = frozenset({"tan", "note"})


def put_statutory_identity(*, body: StatutoryIdentityIn, current_user: dict):
    """Record or amend the entity's registrations.

    PATCH-shaped: only the fields present in the request body are written, so
    a form that edits the EPF code cannot silently clear a TAN it never showed.
    An explicit empty string clears — that is a CA saying this client has none,
    which is a real answer and different from not saying.
    """
    assert_client_access(current_user, body.client_id)
    sent = body.model_dump(exclude_unset=True)

    update: dict = {}
    if "tan" in sent:
        try:
            update["tan"] = identity_domain.normalise_tan(sent["tan"])
        except identity_domain.IdentityError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
    if "esic_employer_code" in sent:
        try:
            update["esic_employer_code"] = identity_domain.normalise_esic_employer_code(sent["esic_employer_code"])
        except identity_domain.IdentityError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
    for col in ("epf_establishment_code", "lin"):
        if col in sent:
            update[col] = identity_domain.normalise_code(sent[col])
    if "note" in sent:
        update["note"] = (sent["note"] or "").strip() or None

    if not update:
        raise HTTPException(status_code=422,
                            detail="Nothing to record. Send at least one registration number.")

    db = _db()
    firm_id = current_user["firm_id"]
    # ONLY THE PAYROLL REGISTRATIONS need payroll switched on. The TAN is the
    # DEDUCTOR's number for every TDS statement (§203A) — 26Q and 27Q as much
    # as 24Q — and `domain/tds/deductor.resolve` reads it from this very row for
    # all of them. Gating it on payroll meant a client that deducts TDS on its
    # rent and professional fees but runs no payroll could never record its
    # TAN, so its 26Q could never be computed — and the 422 telling the CA to
    # record it here sent them to a door that was locked (sweep-tds-mca-05).
    if set(update) - _NOT_PAYROLL_REGISTRATIONS:
        assert_practice_payroll_is_the_partners(body.client_id, current_user)
        assert_payroll_enabled(db, firm_id, body.client_id)

    # UNIQUE (firm_id, client_id) — migration 325 — is what makes this one row
    # per client rather than a new row every time somebody corrects a digit.
    #
    # Written INLINE rather than as a `payload` variable so that
    # tests/test_backend_columns_exist_pg.py can read the three fixed column
    # names and check them against the real schema; a dict built in a variable
    # is invisible to it. The `**update` spread stays unreadable to that
    # scanner by construction — its keys are chosen at runtime from what the
    # request sent, which is the whole point of the PATCH shape — and the GET
    # above names all four of them literally.
    row = (db.table("client_statutory_identity")
           .upsert({"firm_id": firm_id, "client_id": body.client_id,
                    "updated_by": current_user.get("id"), **update},
                   on_conflict="firm_id,client_id").execute().data or [{}])[0]
    timeline_service.log(
        body.client_id, "work", "Statutory Identity Updated",
        "Recorded " + ", ".join(sorted(update)) + " for statutory returns",
        "info", firm_id=firm_id, entity_type="client", entity_id=body.client_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return {"client_id": body.client_id,
                               "identity": {k: row.get(k) for k in _IDENTITY_COLUMNS},
                               "identity_problems": identity_domain.stored_problems(row)}


def put_pt_registration(*, body: PTRegistrationIn, current_user: dict):
    """Record one state's professional-tax registration.

    One row per (client, state): PT is a state levy under Article 276(2) and an
    employer with staff in two states holds two independent registrations.
    """
    assert_client_access(current_user, body.client_id)
    sent = body.model_dump(exclude_unset=True)
    update: dict = {}
    for col in ("ptrc_number", "ptec_number"):
        if col in sent:
            update[col] = identity_domain.normalise_code(sent[col])
    if "note" in sent:
        update["note"] = (sent["note"] or "").strip() or None
    if "return_frequency" in sent:
        if body.return_frequency and body.return_frequency not in ce.PT_HOW_OFTEN.get(body.state, ()):
            raise HTTPException(status_code=422, detail=_how_often_is_not_asked(body.state))
        update["return_frequency"] = body.return_frequency
        update["return_frequency_fy"] = body.return_frequency_fy
    if not update:
        raise HTTPException(status_code=422,
                            detail="Nothing to record. Send a PTRC or PTEC number.")

    db = _db()
    firm_id = current_user["firm_id"]
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)

    # Inline for the same reason as the identity upsert above.
    row = (db.table("client_pt_registrations")
           .upsert({"firm_id": firm_id, "client_id": body.client_id,
                    "state": body.state, "updated_by": current_user.get("id"),
                    **update},
                   on_conflict="firm_id,client_id,state").execute().data or [{}])[0]
    return {**row, "calendar": _pt_dates_after(current_user, body)}


def _how_often_is_not_asked(state: str) -> str:
    asks = sorted(ce.PT_HOW_OFTEN)
    if state not in asks:
        names = " and ".join(ce.PT_DATED_STATES[s] for s in asks)
        return f"How often an employer files is asked for {names} only: no other state's due dates held here turn on it."
    return (f"In {ce.PT_DATED_STATES[state]} an employer files "
            f"{' or '.join({ce.PT_MONTHLY: 'monthly', ce.PT_QUARTERLY: 'quarterly', ce.PT_YEARLY: 'yearly'}[k] for k in ce.PT_HOW_OFTEN[state])}.")


def _pt_dates_after(current_user: dict, body: PTRegistrationIn) -> Optional[str]:
    """After how often an employer files is recorded, put that year's dates on the calendar and say what happened; None when the
    request did not say it. NEVER FAILS THE SAVING: the nightly run adds the dates as well."""
    if not body.return_frequency:
        return None
    later = " They are added by tonight's run, or now from Compliance by someone who may write it."
    if not can_user(current_user, "compliance", "write"):
        return "Saved. Your access does not include Compliance, so the due dates were not added just now." + later
    from services import compliance_obligation_service as obligations
    try:
        out = obligations.generate_due(current_user["firm_id"], client_id=body.client_id, financial_year=body.return_frequency_fy,
                                       actor=current_user)
    except Exception as exc:  # noqa: BLE001 - the answer is saved; a calendar that could not be written is reported and said
        capture_soft_failure(exc, operation="payroll.pt_dates_after_registration", firm_id=current_user["firm_id"],
                             client_id=body.client_id)
        return "Saved, but the due dates could not be added to the compliance calendar just now." + later
    if out.get("generated"):
        return f"Saved. {out['generated']} due date(s) for FY {body.return_frequency_fy} were added to the compliance calendar."
    return ("Saved. No new due date was added to the compliance calendar: either they are there already, or this client has no active "
            "payroll engagement, which is what brings payroll dates.")


def delete_pt_registration(*, client_id: str, state: str, current_user: dict):
    """Remove a state's PT registration — the client no longer employs there.

    Deleting puts the state back into the run's statutory_gaps if anybody is
    still marked pt_applicable in it, which is the correct outcome: an employer
    deducting in a state it is not registered in is exactly what the gap says.
    """
    state = (state or "").strip().upper()
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    (db.table("client_pt_registrations").delete()
     .eq("firm_id", firm_id).eq("client_id", client_id).eq("state", state).execute())
    return {"client_id": client_id, "state": state, "deleted": True}
