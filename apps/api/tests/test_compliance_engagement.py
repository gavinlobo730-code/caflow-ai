"""
Phase 4.4 — Compliance & Engagement Management (application-layer tests, mock mode).

Covers the pure obligation-generation specs (GST/TDS/ITR/Advance Tax/ROC/Audit) and
their statutory due dates, the escalation tier math, dashboard aggregation, the
assignment chain, the lifecycle workflow (valid + invalid transitions, incl. the new
Filed→Completed step), idempotent generation, engagement lifecycle transitions, audit
hooks, and firm/client isolation. Reuses the existing mock-aware repos so no DB is
required; the canonical entity is compliance_records (Decision 1).
"""
from datetime import date

import pytest
from fastapi import HTTPException

import services.compliance_obligation_service as ob
from services.compliance_record_service import VALID_TRANSITIONS, compliance_record_service
from repositories.compliance_records_repository import compliance_records_repo
from repositories.engagement_repository import engagement_repo
from repositories.client_repository import client_repo
from tests import stores

FIRM = "F1"
ITS_CLIENTS = {FIRM: ["CL-A"]}
ITS_MEMBERS = {FIRM: ["p9"]}
ITS_ROWS = {"users": [{"id": "p9", "firm_id": FIRM}]}
ACTOR = {"firm_id": FIRM, "auth_user_id": "u1", "email": "ca@f"}
FY = "2025-26"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    stores.FEE_ENGAGEMENTS_ROWS.clear()
    stores.FEE_ENGAGEMENTS.clear()
    stores.CLIENT_SALES_INVOICES.clear()
    clients_snapshot = list(stores.CLIENTS_ROWS)
    # Capture audit; silence timeline (both imported lazily inside the service).
    audit: list = []
    import services.audit_service as au
    import services.timeline_service as ts
    monkeypatch.setattr(au, "log_event", lambda *a, **k: audit.append((a, k)))
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    yield {"audit": audit}
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    stores.FEE_ENGAGEMENTS_ROWS.clear()
    stores.FEE_ENGAGEMENTS.clear()
    stores.CLIENT_SALES_INVOICES.clear()
    stores.CLIENTS_ROWS[:] = clients_snapshot
    stores.CLIENTS.clear()
    stores.CLIENTS.update({c["id"]: c for c in stores.CLIENTS_ROWS})


def _client(client_id, firm=FIRM, gstin="27AAPFU0939F1ZV"):
    # gstin defaults to a registered client (a real, check-digit-valid GSTIN
    # from tests/fixtures/gstin.json) because every existing caller of this
    # helper is exercising GST obligation generation for a client assumed to
    # be registered — see test_the_fallback_generates_nothing_for_a_client_with_no_gstin_recorded
    # and test_an_active_gst_engagement_generates_nothing_for_a_client_with_no_gstin
    # for the unregistered case this default exists to keep apart from it.
    return client_repo.create({"id": client_id, "firm_id": firm, "client_name": f"Client {client_id}",
                               "gstin": gstin, "entity_type": "Private Limited"})


def _engagement(service_type, firm=FIRM, client="CL-1", assigned_to="prep-1",
                reviewer_id="rev-1", partner_id="ptr-1", status="Active"):
    return engagement_repo.create({
        "firm_id": firm, "client_id": client, "service_type": service_type,
        "fee_paise": 500000, "billing_cycle": "Monthly", "start_date": "2025-04-01",
        "status": status, "assigned_to": assigned_to, "reviewer_id": reviewer_id,
        "partner_id": partner_id,
    })


# ── Pure: obligation specs + statutory due dates ─────────────────────────────

def test_fy_helpers():
    assert ob.fy_end_year("2025-26") == 2026
    months = ob.fy_months("2025-26")
    assert months[0] == (2025, 4) and months[-1] == (2026, 3) and len(months) == 12


def test_gst_obligations_count_and_due_dates():
    specs = ob.obligations_for_service("GST Compliance", FY)
    assert len(specs) == 25                      # 12 GSTR-1 + 12 GSTR-3B + 1 GSTR-9
    by = {(s["obligation_type"], s["period_label"]): s for s in specs}
    assert by[("GSTR1", "GSTR-1 May 2025")]["due_date"] == "2025-06-11"   # CGST §37
    assert by[("GSTR3B", "GSTR-3B May 2025")]["due_date"] == "2025-06-20"  # CGST §39
    g9 = next(s for s in specs if s["obligation_type"] == "GSTR9")
    assert g9["due_date"] == "2026-12-31" and g9["compliance_type"] == "GST"


def test_tds_itr_advance_roc_audit_obligations():
    tds = ob.obligations_for_service("TDS Compliance", FY)
    # 24Q and 26Q, four quarters each (TDS-12 added the salary statement, which
    # Rule 31A(1) puts on the same four dates). 27Q is the conditional one and
    # this client has no non-resident vendor.
    # Eight quarterly statements (24Q + 26Q) plus the twelve monthly Rule
    # 30(2) deposits TDS-12's second half added — a different obligation with
    # a different date and a different penalty.
    assert len(tds) == 20
    assert sorted(s["obligation_type"] for s in tds) == \
        ["TDS24Q"] * 4 + ["TDS26Q"] * 4 + ["TDS_NON_SALARY_DEPOSIT"] * 12
    assert next(s for s in tds
                if "Q1" in s["period_label"])["due_date"] == "2025-07-31"
    # Rule 30(2): the seventh of the following month, except March.
    by_type = {s["obligation_type"]: s for s in tds
               if s["period_start"] == "2025-04-01"}
    assert by_type["TDS_NON_SALARY_DEPOSIT"]["due_date"] == "2025-05-07"
    march = next(s for s in tds if s["period_start"] == "2026-03-01")
    assert march["due_date"] == "2026-04-30"

    itr = ob.obligations_for_service("Income Tax Return", FY)
    assert len(itr) == 1 and itr[0]["due_date"] == "2026-07-31" and itr[0]["compliance_type"] == "Income Tax"

    adv = ob.obligations_for_service("Advance Tax", FY)
    assert len(adv) == 4
    assert sorted(s["due_date"] for s in adv) == ["2025-06-15", "2025-09-15", "2025-12-15", "2026-03-15"]

    roc = ob.obligations_for_service("ROC Compliance", FY)
    assert {s["obligation_type"] for s in roc} == {"MCA_AOC4", "MCA_MGT7"}
    assert next(s for s in roc if s["obligation_type"] == "MCA_AOC4")["due_date"] == "2026-10-30"

    # The s.44AB SPECIFIED DATE, not the return's. Explanation (ii) to s.44AB
    # (substituted by the Finance Act 2020, w.e.f. AY 2020-21) makes it "date
    # one month prior to the due date for furnishing the return of income under
    # sub-section (1) of section 139" — 30 September, not the 31 October this
    # asserted. Every audit client's calendar showed the report a month late,
    # on the obligation whose lateness carries s.271B at 0.5% of turnover.
    audit = ob.obligations_for_service("Statutory Audit", FY)
    assert len(audit) == 1 and audit[0]["obligation_type"] == "TAX_AUDIT"
    assert audit[0]["due_date"] == "2026-09-30"


def test_non_statutory_services_generate_nothing():
    assert ob.obligations_for_service("Accounting Outsourcing", FY) == []


def test_payroll_owes_three_deposits_every_month():
    """Payroll used to be asserted here, beside accounting, as generating
    nothing. That was true of the RETURN and false of the DEPOSIT.

    Running a payroll owes EPF (para 38(1)), ESI (reg. 31) and salary TDS
    (Rule 30(2)) to three authorities every month, and missing any of them
    costs interest — 12% plus damages up to the whole arrear under EPF s.7Q
    and s.14B, 1.5% a month from the date of deduction under s.201(1A)(ii).
    """
    p = ob.obligations_for_service("Payroll", FY)
    assert len(p) == 36, "three deposits x twelve months"
    assert {s["obligation_type"] for s in p} == {
        "EPF_DEPOSIT", "ESI_DEPOSIT", "TDS_SALARY_DEPOSIT"}
    assert {s["compliance_type"] for s in p} == {"Payroll"}

    def _due(kind, period_start):
        return next(s["due_date"] for s in p
                    if s["obligation_type"] == kind and s["period_start"] == period_start)

    # April 2025 wages: EPF and ESI on the 15th, TDS on the 7th.
    assert _due("EPF_DEPOSIT", "2025-04-01") == "2025-05-15"
    assert _due("ESI_DEPOSIT", "2025-04-01") == "2025-05-15"
    assert _due("TDS_SALARY_DEPOSIT", "2025-04-01") == "2025-05-07"

    # MARCH IS THE EXCEPTION. Tax deducted in March is due 30 April, not
    # 7 April — Rule 30(2)'s proviso, and the date most often missed.
    assert _due("TDS_SALARY_DEPOSIT", "2026-03-01") == "2026-04-30"
    assert _due("EPF_DEPOSIT", "2026-03-01") == "2026-04-15"

    # No professional tax: its date is per state and there is no single rule.
    # A missing date is a gap somebody notices; a wrong one is trusted.
    assert not [s for s in p if "professional" in s["period_label"].lower()]


def test_a_service_name_containing_the_letters_roc_is_not_an_roc_engagement():
    """`"roc" in s` was the test, and "roc" sits inside "p-ROC-essing".

    So "Payroll processing", "Invoice processing" and "Bookkeeping and
    processing" each generated AOC-4 and MGT-7 against a client that may not be
    a company at all — two ROC filings conjured out of the word "processing",
    in a calendar whose whole value is that its dates are right.
    """
    for name in ("Invoice processing", "Bookkeeping and processing"):
        assert ob.obligations_for_service(name, FY) == [], name

    payroll = ob.obligations_for_service("Payroll processing", FY)
    assert {s["compliance_type"] for s in payroll} == {"Payroll"}

    # And the real ones still match, including the abbreviation as a prefix.
    assert {s["obligation_type"] for s in ob.obligations_for_service("ROC Compliance", FY)} \
        == {"MCA_AOC4", "MCA_MGT7"}
    assert ob.obligations_for_service("GSTR-1 filing", FY), "gstr must still match gst"


def test_escalation_tier_thresholds():
    f = ob.escalation_tier
    assert f(-1) == "overdue"
    assert f(0) == "due_1" and f(1) == "due_1"
    assert f(2) == "due_3" and f(3) == "due_3"
    assert f(5) == "due_7" and f(7) == "due_7"
    assert f(8) is None


def test_dashboard_aggregation_pure():
    today = date(2026, 6, 1)
    recs = [
        {"status": "Not Started", "due_date": "2026-06-03", "preparer_id": "p1", "client_id": "c1"},  # due this week
        {"status": "In Progress", "due_date": "2026-06-20", "preparer_id": "p1", "client_id": "c1"},  # due this month
        {"status": "Not Started", "due_date": "2026-05-20", "preparer_id": "p2", "client_id": "c2"},  # overdue
        {"status": "Filed", "due_date": "2026-05-01", "preparer_id": "p1", "client_id": "c1"},        # closed (excluded)
    ]
    agg = ob.aggregate_dashboard(recs, today=today)
    assert agg["summary"] == {"total_obligations": 4, "open_obligations": 3,
                              "due_this_week": 1, "due_this_month": 2, "overdue": 1}
    p1 = next(s for s in agg["by_staff"] if s["key"] == "p1")
    assert p1["obligations"] == 2 and p1["overdue"] == 0
    c2 = next(s for s in agg["by_client"] if s["key"] == "c2")
    assert c2["overdue"] == 1


# ── Lifecycle transition map ─────────────────────────────────────────────────

def test_compliance_lifecycle_adds_completed():
    assert VALID_TRANSITIONS["Ready To File"] == ["Filed"]
    assert VALID_TRANSITIONS["Filed"] == ["Completed"]
    assert VALID_TRANSITIONS["Completed"] == []


# ── Generation (idempotent) + traceability ───────────────────────────────────

def test_generate_for_engagement_creates_obligations_idempotently():
    eng = _engagement("GST Compliance")
    res = ob.generate_for_engagement(FIRM, eng, FY, actor=ACTOR)
    assert res["generated"] == 25 and res["skipped"] == 0
    recs = compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-1")
    assert len(recs) == 25
    sample = recs[0]
    assert sample["engagement_id"] == eng["id"]
    assert sample["preparer_id"] == "prep-1" and sample["reviewer_id"] == "rev-1" and sample["approver_id"] == "ptr-1"
    assert sample["status"] == "Not Started" and sample["compliance_type"] == "GST"
    assert not sample.get("journal_entry_id")          # never an accounting event
    # idempotent re-run
    again = ob.generate_for_engagement(FIRM, eng, FY, actor=ACTOR)
    assert again["generated"] == 0 and again["skipped"] == 25
    assert len(compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-1")) == 25


def test_generate_due_only_active_engagements():
    _engagement("GST Compliance", client="CL-1", status="Active")
    _engagement("TDS Compliance", client="CL-2", status="Draft")     # not active → skipped
    res = ob.generate_due(FIRM, financial_year=FY, actor=ACTOR)
    assert res["generated"] == 25                                     # GST only
    assert {r["client_id"] for r in compliance_records_repo.find_all(firm_id=FIRM)} == {"CL-1"}


def test_generation_has_no_accounting_side_effects():
    eng = _engagement("Income Tax Return")
    ob.generate_for_engagement(FIRM, eng, FY, actor=ACTOR)
    assert stores.CLIENT_SALES_INVOICES == []                                  # no invoices/journals created


# ── No-engagement fallback ────────────────────────────────────────────────────
# A client with zero ACTIVE engagements previously got nothing generated at all —
# a regression risk once the frontend's unconditional seedComplianceCalendar()
# (which needed no engagement concept) is repointed at this generator. These
# prove the fallback restores that "every client gets baseline GST coverage"
# behaviour without overriding a client whose active engagement already scoped
# obligations deliberately (e.g. an ITR-only engagement should not also receive
# GST obligations as an unrequested side effect).

def test_generate_due_client_scoped_fallback_seeds_gst_only():
    _client("CL-NOENG")
    res = ob.generate_due(FIRM, client_id="CL-NOENG", financial_year=FY, actor=ACTOR)
    assert res["generated"] == 25 and res["skipped"] == 0
    recs = compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-NOENG")
    assert len(recs) == 25
    assert {r["obligation_type"] for r in recs} == {"GSTR1", "GSTR3B", "GSTR9"}
    assert all(r.get("engagement_id") is None for r in recs)
    # idempotent re-run
    again = ob.generate_due(FIRM, client_id="CL-NOENG", financial_year=FY, actor=ACTOR)
    assert again["generated"] == 0 and again["skipped"] == 25


def test_generate_due_active_engagement_client_excluded_from_fallback():
    """An ITR-only active engagement must not gain GST obligations as a side
    effect of the fallback — the fallback applies only to clients with zero
    active engagements, never on top of a deliberately-scoped one."""
    eng = _engagement("Income Tax Return", client="CL-ITR")
    res = ob.generate_due(FIRM, client_id="CL-ITR", financial_year=FY, actor=ACTOR)
    assert res["generated"] == 1                                     # ITR only, no GST fallback
    recs = compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-ITR")
    assert {r["obligation_type"] for r in recs} == {"ITR"}
    assert recs[0]["engagement_id"] == eng["id"]


def test_generate_due_firm_wide_applies_fallback_to_uncovered_clients_only():
    _engagement("GST Compliance", client="CL-WITH-ENG")   # active → covered, no fallback
    _client("CL-WITH-ENG")
    _client("CL-NO-ENG-A")
    _client("CL-NO-ENG-B")
    res = ob.generate_due(FIRM, financial_year=FY, actor=ACTOR)
    assert res["generated"] == 75                                    # 25 x 3 clients
    by_client = {}
    for r in compliance_records_repo.find_all(firm_id=FIRM):
        by_client.setdefault(r["client_id"], []).append(r)
    assert set(by_client) == {"CL-WITH-ENG", "CL-NO-ENG-A", "CL-NO-ENG-B"}
    assert all(r.get("engagement_id") for r in by_client["CL-WITH-ENG"])
    assert all(r.get("engagement_id") is None for r in by_client["CL-NO-ENG-A"])
    assert all(r.get("engagement_id") is None for r in by_client["CL-NO-ENG-B"])


def test_generate_default_for_client_direct_call_is_pure_gst():
    _client("CL-DIRECT")
    res = ob.generate_default_for_client(FIRM, "CL-DIRECT", FY, actor=ACTOR)
    assert res["generated"] == 25
    recs = compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-DIRECT")
    assert all(r["compliance_type"] == "GST" for r in recs)


# ── No GSTIN recorded means no GST obligations ───────────────────────────────
# sweep-gst-hub-05: generate_default_for_client and the GST leg of
# generate_for_engagement never checked that the client had a GSTIN, so an
# unregistered client (no gstin — CGST Act s.25) was told it owed GSTR-1/3B/9
# regardless. Only a REGISTERED client owes them.

def test_the_fallback_generates_nothing_for_a_client_with_no_gstin_recorded():
    _client("CL-UNREGISTERED", gstin="")
    res = ob.generate_default_for_client(FIRM, "CL-UNREGISTERED", FY, actor=ACTOR)
    assert res == {"generated": 0, "skipped": 0, "generated_ids": []}
    assert compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-UNREGISTERED") == []


def test_an_active_gst_engagement_generates_nothing_for_a_client_with_no_gstin():
    """The engagement leg has the same gate: a "GST Compliance" engagement for
    a client whose GSTIN was never recorded owes no GSTR-1/3B/9 either."""
    _client("CL-UNREG-ENG", gstin=None)
    eng = _engagement("GST Compliance", client="CL-UNREG-ENG")
    res = ob.generate_for_engagement(FIRM, eng, FY, actor=ACTOR)
    assert res["generated"] == 0 and res["skipped"] == 0
    assert compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-UNREG-ENG") == []


def test_recording_the_gstin_later_makes_the_fallback_generate_on_the_next_run():
    """The realistic sequence: onboarded before the GSTIN arrived, then
    recorded once the registration comes through."""
    _client("CL-LATE-GSTIN", gstin="")
    res = ob.generate_default_for_client(FIRM, "CL-LATE-GSTIN", FY, actor=ACTOR)
    assert res["generated"] == 0

    stores.CLIENTS["CL-LATE-GSTIN"]["gstin"] = "27AAPFU0939F1ZV"
    res2 = ob.generate_default_for_client(FIRM, "CL-LATE-GSTIN", FY, actor=ACTOR)
    assert res2["generated"] == 25
    assert len(compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-LATE-GSTIN")) == 25


def test_a_gst_engagement_for_a_client_this_module_cannot_read_still_generates():
    """A missing/unreadable client row is "cannot tell", not "definitely
    unregistered" — the same direction gst_profile_for already takes for an
    unreadable filing frequency. In production an engagement's own client_id
    always resolves; this is what stops a broken read silently erasing a real
    client's whole year of GST obligations."""
    eng = _engagement("GST Compliance", client="CL-NO-SUCH-ROW")
    res = ob.generate_for_engagement(FIRM, eng, FY, actor=ACTOR)
    assert res["generated"] == 25


def test_has_gstin_reads_the_primary_registration_column():
    _client("CL-REG", gstin="27AAPFU0939F1ZV")
    _client("CL-UNREG", gstin="")
    assert ob.has_gstin("CL-REG", FIRM) is True
    assert ob.has_gstin("CL-UNREG", FIRM) is False


def test_has_gstin_is_true_for_a_client_it_cannot_read_at_all():
    assert ob.has_gstin("CL-DOES-NOT-EXIST", FIRM) is True


def test_a_failed_client_read_generates_gst_rather_than_dropping_it(monkeypatch):
    """The opposite safe direction from has_non_resident_vendors, deliberately
    — see has_gstin's own docstring. A read failure here must not silently
    erase a real, registered client's whole year of GST obligations."""
    import services.compliance_obligation_service as m

    def _boom(*a, **k):
        raise RuntimeError("client store unreachable")

    monkeypatch.setattr(client_repo, "find_by_id", _boom)
    assert m.has_gstin("CL-1", FIRM) is True


# ── Assignment chain ─────────────────────────────────────────────────────────

def test_assign_sets_chain_and_audits(_isolate):
    rec = compliance_records_repo.create({
        "firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST", "obligation_type": "GSTR3B",
        "period_start": "2025-05-01", "due_date": "2026-06-20", "status": "Not Started", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    out = ob.assign(FIRM, rec["id"], {"preparer_id": "p9", "reviewer_id": "r9", "approver_id": "a9"}, actor=ACTOR)
    assert out["preparer_id"] == "p9" and out["reviewer_id"] == "r9" and out["approver_id"] == "a9"
    assert out.get("assigned_at")
    actions = [a[0][3] for a in _isolate["audit"]]
    assert "assignment_change" in actions
    # second assignment records reassigned_at
    out2 = ob.assign(FIRM, rec["id"], {"preparer_id": "p10"}, actor=ACTOR)
    assert out2.get("reassigned_at")


def test_assign_404_other_firm():
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Not Started", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    with pytest.raises(HTTPException) as ei:
        ob.assign("F2", rec["id"], {"preparer_id": "x"})
    assert ei.value.status_code == 404


# ── Workflow transitions ─────────────────────────────────────────────────────

def test_transition_valid_and_audited(_isolate):
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Not Started", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    out = ob.transition(FIRM, rec["id"], "In Progress", actor=ACTOR)
    assert out["status"] == "In Progress"
    assert "status_change" in [a[0][3] for a in _isolate["audit"]]


def test_transition_rejects_invalid():
    from core.exceptions import ValidationError
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Not Started", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    with pytest.raises(ValidationError):
        ob.transition(FIRM, rec["id"], "Filed", actor=ACTOR)        # Not Started -/-> Filed


def test_transition_filed_to_completed_sets_completed_at():
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Filed", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    out = ob.transition(FIRM, rec["id"], "Completed", actor=ACTOR)
    assert out["status"] == "Completed" and out.get("completed_at")


# ── mark_filed (R3.13e: one-click "mark filed" for compliance_calendar migrants) ──

def test_mark_filed_walks_the_full_workflow_from_not_started():
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Not Started", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    out = compliance_record_service.mark_filed(rec["id"], firm_id=FIRM, actor=ACTOR)
    assert out["status"] == "Filed"
    assert out.get("filed_date")


def test_mark_filed_from_awaiting_documents():
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Awaiting Documents", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    out = compliance_record_service.mark_filed(rec["id"], firm_id=FIRM, actor=ACTOR)
    assert out["status"] == "Filed"


def test_mark_filed_from_overdue():
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Overdue", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    out = compliance_record_service.mark_filed(rec["id"], firm_id=FIRM, actor=ACTOR)
    assert out["status"] == "Filed"


def test_mark_filed_from_ready_to_file_takes_the_last_step_only():
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Ready To File", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    out = compliance_record_service.mark_filed(rec["id"], firm_id=FIRM, actor=ACTOR)
    assert out["status"] == "Filed"


def test_mark_filed_records_acknowledgement_number():
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Not Started", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    out = compliance_record_service.mark_filed(rec["id"], firm_id=FIRM, actor=ACTOR, acknowledgement_no="ARN12345")
    assert out["status"] == "Filed" and out["acknowledgement_no"] == "ARN12345"


def test_mark_filed_is_a_noop_when_already_filed():
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Filed", "filed_date": "2026-06-15", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    out = compliance_record_service.mark_filed(rec["id"], firm_id=FIRM, actor=ACTOR)
    assert out["status"] == "Filed" and out["filed_date"] == "2026-06-15"


def test_mark_filed_already_completed_stays_completed():
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Completed", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    out = compliance_record_service.mark_filed(rec["id"], firm_id=FIRM, actor=ACTOR)
    assert out["status"] == "Completed"


def test_mark_filed_each_intermediate_step_is_audited():
    rec = compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                          "due_date": "2026-06-20", "status": "Not Started", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    import services.audit_service as au
    audit_calls = []
    import unittest.mock
    with unittest.mock.patch.object(au, "log_event", lambda *a, **k: audit_calls.append(a)):
        compliance_record_service.mark_filed(rec["id"], firm_id=FIRM, actor=ACTOR)
    # Not Started -> In Progress -> Ready For Review -> Ready To File -> Filed: 4 transitions
    assert len(audit_calls) == 4


# ── Escalations (internal, idempotent) ───────────────────────────────────────

def _obl(due, status="Not Started", **extra):
    return compliance_records_repo.create({"firm_id": FIRM, "client_id": "CL-1", "compliance_type": "GST",
                                           "obligation_type": "GSTR3B", "due_date": due, "status": status,
                                           "period_start": "2026-05-01", "period_end": "2026-05-31", "period_label": "May 2026", "preparer_id": "p1", **extra})


def test_escalate_tiers_and_idempotent():
    today = date(2026, 6, 10)
    _obl("2026-06-15")    # +5 → due_7
    _obl("2026-06-12")    # +2 → due_3
    _obl("2026-06-11")    # +1 → due_1
    _obl("2026-06-09")    # -1 → overdue
    _obl("2026-07-30")    # +50 → none
    _obl("2026-06-01", status="Filed")  # closed → ignored
    res = ob.escalate(FIRM, today=today, actor=ACTOR)
    assert res == {"escalated": 4, "due_7": 1, "due_3": 1, "due_1": 1, "overdue": 1}
    # same-day re-run is suppressed (idempotent)
    assert ob.escalate(FIRM, today=today, actor=ACTOR)["escalated"] == 0


# ── allowed_client_ids (F2 client-assignment scope) ──────────────────────────
# Sweep finding: generate_due/escalate/dashboard all ran across the WHOLE
# FIRM with no assignment check — reachable by a non firm-wide caller since
# compliance.write/read are Executive+, not firm-wide-only (core/
# permissions.py). allowed_client_ids confines each, mirroring
# compliance_record_service.get_firm_summary's existing F2 convention.
# None (the default, exercised by every test above) stays unrestricted, so
# the scheduler's nightly firm-wide calls are unaffected.

def test_generate_due_confines_firm_wide_run_via_allowed_client_ids():
    stores.held("clients", "CL-A").update({"gstin": "27AABCU9603R1ZN", "gst_registration_type": "regular"})
    _engagement("GST Compliance", client="CL-A")
    _engagement("TDS Compliance", client="CL-B")
    ob.generate_due(FIRM, financial_year=FY, actor=ACTOR, allowed_client_ids={"CL-A"})
    assert compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-A") != []
    assert compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-B") == []


def test_generate_due_allowed_client_ids_also_confines_the_no_engagement_fallback():
    _client("CL-A")
    _client("CL-B")
    ob.generate_due(FIRM, financial_year=FY, actor=ACTOR, allowed_client_ids={"CL-A"})
    assert compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-A") != []
    assert compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-B") == []


def test_escalate_confines_via_allowed_client_ids():
    today = date(2026, 6, 10)
    rec_a = _obl("2026-06-09")   # CL-1, overdue
    rec_b = compliance_records_repo.create({
        "firm_id": FIRM, "client_id": "CL-OTHER", "compliance_type": "GST",
        "obligation_type": "GSTR3B", "due_date": "2026-06-09", "status": "Not Started", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    res = ob.escalate(FIRM, today=today, actor=ACTOR, allowed_client_ids={"CL-1"})
    assert res["escalated"] == 1
    assert compliance_records_repo.find_by_id(rec_a["id"])["last_escalated_tier"] == "overdue"
    assert compliance_records_repo.find_by_id(rec_b["id"]).get("last_escalated_tier") is None


def test_the_dashboard_counts_this_year_and_whatever_is_still_open_from_before_it():
    """POST-B-330, the owner's decision of 1-12-2026. "Total" was every obligation the firm had ever had. The year starts on 1 April, and the
    two reads the database bounds do not meet, so a row on either side of it is counted once."""
    today = date(2026, 12, 24)
    for due, status in (("2025-06-20", "Filed"),              # settled in an earlier year: not counted any more
                        ("2026-03-31", "Completed"),          # the day before the year, settled: not counted
                        ("2025-07-20", "Not Started"),        # still open from an earlier year: counted
                        ("2026-03-31", "In Progress"),        # the day before the year, open: counted once
                        ("2026-04-01", "Filed"),              # the first day of the year, settled: counted
                        ("2027-01-20", "Not Started")):       # later in the year: counted
        _seed_obl("CL-A", due=due, status=status)
    dash = ob.dashboard(FIRM, today=today)
    assert (dash["summary"]["total_obligations"], dash["summary"]["open_obligations"], dash["summary"]["overdue"]) == (4, 3, 2)
    assert dash["since"] == "2026-04-01"
    assert sorted(r["due_date"] for r in dash["queue"]) == ["2025-07-20", "2026-03-31", "2026-04-01", "2027-01-20"]


def test_dashboard_confines_via_allowed_client_ids():
    _seed_obl("CL-A")
    _seed_obl("CL-B")
    dash = ob.dashboard(FIRM, allowed_client_ids={"CL-A"})
    assert dash["summary"]["total_obligations"] == 1
    assert {r["client_id"] for r in dash["queue"]} == {"CL-A"}
    assert {c["key"] for c in dash["by_client"]} == {"CL-A"}


# ── Dashboard / calendar over the canonical entity ───────────────────────────

def test_dashboard_and_calendar_projection():
    eng = _engagement("GST Compliance")
    ob.generate_for_engagement(FIRM, eng, FY, actor=ACTOR)
    dash = ob.dashboard(FIRM)
    assert dash["summary"]["total_obligations"] == 25
    assert "queue" in dash and len(dash["queue"]) == 25
    cal = ob.calendar(FIRM)
    assert len(cal["upcoming"]) + len(cal["overdue"]) + len(cal["completed"]) == 25


# ── Isolation ────────────────────────────────────────────────────────────────

def test_firm_isolation():
    eng = _engagement("GST Compliance", firm="F1")
    ob.generate_for_engagement("F1", eng, FY, actor=ACTOR)
    assert compliance_records_repo.find_all(firm_id="F2") == []
    assert ob.dashboard("F2")["summary"]["total_obligations"] == 0


# ── Assignment isolation (M2/M5) on the read endpoints ───────────────────────
# Mock mode is permissive by design (no assignments table), so we stub the exact
# seam filter_by_client() uses — effective_client_ids — to simulate real scope.

EXEC_A = {"firm_id": FIRM, "role": "Executive", "id": "exec-A", "auth_user_id": "exec-A"}
PARTNER = {"firm_id": FIRM, "role": "Partner", "id": "ptr", "auth_user_id": "ptr"}


def _seed_obl(client_id, obligation_type="GSTR3B", due="2026-06-20", status="Not Started"):
    return compliance_records_repo.create({
        "firm_id": FIRM, "client_id": client_id, "compliance_type": "GST",
        "obligation_type": obligation_type, "period_start": "2025-05-01",
        "due_date": due, "status": status, "period_end": "2026-04-30", "period_label": "Apr 2026"})


def _scope_exec_to_client_a(monkeypatch):
    import core.authz as authz
    # Partner / firm-wide → None (all); everyone else → only CL-A.
    monkeypatch.setattr(authz, "effective_client_ids",
                        lambda u: None if u.get("role") == "Partner" else {"CL-A"})


def test_obligations_list_assignment_scope(monkeypatch):
    _scope_exec_to_client_a(monkeypatch)
    _seed_obl("CL-A", "GSTR1"); _seed_obl("CL-A", "GSTR3B"); _seed_obl("CL-B", "GSTR1")
    from routers.compliance_ops import list_obligations
    # Positive (sees Client A) + Negative (cannot see Client B)
    res = list_obligations(client_id=None, status=None, compliance_type=None, current_user=EXEC_A)
    obs = res["data"]["obligations"]
    assert {o["client_id"] for o in obs} == {"CL-A"} and len(obs) == 2
    # Partner still sees all firm obligations
    resp = list_obligations(client_id=None, status=None, compliance_type=None, current_user=PARTNER)
    assert len(resp["data"]["obligations"]) == 3


def test_calendar_assignment_scope(monkeypatch):
    _scope_exec_to_client_a(monkeypatch)
    _seed_obl("CL-A", "GSTR1", "2026-06-20"); _seed_obl("CL-B", "GSTR1", "2026-06-20")
    from routers.compliance_ops import obligations_calendar
    res = obligations_calendar(client_id=None, current_user=EXEC_A)
    cal = res["data"]
    rows = cal["upcoming"] + cal["overdue"] + cal["completed"]
    assert {o["client_id"] for o in rows} == {"CL-A"}        # calendar obeys assignment scope
    resp = obligations_calendar(client_id=None, current_user=PARTNER)
    calp = resp["data"]
    rowsp = calp["upcoming"] + calp["overdue"] + calp["completed"]
    assert {o["client_id"] for o in rowsp} == {"CL-A", "CL-B"}  # Partner sees all


# ── mark-filed endpoint (router level) ───────────────────────────────────────

def test_mark_filed_endpoint_walks_workflow_and_records_arn():
    from routers.compliance_ops import mark_filed_obligation, MarkFiledBody
    rec = _seed_obl("CL-A", "GSTR3B", "2026-06-20", status="Not Started")
    # A GSTR-3B closes its period, so the date it was filed on is required.
    resp = mark_filed_obligation(
        rec["id"], MarkFiledBody(acknowledgement_no="ARN99", filed_date="2026-06-20"),
        current_user=PARTNER)
    obligation = resp["data"]["obligation"]
    assert obligation["status"] == "Filed"
    assert obligation["acknowledgement_no"] == "ARN99"


def test_mark_filed_endpoint_404_other_firm():
    from routers.compliance_ops import mark_filed_obligation, MarkFiledBody
    rec = compliance_records_repo.create({"firm_id": "OTHER-FIRM", "client_id": "CL-X",
                                          "compliance_type": "GST", "due_date": "2026-06-20",
                                          "status": "Not Started", "period_start": "2026-04-01", "period_end": "2026-04-30", "period_label": "Apr 2026"})
    with pytest.raises(HTTPException) as ei:
        mark_filed_obligation(rec["id"], MarkFiledBody(), current_user=PARTNER)
    assert ei.value.status_code == 404


# ── assign/transition/mark-filed/generate/dashboard/escalate — assignment
# scope at the ROUTER layer ───────────────────────────────────────────────────
# Sweep finding: assign_obligation/transition_obligation/mark_filed_obligation
# called the domain service directly (get_record/update_record/mark_filed),
# which checks only firm_id — the SAME compliance_records table routers/
# compliance_records.py additionally guards with assert_client_access at its
# own call site. generate_obligations/compliance_dashboard/run_escalations
# ran across the WHOLE FIRM with no assignment check at all (compliance.write/
# read are Executive+, not firm-wide-only — core/permissions.py).
#
# Mock mode's can_access_client/effective_client_ids are permissive by
# design (no assignments table) — unlike _scope_exec_to_client_a above (which
# patches core.authz.effective_client_ids for the filter_by_client-based
# endpoints), this router's new guards call assert_client_access/
# effective_client_ids by their OWN locally-imported names, so the fake must
# be patched directly onto routers.compliance_ops to actually be reached.

def _co_deny(monkeypatch, refuse_client="CL-B"):
    import routers.compliance_ops as co

    def _assert(user, client_id, *, detail="Not found"):
        if client_id == refuse_client:
            raise HTTPException(status_code=404, detail=detail)

    monkeypatch.setattr(co, "assert_client_access", _assert)
    monkeypatch.setattr(co, "effective_client_ids",
                        lambda u: None if u.get("role") == "Partner" else {"CL-A"})
    return co


def test_assign_obligation_endpoint_assignment_scope(monkeypatch):
    co = _co_deny(monkeypatch)
    rec_b = _seed_obl("CL-B")
    with pytest.raises(HTTPException) as ei:
        co.assign_obligation(rec_b["id"], co.AssignBody(preparer_id="p9"), current_user=EXEC_A)
    assert ei.value.status_code == 404

    rec_a = _seed_obl("CL-A")
    resp = co.assign_obligation(rec_a["id"], co.AssignBody(preparer_id="p9"), current_user=EXEC_A)
    assert resp["data"]["preparer_id"] == "p9"


def test_transition_obligation_endpoint_assignment_scope(monkeypatch):
    co = _co_deny(monkeypatch)
    rec_b = _seed_obl("CL-B")
    with pytest.raises(HTTPException) as ei:
        co.transition_obligation(rec_b["id"], co.TransitionBody(status="In Progress"), current_user=EXEC_A)
    assert ei.value.status_code == 404

    rec_a = _seed_obl("CL-A")
    resp = co.transition_obligation(rec_a["id"], co.TransitionBody(status="In Progress"), current_user=EXEC_A)
    assert resp["data"]["obligation"]["status"] == "In Progress"


def test_mark_filed_endpoint_assignment_scope(monkeypatch):
    co = _co_deny(monkeypatch)
    rec_b = _seed_obl("CL-B")
    with pytest.raises(HTTPException) as ei:
        co.mark_filed_obligation(rec_b["id"], co.MarkFiledBody(), current_user=EXEC_A)
    assert ei.value.status_code == 404


def test_generate_obligations_endpoint_named_foreign_client_is_refused(monkeypatch):
    co = _co_deny(monkeypatch)
    with pytest.raises(HTTPException) as ei:
        co.generate_obligations(client_id="CL-B", financial_year=FY, current_user=EXEC_A)
    assert ei.value.status_code == 404


def test_generate_obligations_endpoint_omitted_client_confines_to_assignment(monkeypatch):
    co = _co_deny(monkeypatch)
    _client("CL-A")
    _client("CL-B")
    co.generate_obligations(client_id=None, financial_year=FY, current_user=EXEC_A)
    assert compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-A") != []
    assert compliance_records_repo.find_all(firm_id=FIRM, client_id="CL-B") == []


def test_compliance_dashboard_endpoint_assignment_scope(monkeypatch):
    co = _co_deny(monkeypatch)
    _seed_obl("CL-A")
    _seed_obl("CL-B")
    resp = co.compliance_dashboard(current_user=EXEC_A)
    assert {r["client_id"] for r in resp["data"]["queue"]} == {"CL-A"}
    resp_partner = co.compliance_dashboard(current_user=PARTNER)
    assert {r["client_id"] for r in resp_partner["data"]["queue"]} == {"CL-A", "CL-B"}


def test_run_escalations_endpoint_assignment_scope(monkeypatch):
    co = _co_deny(monkeypatch)
    rec_a = _seed_obl("CL-A", due="2020-01-01")
    rec_b = _seed_obl("CL-B", due="2020-01-01")
    resp = co.run_escalations(current_user=EXEC_A)
    assert resp["data"]["escalated"] == 1
    assert compliance_records_repo.find_by_id(rec_a["id"])["last_escalated_tier"] == "overdue"
    assert compliance_records_repo.find_by_id(rec_b["id"]).get("last_escalated_tier") is None
