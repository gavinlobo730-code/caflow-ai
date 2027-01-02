"""The employee master: added, imported, changed, deleted, linked to a member of the team and invited to the portal."""

from fastapi import HTTPException
from typing import Optional
from datetime import date
from models.clearable import patch_dict, removed_identifier_problem
from models.payroll import EMPLOYEE_IDENTIFIER_WHY, EMPLOYEE_IDENTIFIERS, EMPLOYEE_KEPT_FACTS, EmployeeIn, EmployeeUpdateIn, EmployeeImportIn
from core.authz import assert_client_access
from core.db_paging import fetch_all
from core.ist_clock import ist_today, ist_fy_label
from services.timeline_service import timeline_service
from services import employee_portal_service
from services import practice_staff_link_service
from services import cost_centre_service
from services.document_centres import centre_or_refuse
from services.internal_client_service import assert_practice_payroll_is_the_partners, get_internal_client_id, is_partner
from services import pay_head_service, personal_data_access
from services.payroll_access_service import assert_payroll_enabled
from domain.dpdp import retention as dpdp_retention
from domain.payroll import greater_chennai, pf_terms
from domain.payroll import pf_wage_election as pf_election
from core import db_provider
from models.payroll_requests import EmployeePortalInviteIn, StaffLinkIn
from services.payroll import contributions, payroll_scope

_db = db_provider.service_db


# ─── Employee Master ──────────────────────────────────────────────────────────

def list_employees(*, client_id: Optional[str], include_inactive: bool, current_user: dict):
    """client_id is optional — a firm-wide payroll dashboard lists every
    client's employees in one call; a per-client workspace passes client_id
    to scope the result.

    include_inactive=True also returns resigned/terminated employees (for the
    Employees roster's "show inactive" toggle); default keeps the historical
    active-only behaviour so existing dashboard/run callers are unaffected.

    The firm-wide branch is exactly why this needs narrowing rather than a bare
    check: an Executive assigned to two clients would otherwise get every
    employee in the firm, salary and PAN included, in one call."""
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    def _query():
        q = db.table("payroll_employees").select("*").eq("firm_id", firm_id)
        if not include_inactive:
            q = q.eq("status", "active")
        if client_id:
            q = q.eq("client_id", client_id)
        return q

    # EVERY row, in the server's own pages: PostgREST cuts a response at about a thousand rows without a word, and a
    # firm-wide roster (the payroll reports page asks for it with the leavers) passes that at a hundred clients of ten
    # employees. The name order is applied after the read, because the pager's key is the id.
    rows = fetch_all(_query, "id", label="payroll_employees")
    rows.sort(key=lambda r: (str(r.get("name") or "").casefold(), str(r.get("id") or "")))
    if not client_id:
        rows = payroll_scope._the_firms_clients_only(current_user, rows)
    rows = pay_head_service.put_on_a_roster(db, firm_id, ist_today().isoformat()[:7], rows)
    # Who read whose employees is kept (POST-B-008), one row per client in the answer; a read not recorded is not served.
    personal_data_access.record_for_clients(current_user, (r.get("client_id") for r in rows), kind="payroll",
                                            what="the employee list (PAN, bank details and salary)",
                                            route="/api/payroll/employees", record_type="payroll_employees")
    return [contributions._with_full_month_gross(r) for r in rows]


def create_employee(*, data: EmployeeIn, current_user: dict):
    assert_client_access(current_user, data.client_id)
    db = _db()
    # Guardrail G4: the practice's own payroll is the Partner's alone (a non-Partner is told 404).
    assert_practice_payroll_is_the_partners(data.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], data.client_id)
    payload = data.model_dump()
    payload["firm_id"] = current_user["firm_id"]
    payload["status"] = "active"
    # An employee created with NO election never names the election columns, so
    # the insert is the one it always was and its NULL is left for the column to
    # hold (migration 477). Only an election somebody actually made is written.
    if payload.get(pf_election.ELECTION) is None:
        for key in pf_election.ALL_KEYS:
            payload.pop(key, None)
    # The same for fixed-term employment (migration 770): an employee created without it never names its columns, so the insert is the
    # one it always was, and a deploy that reaches production a few minutes before the migration does cannot break an ordinary create.
    for key in ("fixed_term_employment", "fixed_term_end_date"):
        if payload.get(key) is None:
            payload.pop(key, None)
    # And for what Greater Chennai's professional tax reads (migration 939), which only an employee in Tamil Nadu has.
    for key in greater_chennai.EMPLOYEE_FIELDS:
        if payload.get(key) is None:
            payload.pop(key, None)
    if not centre_or_refuse(db, current_user["firm_id"], data.client_id, payload.get("cost_centre_id")):
        payload.pop("cost_centre_id", None)
    # The same again for the link to a team member (migration 776): an employee created without one never names the column. One created
    # WITH one is asked the three rules of a link first (the member is the firm's, the payroll is the firm's own, one person is one employee).
    if not payload.get("staff_user_id"):
        payload.pop("staff_user_id", None)
    else:
        practice_staff_link_service.the_member_may_be_linked(db, current_user["firm_id"], data.client_id, data.staff_user_id)
    row = db.table("payroll_employees").insert(payload).execute()
    emp = (row.data or [{}])[0]
    if payload.get(pf_election.ELECTION) is not None:
        _log_pf_election_change(current_user, emp.get("id"), None, payload)
    if payload.get("staff_user_id"):
        from services.audit_service import log_event
        log_event(
            current_user["firm_id"], "payroll_employee", str(emp.get("id") or ""), "create",
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
            old_data=None, new_data={"staff_user_id": payload["staff_user_id"]},
            metadata={"what": "team_member_link"},
        )
    timeline_service.log(data.client_id, "work", "Employee Added",
        f"{data.name} added to payroll", "info", firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))
    return contributions._without_papers(emp)


def practice_staff(*, current_user: dict):
    """The firm's OWN payroll as the Team screen needs it (POST-A-540): whether there is one, whether it is switched on, and each
    employee with the team member they are linked to. A Partner's alone, and a non-Partner is told 404, the answer guardrail G1
    gives for everything of the practice: who the firm pays, and that it runs its own payroll at all, is not theirs to learn.
    No pay, no identifier and no bank detail is in the answer."""
    if not is_partner(current_user):
        raise HTTPException(status_code=404, detail="Not found")
    # The same two doors every payroll route for one client asks, of the one client this answer is about: the caller may open
    # it, and it is the practice's own payroll (G4). A firm with no practice has nothing to ask of.
    practice = get_internal_client_id(current_user.get("firm_id"))
    if practice:
        assert_client_access(current_user, practice, detail="Not found")
        assert_practice_payroll_is_the_partners(practice, current_user)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the practice's own staff list",
                                route="/api/payroll/practice-staff", client_id=get_internal_client_id(current_user["firm_id"]))
    return practice_staff_link_service.roster(_db(), current_user["firm_id"])


def link_employee_to_team_member(*, employee_id: str, data: StaffLinkIn, current_user: dict):
    """Say which team member an employee of the firm's own payroll is, or (null) that they are none (POST-A-540).

    A link, never a merge: neither record is changed otherwise. Not asked of the per-client payroll switch, because the link says
    who somebody is and pays nobody; an employee of a payroll that has been switched off is still a person."""
    db = _db()
    client_id = payroll_scope._assert_employee_scope(db, current_user, employee_id)
    # Guardrail G4: the practice's own payroll is the Partner's alone (a non-Partner is told 404).
    assert_practice_payroll_is_the_partners(client_id, current_user)
    firm_id = current_user["firm_id"]
    if not data.staff_user_id and str(get_internal_client_id(firm_id) or "") != str(client_id or ""):
        # Removing a link from a client's employee: there is none to remove, and the door says whose payroll it is for.
        raise HTTPException(status_code=422, detail=practice_staff_link_service.A_CLIENTS_EMPLOYEE)
    before = (db.table("payroll_employees").select("staff_user_id")
              .eq("id", employee_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or [{}]
    row = practice_staff_link_service.set_link(db, firm_id, employee_id, client_id, data.staff_user_id)
    from services.audit_service import log_event
    log_event(
        firm_id, "payroll_employee", str(employee_id), "update",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data={"staff_user_id": before[0].get("staff_user_id")},
        new_data={"staff_user_id": row.get("staff_user_id")},
        metadata={"what": "team_member_link"},
    )
    return row


def _log_pf_election_change(current_user: dict, employee_id, old: Optional[dict],
                            new: dict) -> None:
    """Write the employer's PF election to the edit log, old values beside new.

    The election is the EMPLOYER'S ASSERTION that a joint option exists (paragraph 9(4) of the Employees' Provident Funds Scheme,
    2026), and it decides money in somebody's pay and the
    EPF wage on a statutory return. WHO recorded it and WHEN is the fact an
    inspector asks for, and the withdrawal clears the date and reference from
    the row (the database holds them only beside an election that is true), so
    the edit log is where the earlier values survive. The auth id is the actor,
    as `audit_log.actor_id` takes (tests/test_the_audit_log_names_one_kind_of_actor).
    """
    from services.audit_service import log_event
    keys = pf_election.ALL_KEYS
    log_event(
        current_user["firm_id"], "payroll_employee", str(employee_id or ""),
        "create" if old is None else "update",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        old_data=None if old is None else {k: old.get(k) for k in keys},
        new_data={k: new.get(k) for k in keys},
        metadata={"what": "pf_on_actual_wages_election"},
    )


def import_employees(*, data: EmployeeImportIn, current_user: dict):
    """A whole employee file, validated as a whole and refused as a whole.

    WHAT THIS REPLACES. The browser validated the spreadsheet — PAN's shape,
    Aadhaar's truncation, the default HRA — and then POSTed /employees once per
    row in a loop. Three problems, and the third is the one that hurt:

      * business logic in the frontend, which the house rules forbid;
      * one Singapore-to-Mumbai round trip per employee;
      * IT ACCEPTED PART OF A FILE. Thirty-one of fifty employees landed and the
        CA had no way to tell which nineteen were missing. Fixing the file and
        re-importing then created a SECOND copy of the thirty-one, because
        nothing identified an employee across two imports.

    Migration 333's `employee_code` is that identity, so a row whose code is
    already on file UPDATES rather than duplicates, and re-importing a corrected
    file is safe. Which is the only way "fix the spreadsheet and upload it
    again" can be the answer to a refusal.

    All-or-nothing, and there is no lenient mode to turn on: a partially
    imported payroll master is never what anybody wanted.
    """
    assert_client_access(current_user, data.client_id)
    from domain.payroll import employee_import as importer

    db = _db()

    assert_practice_payroll_is_the_partners(data.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], data.client_id)

    # ONE query for every code already on file, not one per row — the whole
    # reason this endpoint exists is that the per-row shape crossed a region
    # boundary fifty times.
    # The identifiers come in the same read, so a row that would empty one on file is refused without a second query (POST-A-472).
    existing = (db.table("payroll_employees").select("id, employee_code, pt_state, pf_applicable, eps_eligible, " + ", ".join(EMPLOYEE_IDENTIFIERS))
                .eq("firm_id", current_user["firm_id"])
                .eq("client_id", data.client_id).execute().data) or []
    existing_by_code = importer.code_index(existing)

    result = importer.validate(data.rows, existing_by_code=existing_by_code, centres=_centres_a_file_names(db, current_user["firm_id"], data),
                               with_no_state=frozenset(r["id"] for r in existing if not str(r.get("pt_state") or "").strip()),
                               pension_not_said=frozenset(r["id"] for r in existing if not r.get("pf_applicable") and r.get("eps_eligible", True) is None))
    # An update row is the edit of an employee, so a blank cell over an identifier on file is refused in the edit's own sentence, keyed to
    # the spreadsheet row, and the whole file with it (POST-A-472). A column the file does not carry is not written at all (the importer).
    stored_by_id = {r["id"]: r for r in existing}
    for n, employee_id, emptied in result.emptied_identifiers:
        removed = removed_identifier_problem(EmployeeUpdateIn.model_construct(**{k: None for k in emptied}),
                                             stored_by_id.get(employee_id) or {}, EMPLOYEE_IDENTIFIERS, why=EMPLOYEE_IDENTIFIER_WHY)
        if removed:
            result.problems.append(f"Row {n}: {removed}")
    if not result.ok:
        # 422, not 400: the request is well-formed and the CONTENT is what is
        # refused. Every problem comes back at once, keyed to the row number the
        # CA sees in their spreadsheet — a file fixed one error at a time is a
        # file uploaded nineteen times.
        raise HTTPException(status_code=422, detail={
            "message": f"{len(result.problems)} problem(s); nothing was imported.",
            "problems": result.problems,
        })
    conflicts = _pf_election_conflicts_in_import(
        db, current_user["firm_id"], result.to_update)
    if conflicts:
        raise HTTPException(status_code=422, detail={
            "message": f"{len(conflicts)} problem(s); nothing was imported.",
            "problems": conflicts,
        })
    if data.dry_run:
        return {**result.summary(), "dry_run": True}

    created = 0
    if result.to_create:
        rows = [{**payload, "firm_id": current_user["firm_id"],
                 "client_id": data.client_id, "status": "active"}
                for payload in result.to_create]
        # One insert for the whole file. PostgREST takes a list, so fifty
        # employees are one round trip rather than fifty.
        created = len((db.table("payroll_employees").insert(rows).execute().data) or [])

    updated = 0
    for employee_id, payload in result.to_update:
        # An UPDATE per employee, unavoidably: each targets a different id, and
        # a bulk upsert would need every column of every row restated. This is
        # the branch a REPEATED import takes, not the first one, and a corrected
        # file usually changes a handful of people rather than all of them.
        (db.table("payroll_employees").update(payload)
         .eq("id", employee_id).eq("firm_id", current_user["firm_id"]).execute())
        updated += 1

    timeline_service.log(
        data.client_id, "work", "Employees Imported",
        f"{created} added, {updated} updated from a bulk import", "info",
        firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))
    return {"ok": True, "problems": [],
                               "created": created, "updated": updated, "notices": result.notices}


def _centres_a_file_names(db, firm_id: str, data: EmployeeImportIn) -> dict[str, str]:
    """The client's cost centres by code and by name, read only for a file that has the column (POST-A-965)."""
    from domain.payroll.employee_import import centre_index
    if not any(str(key).strip().lower() == "cost_centre" for row in data.rows for key in (row or {})):
        return {}
    return centre_index(cost_centre_service.list_centres(db, firm_id, data.client_id))


def _pf_election_conflicts_in_import(db, firm_id: str,
                                     to_update: list) -> list[str]:
    """Rows that would switch PF off for an employee with a recorded election.

    The import never sets the election (payroll-22: it is the employer's
    assertion of a joint request and is recorded one employee at a time), but an
    UPDATE row always writes `pf_applicable`, and the database refuses PF off
    beside an election. Left to Postgres that is a CHECK violation halfway
    through a file whose whole contract is all-or-nothing, so it is refused up
    front, row by row, in the importer's own voice. Reads only when some row
    switches PF off.
    """
    off = {emp_id: payload for emp_id, payload in to_update
           if payload.get("pf_applicable") is False}
    if not off:
        return []
    stored = (db.table("payroll_employees")
              .select("id, name, employee_code, pf_on_actual_wages")
              .eq("firm_id", firm_id).in_("id", list(off)).execute().data) or []
    return [
        f"{row.get('employee_code') or row.get('name') or row['id']}: PF is "
        f"switched off in the file but this employee has an election to "
        f"contribute on actual wages above the ceiling. Withdraw the election "
        f"on the employee first."
        for row in stored if row.get(pf_election.ELECTION) is True
    ]


def update_employee(*, employee_id: str, data: EmployeeUpdateIn, current_user: dict):
    client_id = payroll_scope._assert_employee_scope(_db(), current_user, employee_id)
    db = _db()
    # POST-A-399. A designation or a department the person emptied is cleared (written NULL); every other null still reads "not sent".
    update = patch_dict(data)
    centre_or_refuse(db, current_user["firm_id"], str(client_id), update.get("cost_centre_id"))
    # An identifier emptied over a stored one is refused in a sentence rather than kept while the screen says "saved". The row is read only when
    # the request sent one of them empty.
    # The employee code and the date of birth are corrected and not removed the same way, each with its own reason (EMPLOYEE_KEPT_FACTS).
    kept = (*EMPLOYEE_IDENTIFIERS, *EMPLOYEE_KEPT_FACTS)
    if any(k in data.model_fields_set and not str(getattr(data, k) or "").strip() for k in kept):
        held = (db.table("payroll_employees").select(", ".join(kept))
                .eq("id", employee_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data) or {}
        removed = removed_identifier_problem(data, held, EMPLOYEE_IDENTIFIERS, why=EMPLOYEE_IDENTIFIER_WHY)
        for field, (label, why) in EMPLOYEE_KEPT_FACTS.items():
            removed = removed or removed_identifier_problem(data, held, {field: label}, why=why)
        if removed:
            raise HTTPException(status_code=422, detail=removed)
    # The PF election (payroll-22) is judged against the row it lands on: a
    # request that switches PF off beside a recorded election, or hangs a date
    # on an election that is not made, is refused in a sentence rather than by
    # the database's CHECK. The row is read only when the request touches the
    # election or switches PF OFF, so every other edit is the one it was.
    stored = None
    if pf_election.needs_stored_row(update):
        stored = (db.table("payroll_employees")
                  .select("pf_applicable, pf_on_actual_wages, "
                          "pf_on_actual_wages_from, pf_on_actual_wages_reference")
                  .eq("id", employee_id).eq("firm_id", current_user["firm_id"])
                  .maybe_single().execute().data) or {}
        plan = pf_election.plan_update(stored, update)
        if plan.problems:
            raise HTTPException(status_code=422, detail=" ".join(plan.problems))
        update.update(plan.changes)
    # Somebody BROUGHT INTO the provident fund whose record does not say whether they are in the pension scheme (POST-A-998). Read only then. One already in it
    # is named by the run, and a change to something else on their record is not held up.
    if update.get("pf_applicable") and update.get("eps_eligible") is None:
        held = (db.table("payroll_employees").select("pf_applicable, eps_eligible")
                .eq("id", employee_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data) or {}
        if not held.get("pf_applicable") and (problem := pf_terms.membership_not_said(True, held.get("eps_eligible"))):
            raise HTTPException(status_code=422, detail=problem)
    # THE STATE'S PROFESSIONAL TAX FOLLOWS FROM THE STATE (POST-A-996). A State recorded for the first time, with nothing said of the tax, brings its tax with
    # it; where one was on file, a recorded "no" is a person its Act leaves out and stays. The row is read only then.
    if update.get("pt_state") and update.get("pt_applicable") is None:
        held = (db.table("payroll_employees").select("pt_state")
                .eq("id", employee_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data) or {}
        if not str(held.get("pt_state") or "").strip():
            update["pt_applicable"] = True
    # FIXED-TERM EMPLOYMENT (POST-A-526, migration 770). Withdrawing it clears the contract's end date with it, and an end date sent alone
    # lands only on an employee who IS on a fixed term, in a sentence rather than by the database's CHECK. The row is read only then.
    if update.get("fixed_term_employment") is False:
        update["fixed_term_end_date"] = None
    elif update.get("fixed_term_end_date") and update.get("fixed_term_employment") is not True:
        held = (db.table("payroll_employees").select("fixed_term_employment")
                .eq("id", employee_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data) or {}
        if held.get("fixed_term_employment") is not True:
            raise HTTPException(status_code=422, detail="A contract end date belongs to a fixed-term employee: tick fixed-term employment, or leave the date out.")
    row = db.table("payroll_employees").update(update).eq("id", employee_id).eq("firm_id", current_user["firm_id"]).execute()
    if stored is not None and any(k in update for k in pf_election.ALL_KEYS):
        after = (row.data or [{}])[0]
        before = {k: stored.get(k) for k in pf_election.ALL_KEYS}
        now = {k: after.get(k, update.get(k)) for k in pf_election.ALL_KEYS}
        if before != now:
            _log_pf_election_change(current_user, employee_id, before, now)
    return contributions._without_papers((row.data or [{}])[0])


def _payroll_retention_refusal(db, firm_id: str, slips: list[dict]) -> str:
    """Why this employee's payroll record cannot be erased, naming the statute
    and the date.

    The LATEST month drives it: retention runs from the financial year the
    record belongs to, so the most recent payslip is the one whose duty expires
    last. A month that cannot be read is skipped rather than guessed — and if
    none can be read the refusal falls back to the category-level sentence,
    which still names the statutes and still refuses.
    """
    # Bounded by the months this employee was paid for, not by transaction
    # volume — a career is a few hundred rows — and it runs only on the refusal
    # path of a Partner-initiated delete.
    run_ids = [s["run_id"] for s in slips if s.get("run_id")]
    runs: list = []
    if run_ids:
        runs = (db.table("payroll_runs").select("month")
                .in_("id", run_ids).eq("firm_id", firm_id).execute().data or [])

    # Parsed, not sorted as text: '2026-6' beside '2026-12' orders wrongly as a
    # string and would pick the earlier month, understating the retention by a
    # year. An unreadable month is dropped here rather than guessed.
    starts: list[date] = []
    for run in runs:
        try:
            year, month = str(run.get("month") or "").split("-")[:2]
            starts.append(date(int(year), int(month), 1))
        except (ValueError, TypeError):
            # An unreadable month is dropped rather than guessed (the note above the loop says why it is parsed).
            continue

    fy = ist_fy_label(max(starts)) if starts else None

    decision = dpdp_retention.erasure_decision("payroll", fy_label=fy)
    if decision.erasable:
        # EVERY DUTY HAS LAPSED, AND THE DELETE IS STILL REFUSED (POST-B-296, the owner's decision of 1-12-2026: a request to erase is
        # refused with a clear written reason while the data sits in records that are kept). The sentence below used to append "the
        # record stays, which is what the duty above requires" to a reason that said nothing refuses erasure, which contradicted itself
        # on the day the duty lapsed. The reason after that day is the books, as the customer, vendor and bank-account deletes say.
        return ("Statutory retention over this employee's payroll records has lapsed: no law now requires them kept. The employee "
                "still cannot be permanently deleted, because their payslips belong to this client's payroll runs (a released run is "
                "posted to the books, and the PF, ESI and TDS returns are prepared from the runs), and deleting the employee would take "
                "the payslips with it. To remove this employee from active payroll, deactivate them (mark resigned/terminated) instead.")
    return (f"{decision.reason} To remove this employee from active payroll, "
            f"deactivate them (mark resigned/terminated) instead — the record "
            f"stays, which is what the duty above requires.")


def delete_employee(*, employee_id: str, current_user: dict):
    """Hard-delete an employee — allowed ONLY when they have never appeared in a
    payroll run. An employee with payslips is part of the statutory record (Form
    16, 24Q, PF/ESI returns) and must be preserved: the caller should deactivate
    (PATCH status=resigned/terminated) instead, so history stays intact. Mirrors
    the customer/vendor "delete-if-unused, else deactivate" guard."""
    payroll_scope._assert_employee_scope(_db(), current_user, employee_id)
    db = _db()

    # Firm-scoped existence check (maybe_single: another firm's row 404s as missing).
    emp = (db.table("payroll_employees").select("id, name, client_id, attachments")
           .eq("id", employee_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data)
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    # The refusal has to say WHICH LAW and UNTIL WHEN, not merely that a row
    # points at this one. An employee asking to be erased under DPDP is a data
    # principal exercising a right, and "this employee has payroll history" is
    # not an answer to it — it names no statute, and it never lapses, so it
    # would still refuse in 2050. domain/dpdp/retention.py holds the position;
    # the run's month gives the financial year each duty is measured from.
    slips = (db.table("payroll_slips").select("run_id")
             .eq("employee_id", employee_id).execute().data or [])
    if slips:
        raise HTTPException(
            status_code=409,
            detail=_payroll_retention_refusal(db, current_user["firm_id"], slips),
        )
    # Their papers (POST-A-736) are named by this row and by nothing else, so a proof of identity would be left in storage with nobody able to see it.
    if emp.get("attachments"):
        raise HTTPException(status_code=409, detail="Papers are kept with this employee's record. Take them off first (open the employee, Papers), and then delete it.")

    db.table("payroll_employees").delete().eq("id", employee_id).eq("firm_id", current_user["firm_id"]).execute()
    timeline_service.log(emp["client_id"], "work", "Employee Deleted",
        f"{emp.get('name', 'Employee')} removed from payroll (no payroll history)", "info",
        firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))
    return {"id": employee_id, "deleted": True}


def invite_employee_portal(*, employee_id: str, data: EmployeePortalInviteIn, current_user: dict):
    """Invite one employee to the payslip portal: the server mails them a single-use activation link.

    THE LINK IS RETURNED TO NOBODY (POST-A-552). It signs its holder in as the invitation's address, so it exists only
    in the mail the server sends; the answer says whether that mail went (`mail.sent`, and `mail.problem` in one
    sentence when it did not). Re-inviting mints a new link and the earlier one stops working.
    """
    payroll_scope._assert_employee_scope(_db(), current_user, employee_id)
    result = employee_portal_service.invite_employee(
        current_user["firm_id"], employee_id, str(data.email), actor=current_user)
    return result


def revoke_employee_portal(*, employee_id: str, current_user: dict):
    """Withdraw portal access. Clears the identity binding as well as the flag,
    so re-enabling later cannot silently restore an ex-employee's access."""
    payroll_scope._assert_employee_scope(_db(), current_user, employee_id)
    return employee_portal_service.revoke_employee_portal(
        current_user["firm_id"], employee_id, actor=current_user)


def employee_portal_status(*, employee_id: str, current_user: dict):
    """Whether this employee has been invited / activated. Never returns the
    token hash."""
    emp_client = payroll_scope._assert_employee_scope(_db(), current_user, employee_id)
    personal_data_access.record(current_user, kind="payroll", what="an employee's portal status",
                                route="/api/payroll/employees/{employee_id}/portal-status", client_id=emp_client,
                                record_type="payroll_employee", record_id=employee_id)
    return employee_portal_service.portal_status(
        current_user["firm_id"], employee_id, actor=current_user)
