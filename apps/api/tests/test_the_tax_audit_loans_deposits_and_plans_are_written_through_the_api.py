"""The Tax Audit tracker, the Loans and Fixed Deposits screen and the Section 80 planner read and write through the API (POST-B-014).

THE RULES UNDER TEST
    * Tax audits (`services/tax_audit_service.py`, `routers/tax_audits.py`):
        - an audit recorded as completed or filed, or a change to one that is, needs `income_tax:approve` (migration 496's line),
          asked of the person;
        - an audit recorded as completed or filed carries an audit date that has come, and one recorded as filed a filing date
          that has come, India's day, asked on a new audit, on a status change and when that day changes (migration 584's rule,
          in the trigger's own words), so a legacy row is not locked by an unrelated edit;
        - a client and year hold one audit, and a second is refused in words with nothing written;
        - the list is one year's audits of the clients the caller reaches, newest first;
        - an audit that BECOMES filed closes the calendar's Tax Audit obligation for its own year, through the one closing walk,
          with the filing date and acknowledgement number, and writes its UDIN on the obligation once; a caller without
          Compliance access, a year with no obligation and an obligation already filed are said, never raised;
        - an audit of another firm, or of a client the firm does not hold, is the fixed 404.
    * Loans and fixed deposits: the lists carry the client's name in the shape the screen reads and narrow to the clients the
      caller reaches; a new row is ACTIVE, refused for a client of another firm, and the screen's own checks are asked again.
    * The Section 80 plan: one per client and year, changed in place on a second save, and every figure a whole number of paise.
    * The screens name none of the four tables any more (a guard in apps/web holds that side).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import routers.loans_and_deposits as loans_router
import routers.tax_audits as audits_router
import routers.tax_planning as plans_router
from services import loans_and_deposits_service as LD
from services import tax_audit_service as TA
from services import tax_planning_service as TP
from tests._schema_checked_db import SchemaCheckedDB

FIRM, OTHER_FIRM = "00000000-0000-4000-8000-00000000f001", "00000000-0000-4000-8000-00000000f002"
CLIENT, OTHER_CLIENT, ELSEWHERE = ("00000000-0000-4000-8000-0000000000c1", "00000000-0000-4000-8000-0000000000c2",
                                   "00000000-0000-4000-8000-0000000000c9")
ITS_CLIENTS = {FIRM: [OTHER_CLIENT, ELSEWHERE, CLIENT]}
ITS_MEMBERS = {FIRM: ["u-1"]}
TODAY = date(2026, 12, 4)
TOMORROW = date(2026, 12, 5)


def _audit(aid, client_id=CLIENT, fy="2025-26", **over):
    return {"id": aid, "firm_id": FIRM, "client_id": client_id, "financial_year": fy, "form_type": "3CB-3CD",
            "status": "in_progress", "auditor_name": "R. Iyer", "audit_date": None, "filing_date": None, "udin": None,
            "ack_number": None, "turnover_paise": 0, "created_at": f"2026-11-0{aid[-1]}T05:00:00+00:00", **over}


def _db(**tables) -> SchemaCheckedDB:
    base = {"clients": [{"id": CLIENT, "firm_id": FIRM, "client_name": "Sharma"},
                        {"id": OTHER_CLIENT, "firm_id": FIRM, "client_name": "Mehta"},
                        {"id": ELSEWHERE, "firm_id": OTHER_FIRM, "client_name": "Elsewhere"}],
            "tax_audits": [], "loans": [], "fixed_deposits": [], "tax_planning_records": []}
    base.update({k: [dict(r) for r in v] for k, v in tables.items()})
    return SchemaCheckedDB(base)


def _fields(**over):
    return {"form_type": "3CB-3CD", "status": "in_progress", "auditor_name": " R. Iyer ", "audit_date": None,
            "filing_date": None, "udin": None, "ack_number": None, "turnover_paise": 12_00_00_000_00, **over}


def _refused(fn, status) -> str:
    with pytest.raises(TA.TaxAuditRefused) as e:
        fn()
    assert e.value.status_code == status, e.value.sentence
    return e.value.sentence


# ═══ Tax audits: the approver rule ═════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("status", ["completed", "filed"])
def test_an_audit_recorded_as_finished_needs_an_approver_and_nothing_is_written(status):
    db = _db()
    words = _refused(lambda: TA.create(db, db, FIRM, client_id=CLIENT, financial_year="2025-26",
                                       fields=_fields(status=status), may_approve=False, today=TODAY), 403)
    assert words == TA.APPROVER_ONLY and db.rows["tax_audits"] == []
    made = TA.create(db, db, FIRM, client_id=CLIENT, financial_year="2025-26", fields=_fields(status=status),
                     may_approve=True, today=TODAY)
    assert made["status"] == status and len(db.rows["tax_audits"]) == 1


def test_a_finished_audit_is_changed_only_by_an_approver_even_in_a_field_that_is_not_its_status():
    db = _db(tax_audits=[_audit("a1", status="completed", audit_date="2026-09-20")])
    current = TA.get(db, FIRM, "a1")
    fields = _fields(status="completed", audit_date=date(2026, 9, 20), auditor_name="Another")
    assert _refused(lambda: TA.update(db, db, FIRM, current, fields=fields, may_approve=False, today=TODAY), 403) \
        == TA.APPROVER_ONLY
    assert db.rows["tax_audits"][0]["auditor_name"] == "R. Iyer"
    TA.update(db, db, FIRM, current, fields=fields, may_approve=True, today=TODAY)
    assert db.rows["tax_audits"][0]["auditor_name"] == "Another"


def test_an_audit_in_progress_is_saved_by_anyone_who_may_write_and_its_text_is_trimmed():
    db = _db()
    made = TA.create(db, db, FIRM, client_id=CLIENT, financial_year="2025-26", fields=_fields(udin="  "), may_approve=False,
                     today=TODAY)
    [row] = db.rows["tax_audits"]
    assert row["auditor_name"] == "R. Iyer" and row["udin"] is None and row["firm_id"] == FIRM
    assert made["id"] == row["id"] and row["turnover_paise"] == 12_00_00_000_00


# ═══ Tax audits: the dates (migration 584's rule, in its own words) ═════════════════════════════════════════════════════

@pytest.mark.parametrize("over, words", [
    ({"status": "completed", "audit_date": TOMORROW}, "The audit date of a tax audit recorded as completed cannot be 05 Dec 2026"),
    ({"status": "filed", "audit_date": TODAY, "filing_date": TOMORROW},
     "The filing date of a tax audit recorded as filed cannot be 05 Dec 2026"),
])
def test_a_finished_audit_carries_no_day_that_has_not_come(over, words):
    db = _db()
    sentence = _refused(lambda: TA.create(db, db, FIRM, client_id=CLIENT, financial_year="2025-26", fields=_fields(**over),
                                          may_approve=True, today=TODAY), 422)
    assert sentence.startswith(words) and "today in India is 04 Dec 2026" in sentence and db.rows["tax_audits"] == []


def test_an_audit_not_yet_done_may_carry_a_planned_day():
    db = _db()
    TA.create(db, db, FIRM, client_id=CLIENT, financial_year="2025-26",
              fields=_fields(status="in_progress", audit_date=TOMORROW, filing_date=TOMORROW), may_approve=False, today=TODAY)
    assert db.rows["tax_audits"][0]["audit_date"] == "2026-12-05"


def test_a_legacy_row_is_not_locked_by_an_unrelated_edit_but_a_changed_day_is_asked():
    db = _db(tax_audits=[_audit("a1", status="completed", audit_date="2026-12-05")])
    current = TA.get(db, FIRM, "a1")
    TA.update(db, db, FIRM, current, fields=_fields(status="completed", audit_date=TOMORROW, auditor_name="Kept"),
              may_approve=True, today=TODAY)
    assert db.rows["tax_audits"][0]["auditor_name"] == "Kept"
    current = TA.get(db, FIRM, "a1")
    assert "cannot be 06 Dec 2026" in _refused(lambda: TA.update(
        db, db, FIRM, current, fields=_fields(status="completed", audit_date=date(2026, 12, 6)), may_approve=True,
        today=TODAY), 422)


# ═══ Tax audits: one per client and year, and the list ══════════════════════════════════════════════════════════════════

def test_a_second_audit_for_the_same_client_and_year_is_refused_and_nothing_is_written():
    db = _db(tax_audits=[_audit("a1")])
    assert _refused(lambda: TA.create(db, db, FIRM, client_id=CLIENT, financial_year="2025-26", fields=_fields(),
                                      may_approve=True, today=TODAY), 409) == TA.ALREADY_RECORDED
    assert len(db.rows["tax_audits"]) == 1
    assert TA.find_for(db, FIRM, CLIENT, "2025-26")["id"] == "a1"
    assert TA.find_for(db, FIRM, CLIENT, "2024-25") is None


def test_the_list_is_one_years_audits_of_the_clients_the_caller_reaches_newest_first():
    db = _db(tax_audits=[_audit("a1"), _audit("a2", client_id=OTHER_CLIENT), _audit("a3", fy="2024-25"),
                         {**_audit("a4"), "firm_id": OTHER_FIRM}])
    assert [a["id"] for a in TA.list_audits(db, FIRM, "2025-26", allowed_client_ids=None)] == ["a2", "a1"]
    assert [a["id"] for a in TA.list_audits(db, FIRM, "2025-26", allowed_client_ids={CLIENT})] == ["a1"]
    assert TA.list_audits(db, FIRM, "2025-26", allowed_client_ids=set()) == []


# ═══ Tax audits: the calendar ════════════════════════════════════════════════════════════════════════════════════════

class _Calendar:
    def __init__(self, rows):
        self.rows = rows
        self.walked, self.noted = [], []

    def find_all(self, *, firm_id, client_id, compliance_type):
        return [r for r in self.rows if r["firm_id"] == firm_id and r["client_id"] == client_id
                and r["compliance_type"] == compliance_type]


@pytest.fixture
def calendar(monkeypatch):
    import repositories.compliance_records_repository as repo_mod
    from services import compliance_record_service as crs_mod
    cal = _Calendar([{"id": "ob-25", "firm_id": FIRM, "client_id": CLIENT, "compliance_type": "Income Tax",
                      "obligation_type": "TAX_AUDIT", "period_start": "2025-04-01", "period_end": "2026-03-31",
                      "status": "Not Started", "notes": "Chase the auditor"},
                     {"id": "ob-24", "firm_id": FIRM, "client_id": CLIENT, "compliance_type": "Income Tax",
                      "obligation_type": "TAX_AUDIT", "period_start": "2024-04-01", "period_end": "2025-03-31",
                      "status": "Filed", "notes": None}])
    monkeypatch.setattr(repo_mod.compliance_records_repo, "find_all", cal.find_all)

    def walk(record, **kw):
        cal.walked.append((record["id"], kw["filed_date"], kw["arn"]))
        record["status"] = "Filed"
        return TA.answer("closed", "closed", record["id"])
    monkeypatch.setattr(TA, "mark_filed_and_answer", walk)

    def note(record_id, data, firm_id=None, actor=None):
        cal.noted.append((record_id, data["notes"]))
    monkeypatch.setattr(crs_mod.compliance_record_service, "update_record", note)
    return cal


def test_an_audit_that_becomes_filed_closes_its_own_years_obligation_and_notes_its_udin_once(calendar):
    out = TA.close_obligation(firm_id=FIRM, client_id=CLIENT, financial_year="2025-26", filing_date="2026-09-29",
                              ack_number="ACK-1", udin="26012345ABCDEFGH12", actor={"id": "u"}, may_write_compliance=True)
    assert out["state"] == "closed" and out["obligation_id"] == "ob-25"
    assert calendar.walked == [("ob-25", "2026-09-29", "ACK-1")]
    assert calendar.noted == [("ob-25", "Chase the auditor\nUDIN 26012345ABCDEFGH12 (from the Tax Audit tracker)")]


def test_the_obligation_is_left_as_it_is_when_it_cannot_or_need_not_close(calendar):
    kwargs = dict(firm_id=FIRM, client_id=CLIENT, filing_date="2026-09-29", ack_number="A", udin=None, actor=None)
    assert TA.close_obligation(financial_year="2025-26", may_write_compliance=False, **kwargs)["state"] == "not_allowed"
    assert TA.close_obligation(financial_year="2024-25", may_write_compliance=True, **kwargs)["state"] == "already_filed"
    assert TA.close_obligation(financial_year="2023-24", may_write_compliance=True, **kwargs)["state"] == \
        "not_on_the_calendar"
    assert calendar.walked == []


def test_only_a_move_into_filed_closes_anything():
    assert TA.becomes_filed("filed", "completed") and TA.becomes_filed("filed", None)
    assert not TA.becomes_filed("filed", "filed") and not TA.becomes_filed("completed", "in_progress")


# ═══ Tax audits: the routes ═══════════════════════════════════════════════════════════════════════════════════════════

USER = {"id": "u-1", "auth_user_id": "a-1", "firm_id": FIRM, "role": "Manager", "email": "m@firm.in"}


@pytest.fixture
def routed(monkeypatch):
    db = _db(tax_audits=[_audit("a1"), {**_audit("00000000-0000-4000-8000-0000000000a9", client_id=ELSEWHERE), "firm_id": OTHER_FIRM}])
    for mod in (audits_router, plans_router, loans_router):
        monkeypatch.setattr(mod, "_reader", lambda: db)
    monkeypatch.setattr(audits_router, "_writer", lambda: db)
    monkeypatch.setattr(loans_router, "_writer", lambda: db)
    monkeypatch.setattr(plans_router.db_provider, "privileged_for", lambda d: db)
    monkeypatch.setattr(plans_router.db_provider, "service_db", lambda: db)
    return db


def _http(fn, status) -> str:
    with pytest.raises(HTTPException) as e:
        fn()
    assert e.value.status_code == status, e.value.detail
    return e.value.detail


def test_an_audit_of_another_firm_or_a_missing_one_is_the_fixed_404(routed):
    body = audits_router.TaxAuditFields(status="in_progress")
    for aid in ("00000000-0000-4000-8000-0000000000a9", "00000000-0000-4000-8000-0000000000ff"):
        assert _http(lambda aid=aid: audits_router.update_tax_audit(aid, body, current_user=USER), 404) == TA.NOT_FOUND
    new = audits_router.TaxAuditIn(client_id=ELSEWHERE, financial_year="2025-26")
    assert _http(lambda: audits_router.create_tax_audit(new, current_user=USER), 404) == "Client not found"


def test_an_executive_cannot_record_an_audit_as_filed_through_the_route(routed):
    new = audits_router.TaxAuditIn(client_id=OTHER_CLIENT, financial_year="2025-26", status="filed",
                                   audit_date=TODAY, filing_date=TODAY)
    exec_user = {**USER, "role": "Executive"}
    assert _http(lambda: audits_router.create_tax_audit(new, current_user=exec_user), 403) == TA.APPROVER_ONLY


def test_the_routes_list_find_and_save(routed, monkeypatch):
    monkeypatch.setattr(audits_router, "ist_today", lambda: TODAY)
    listed = audits_router.list_tax_audits("2025-26", current_user=USER)["data"]["audits"]
    assert [a["id"] for a in listed] == ["a1"]
    assert audits_router.existing_tax_audit(CLIENT, "2025-26", current_user=USER)["data"]["audit"]["id"] == "a1"
    made = audits_router.create_tax_audit(audits_router.TaxAuditIn(client_id=OTHER_CLIENT, financial_year="2025-26"),
                                          current_user=USER)["data"]
    assert made["audit"]["client_id"] == OTHER_CLIENT and made["obligation"] is None


# ═══ Loans and fixed deposits ═════════════════════════════════════════════════════════════════════════════════════════

def _loan(**over):
    return {"client_id": CLIENT, "loan_type": "term_loan", "lender_name": " HDFC Bank ", "account_number": None,
            "principal_paise": 12_50_000_00, "outstanding_paise": 10_00_000_00, "interest_rate_percent": Decimal("9.5"),
            "emi_paise": None, "disbursement_date": date(2025, 4, 1), "maturity_date": None, "notes": "", **over}


def _deposit(**over):
    return {"client_id": CLIENT, "bank_name": "SBI", "fd_number": "FD-1", "principal_paise": 5_00_000_00,
            "interest_rate_percent": Decimal("7.10"), "start_date": date(2025, 4, 1), "maturity_date": date(2026, 4, 1),
            "maturity_amount_paise": 5_36_000_00, "maturity_amount_is_estimate": True, "is_auto_renewed": False,
            "tds_applicable": True, "notes": None, **over}


def test_a_loan_and_a_deposit_are_recorded_active_with_the_clients_name():
    db = _db()
    loan = LD.record_loan(db, db, FIRM, _loan())
    dep = LD.record_deposit(db, db, FIRM, _deposit())
    [l_row], [d_row] = db.rows["loans"], db.rows["fixed_deposits"]
    assert l_row["status"] == "active" and l_row["lender_name"] == "HDFC Bank" and l_row["interest_rate_percent"] == "9.50"
    assert l_row["notes"] is None and loan["clients"] == {"name": "Sharma"}
    assert d_row["maturity_amount_is_estimate"] is True and dep["clients"] == {"name": "Sharma"}


@pytest.mark.parametrize("fn, over, status, words", [
    (LD.record_loan, {"client_id": ELSEWHERE}, 404, LD.CLIENT_NOT_FOUND),
    (LD.record_loan, {"lender_name": "  "}, 422, "Lender name is required."),
    (LD.record_loan, {"outstanding_paise": -1}, 422, "cannot be below nil"),
    (LD.record_deposit, {"client_id": ELSEWHERE}, 404, LD.CLIENT_NOT_FOUND),
    (LD.record_deposit, {"maturity_date": date(2025, 4, 1)}, 422, "Maturity date must be after start date."),
    (LD.record_deposit, {"maturity_amount_paise": 4_00_000_00, "maturity_amount_is_estimate": False}, 422, "cannot be less than the principal"),
])
def test_a_loan_or_deposit_the_rules_refuse_is_refused_in_words_and_nothing_is_written(fn, over, status, words):
    db = _db()
    make = _loan if fn is LD.record_loan else _deposit
    with pytest.raises(LD.RecordRefused) as e:
        fn(db, db, FIRM, make(**over))
    assert e.value.status_code == status and words in e.value.sentence
    assert db.rows["loans"] == [] and db.rows["fixed_deposits"] == []


def test_the_lists_carry_the_clients_name_and_narrow_to_the_callers_clients():
    db = _db(loans=[{"id": "l1", "firm_id": FIRM, "client_id": CLIENT, "loan_type": "cc", "lender_name": "A",
                     "principal_paise": 1, "outstanding_paise": 1, "interest_rate_percent": "1.00",
                     "disbursement_date": "2025-04-01", "status": "active", "created_at": "2026-01-01T00:00:00+00:00"},
                    {"id": "l2", "firm_id": FIRM, "client_id": OTHER_CLIENT, "loan_type": "cc", "lender_name": "B",
                     "principal_paise": 1, "outstanding_paise": 1, "interest_rate_percent": "1.00",
                     "disbursement_date": "2025-04-01", "status": "active", "created_at": "2026-02-01T00:00:00+00:00"}])
    assert [(r["id"], r["clients"]["name"]) for r in LD.list_loans(db, FIRM, allowed_client_ids=None)] == \
        [("l2", "Mehta"), ("l1", "Sharma")]
    assert [r["id"] for r in LD.list_loans(db, FIRM, allowed_client_ids={CLIENT})] == ["l1"]
    assert LD.list_deposits(db, FIRM, allowed_client_ids=None) == []


def test_the_loan_route_refuses_a_rate_with_three_decimals_before_anything_is_read():
    with pytest.raises(ValidationError):
        loans_router.LoanIn(**{**_loan(), "interest_rate_percent": Decimal("9.505")})
    with pytest.raises(ValidationError):
        loans_router.DepositIn(**_deposit(interest_terms="cumulative"))


# ═══ The Section 80 plan ═════════════════════════════════════════════════════════════════════════════════════════════

def test_a_plan_is_one_per_client_and_year_and_a_second_save_changes_it():
    db = _db()
    first = TP.save_plan(db, db, FIRM, client_id=CLIENT, financial_year="2025-26",
                         fields={"gross_income_paise": 15_00_000_00, "ppf_paise": 1_50_000_00, "regime": "old",
                                 "tax_paise": 1_00_000_00})
    TP.save_plan(db, db, FIRM, client_id=CLIENT, financial_year="2025-26",
                 fields={"gross_income_paise": 16_00_000_00, "regime": "new", "tax_paise": 90_000_00})
    [row] = db.rows["tax_planning_records"]
    assert row["id"] == first["id"] and row["gross_income_paise"] == 16_00_000_00 and row["ppf_paise"] == 0
    assert row["regime"] == "new" and TP.get_plan(db, FIRM, CLIENT, "2025-26")["tax_paise"] == 90_000_00
    assert TP.get_plan(db, FIRM, CLIENT, "2024-25") is None


def test_the_plan_route_refuses_a_figure_below_nil_and_a_client_of_another_firm(routed):
    with pytest.raises(ValidationError):
        plans_router.PlanIn(client_id=CLIENT, financial_year="2025-26", ppf_paise=-1)
    body = plans_router.PlanIn(client_id=ELSEWHERE, financial_year="2025-26")
    assert _http(lambda: plans_router.save_plan(body, current_user=USER), 404) == "Client not found"
    saved = plans_router.save_plan(plans_router.PlanIn(client_id=CLIENT, financial_year="2025-26", ppf_paise=10),
                                   current_user=USER)["data"]["plan"]
    assert saved["ppf_paise"] == 10 and routed.rows["tax_planning_records"][0]["firm_id"] == FIRM
