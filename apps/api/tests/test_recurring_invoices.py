"""
Phase 4.3 — Recurring Invoices (application-layer tests, mock mode, no DB).

Covers the pure cadence engine (weekly/monthly/quarterly/half-yearly/yearly +
month-end clamping), DRAFT-only generation through the EXISTING invoice engine
(GST reused, never issued, no journal posted), idempotency / catch-up, due-date
(Decision 4), template CRUD + pause/resume/archive, history, preview, and
firm/client isolation. DB-level guarantees (unique index, RLS) live in the
migration; the service mirrors billing_service's proven DB path.
"""
from datetime import date

import pytest

import services.recurring_invoice_service as rec
from routers.sales_invoices import issue_invoice
from tests import stores
from tests.e2e_harness import seed_standard_coa

ITS_CLIENTS = {"F1": ["CL-1"]}
ITS_ROWS = {"clients": [{"id": "CL-1", "firm_id": "F1", "state_code": "27"}, {"id": "CL-2", "firm_id": "F1", "state_code": "27"}],
            "customers": [{"id": "CUST-1", "firm_id": "F1", "client_id": "CL-1", "state_code": "27"}, {"id": "CUST-2", "firm_id": "F1", "client_id": "CL-2", "state_code": "27"}],
            "service_catalogue": [{"id": "SVC-1", "firm_id": "F1", "client_id": "CL-1"}, {"id": "SVC-2", "firm_id": "F1", "client_id": "CL-2"}]}

ACTOR = {"firm_id": "F1", "role": "Partner", "auth_user_id": "u1", "email": "ca@f"}
OTHER = {"firm_id": "F2", "role": "Partner", "auth_user_id": "u2", "email": "ca@f2"}


@pytest.fixture(autouse=True)
def _clear():
    stores.RECURRING_INVOICE_TEMPLATES.clear()
    stores.RECURRING_INVOICE_RUNS.clear()
    stores.CLIENT_SALES_INVOICES.clear()
    yield
    stores.RECURRING_INVOICE_TEMPLATES.clear()
    stores.RECURRING_INVOICE_RUNS.clear()
    stores.CLIENT_SALES_INVOICES.clear()


def _make(firm="F1", client="CL-1", customer="CUST-1", freq="monthly",
          start="2026-06-01", end=None, rate=100000, gst=18.0, title="Monthly bookkeeping", item="SVC-1"):
    return rec.create_template(firm, {
        "client_id": client, "customer_id": customer, "title": title,
        "frequency": freq, "start_date": start, "end_date": end,
        "lines": [{"service_catalogue_id": item, "description": "Bookkeeping fee", "hsn_sac": "998222",
                   "rate_paise": rate, "gst_rate_percent": gst, "is_service": True}],
    }, created_by="u1")


# ── Pure cadence engine ──────────────────────────────────────────────────────

def test_next_occurrence_weekly():
    f = rec.next_occurrence
    assert f("weekly", "2026-06-01", None) == date(2026, 6, 1)        # first run
    assert f("weekly", "2026-06-01", "2026-06-01") == date(2026, 6, 8)  # strictly after
    assert f("weekly", "2026-06-01", "2026-06-05") == date(2026, 6, 8)
    assert f("weekly", "2026-05-01", "2026-04-01") == date(2026, 5, 1)  # before start -> start


def test_next_occurrence_monthly_quarterly_half_yearly_yearly():
    f = rec.next_occurrence
    assert f("monthly", "2026-06-15", "2026-06-15") == date(2026, 7, 15)
    assert f("quarterly", "2026-01-10", "2026-01-10") == date(2026, 4, 10)
    assert f("half_yearly", "2026-01-31", "2026-01-31") == date(2026, 7, 31)
    assert f("yearly", "2026-02-28", "2026-02-28") == date(2027, 2, 28)


def test_occurrence_series_same_anchor_day():
    # quarterly anchored on the 10th
    occ = [rec.occurrence("quarterly", "2026-01-10", n).isoformat() for n in range(4)]
    assert occ == ["2026-01-10", "2026-04-10", "2026-07-10", "2026-10-10"]


def test_month_end_clamping_anchored_to_start():
    # Jan-31 monthly clamps to each month's last day, but stays anchored to start
    occ = [rec.occurrence("monthly", "2026-01-31", n).isoformat() for n in range(5)]
    assert occ == ["2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30", "2026-05-31"]
    # leap February
    assert rec.occurrence("yearly", "2024-02-29", 1).isoformat() == "2025-02-28"


def test_preview_occurrences_respects_end_date():
    t = _make(freq="monthly", start="2026-06-01", end="2026-08-31")
    assert rec.preview_occurrences(t, count=6) == ["2026-06-01", "2026-07-01", "2026-08-01"]


# ── Due date (Decision 4) ────────────────────────────────────────────────────

def test_due_date_uses_customer_credit_days_and_is_none_where_none_are_recorded():
    assert rec.due_date_for("2026-06-01", {"credit_days": 15}) == "2026-06-16"
    assert rec.due_date_for("2026-06-01", {"credit_days": 0}) == "2026-06-01"
    assert rec.due_date_for("2026-06-01", {}) is None and rec.due_date_for("2026-06-01", {"credit_days": None}) is None


# ── DRAFT generation through the existing engine ─────────────────────────────

def test_generation_creates_draft_with_reused_gst():
    t = _make(rate=100000, gst=18.0, start="2026-06-01")
    res = rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)
    assert res["generated_count"] == 1
    inv = stores.CLIENT_SALES_INVOICES[0]
    # GST reused from the sales engine: 18% intra -> CGST 9% + SGST 9%
    assert inv["taxable_amount_paise"] == 100000
    assert inv["cgst_paise"] == 9000 and inv["sgst_paise"] == 9000 and inv["igst_paise"] == 0
    assert inv["total_paise"] == 118000
    # DRAFT only — never issued, no journal
    assert inv["status"] == "draft"
    assert not inv.get("journal_entry_id")
    assert inv["paid_paise"] == 0
    # traceability
    assert inv["source"] == "recurring"
    assert inv["recurring_template_id"] == t["id"]
    assert inv["recurring_occurrence"] == "2026-06-01"
    assert inv["invoice_date"] == "2026-06-01"
    assert inv["due_date"] is None        # the customer has no terms recorded, and thirty days are not put in their place (POST-A-998)


def test_generation_posts_no_journal_even_if_poster_would_fire(monkeypatch):
    # Hard proof: if generation ever tried to post a journal, this would raise.
    import services.phase2_journal_service as pjs

    def _boom(*a, **k):
        raise AssertionError("recurring generation must NEVER post a journal")

    monkeypatch.setattr(pjs.phase2_journal_service, "journal_for_sales_invoice", _boom)
    _make(start="2026-06-01")
    res = rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)
    assert res["generated_count"] == 1
    assert stores.CLIENT_SALES_INVOICES[0]["status"] == "draft"


def test_generation_is_idempotent_per_occurrence():
    _make(freq="monthly", start="2026-06-01")
    first = rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 15), actor=ACTOR)
    second = rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 15), actor=ACTOR)
    assert first["generated_count"] == 1
    assert second["generated_count"] == 0          # nothing new is due
    # exactly one invoice for the June occurrence
    june = [i for i in stores.CLIENT_SALES_INVOICES if i.get("recurring_occurrence") == "2026-06-01"]
    assert len(june) == 1


def test_catch_up_generates_each_due_occurrence_once():
    _make(freq="weekly", start="2026-06-01")
    res = rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 22), actor=ACTOR)
    occ = sorted(i["recurring_occurrence"] for i in stores.CLIENT_SALES_INVOICES)
    assert occ == ["2026-06-01", "2026-06-08", "2026-06-15", "2026-06-22"]
    assert res["generated_count"] == 4
    # re-running is safe — no duplicates
    again = rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 22), actor=ACTOR)
    assert again["generated_count"] == 0
    assert len(stores.CLIENT_SALES_INVOICES) == 4


def test_end_date_stops_generation():
    _make(freq="monthly", start="2026-06-01", end="2026-07-31")
    rec.generate_due_recurring_invoices("F1", as_of=date(2026, 12, 31), actor=ACTOR)
    occ = sorted(i["recurring_occurrence"] for i in stores.CLIENT_SALES_INVOICES)
    assert occ == ["2026-06-01", "2026-07-01"]      # August onward is past end_date


def test_paused_and_archived_templates_do_not_generate():
    t = _make(start="2026-06-01")
    rec.set_status("F1", t["id"], "paused")
    assert rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)["generated_count"] == 0
    rec.set_status("F1", t["id"], "archived")
    assert rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)["generated_count"] == 0
    rec.set_status("F1", t["id"], "active")
    assert rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)["generated_count"] == 1


def test_next_run_date_advances_after_generation():
    t = _make(freq="monthly", start="2026-06-01")
    rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)
    advanced = rec.get_template("F1", t["id"])
    assert advanced["next_run_date"] == "2026-07-01"


# ── Manual single-template run ───────────────────────────────────────────────

def test_run_for_template_manual():
    t = _make(freq="monthly", start="2026-06-01")
    res = rec.run_for_template("F1", t["id"], as_of=date(2026, 6, 1), actor=ACTOR)
    assert res["generated_count"] == 1
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        rec.run_for_template("F1", "missing", as_of=date(2026, 6, 1), actor=ACTOR)
    assert ei.value.status_code == 404


# ── Generated draft flows into the normal lifecycle when the CA issues it ────

def test_generated_draft_can_be_issued_by_ca():
    _make(start="2026-06-01")
    rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)
    inv = stores.CLIENT_SALES_INVOICES[0]
    assert inv["status"] == "draft"
    # A generated draft carries a placeholder number the CA must replace (POST-A-216): issuing one is refused, so the CA
    # types the real number first, as the screen asks, and then issues.
    seed_standard_coa(stores._current(), "F1", "CL-1")
    inv["invoice_no"], inv["supply_state_code"] = "SINV-0001", "27"
    issued = issue_invoice(inv["id"], ACTOR)            # existing CA-confirm path
    assert issued["data"]["status"] == "issued"


# ── History + preview via templates ──────────────────────────────────────────

def test_history_records_occurrences_with_invoice():
    t = _make(freq="monthly", start="2026-06-01")
    rec.generate_due_recurring_invoices("F1", as_of=date(2026, 7, 1), actor=ACTOR)
    hist = rec.template_history("F1", t["id"])
    assert len(hist) == 2
    assert {h["occurrence_date"] for h in hist} == {"2026-06-01", "2026-07-01"}
    assert all(h["status"] == "generated" and h["invoice"]["invoice_no"] for h in hist)


def test_an_occurrence_the_sales_engine_refused_is_in_the_history_in_its_own_words_until_it_is_made(monkeypatch):
    """The screen says "see History" of a run that failed, and the history held nothing: the engine raises its refusal, and only an answer that could not come
    any more was written down (POST-A-033)."""
    from services.sales_invoices import invoice_creation
    from fastapi import HTTPException
    t = _make(freq="monthly", start="2026-06-01")

    def refused(*, data, current_user):
        raise HTTPException(422, {"message": "The year is closed.", "problems": ["2026-27 was finalised."]})
    made = invoice_creation.create_invoice
    monkeypatch.setattr(invoice_creation, "create_invoice", refused)
    out = rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)
    assert out["generated_count"] == 0 and out["failed"][0]["error"] == "The year is closed. 2026-27 was finalised."
    (run,) = rec.template_history("F1", t["id"])
    assert (run["status"], run["detail"]) == ("failed", {"error": "The year is closed. 2026-27 was finalised."})
    assert rec.get_template("F1", t["id"])["next_run_date"] == "2026-06-01", "the month is still owed"

    monkeypatch.setattr(invoice_creation, "create_invoice", made)
    assert rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)["generated_count"] == 1
    assert [h["status"] for h in rec.template_history("F1", t["id"])] == ["generated"]


# ── CRUD + validation ────────────────────────────────────────────────────────

def test_create_requires_lines_and_valid_frequency():
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        rec.create_template("F1", {"client_id": "CL-1", "customer_id": "CUST-1",
                                   "title": "x", "frequency": "monthly",
                                   "start_date": "2026-06-01", "lines": []}, "u1")
    with pytest.raises(HTTPException):
        rec.create_template("F1", {"client_id": "CL-1", "customer_id": "CUST-1",
                                   "title": "x", "frequency": "fortnightly",
                                   "start_date": "2026-06-01",
                                   "lines": [{"description": "f", "rate_paise": 1}]}, "u1")


def test_update_rebases_next_run_on_schedule_change():
    t = _make(freq="monthly", start="2026-06-01")
    updated = rec.update_template("F1", t["id"], {"start_date": "2026-09-15"})
    assert updated["start_date"] == "2026-09-15"
    assert updated["next_run_date"] == "2026-09-15"


def test_an_edit_that_leaves_the_window_the_wrong_way_round_is_refused_and_one_that_mends_it_is_not():
    """Create has always refused a stop date before the start; an edit that moves only ONE end could leave it so (PRE-A-015, eighteenth slice)."""
    from fastapi import HTTPException
    t = _make(freq="monthly", start="2026-06-01", end="2026-12-31")
    for edit in ({"end_date": "2026-05-31"}, {"start_date": "2027-01-15"}, {"start_date": "2027-01-15", "end_date": "2026-12-31"}):
        with pytest.raises(HTTPException) as caught:
            rec.update_template("F1", t["id"], edit)
        assert caught.value.status_code == 422 and "end_date cannot be before start_date" in str(caught.value.detail), edit
    assert rec.update_template("F1", t["id"], {"start_date": "2026-07-01", "end_date": "2026-07-01"})["end_date"] == "2026-07-01", "the same day is a window of one day"
    assert rec.update_template("F1", t["id"], {"start_date": "2027-01-15", "end_date": "2027-06-30"})["start_date"] == "2027-01-15", "both ends moved together"
    assert rec.update_template("F1", t["id"], {"end_date": None})["end_date"] is None, "an explicit no stop date clears it"
    assert rec.update_template("F1", t["id"], {"start_date": "2028-01-01"})["start_date"] == "2028-01-01", "with no stop date any start is a window"


def test_a_template_stored_with_its_window_reversed_can_still_be_renamed_and_is_asked_only_when_an_end_is_moved():
    """The rule judges an edit that MOVES an end. A row stored before the rule (reversed) is not made uneditable by it: a title or a note can still be changed (found by the independent read of
    the eighteenth slice's server half, which showed that every edit was being judged). Moving an end, and leaving the window reversed, is refused; mending it is not."""
    from fastapi import HTTPException
    t = _make(freq="monthly", start="2026-06-01", end="2026-12-31")
    stored = next(r for r in stores.RECURRING_INVOICE_TEMPLATES if r["id"] == t["id"])
    stored["start_date"], stored["end_date"] = "2029-01-01", "2028-01-01"   # as an older door could have left it
    assert rec.update_template("F1", t["id"], {"title": "Renamed"})["title"] == "Renamed"
    assert rec.update_template("F1", t["id"], {"notes": "a note"})["notes"] == "a note"
    with pytest.raises(HTTPException) as caught:
        rec.update_template("F1", t["id"], {"end_date": "2028-06-01"})   # moves an end and the window is still reversed
    assert caught.value.status_code == 422
    assert rec.update_template("F1", t["id"], {"end_date": "2029-06-01"})["end_date"] == "2029-06-01"


def test_update_replaces_lines():
    t = _make(rate=100000)
    rec.update_template("F1", t["id"], {"lines": [
        {"service_catalogue_id": "SVC-1", "description": "GST filing", "rate_paise": 500000, "gst_rate_percent": 18.0, "is_service": True}]})
    rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)
    assert stores.CLIENT_SALES_INVOICES[0]["taxable_amount_paise"] == 500000


# ── Isolation ────────────────────────────────────────────────────────────────

def test_firm_isolation():
    _make(firm="F1", start="2026-06-01")
    # F2 running its own generation sees none of F1's templates
    assert rec.generate_due_recurring_invoices("F2", as_of=date(2026, 6, 1), actor=OTHER)["generated_count"] == 0
    assert stores.CLIENT_SALES_INVOICES == []


def test_client_isolation_filter():
    _make(firm="F1", client="CL-1", start="2026-06-01")
    _make(firm="F1", client="CL-2", start="2026-06-01", customer="CUST-2", item="SVC-2")
    res = rec.generate_due_recurring_invoices("F1", client_id="CL-1", as_of=date(2026, 6, 1), actor=ACTOR)
    assert res["generated_count"] == 1
    assert {i["client_id"] for i in stores.CLIENT_SALES_INVOICES} == {"CL-1"}


# ── Task #160: the GSTR-1 classification reaches every generated invoice ──────
#
# Migration 268 gave client_sales_invoices supply_type / invoice_type /
# is_reverse_charge; #156 put them on the invoice form; #157 carried them
# through the CSV import. Templates were the last hole, and the worst one:
# generation runs UNATTENDED as part of the daily sweep, so a recurring SEZ or
# exempt engagement quietly produced one mis-declared invoice per period, every
# period, with no CA present to catch it. Migration 270 stores the three on the
# template and generate_for_occurrence copies them onto the draft.

def _make_classified(supply="exempt", inv_type="SEZ_without_payment", rcm=True, **kw):
    return rec.create_template("F1", {
        "client_id": "CL-1", "customer_id": "CUST-1", "title": "SEZ retainer",
        "frequency": kw.get("freq", "monthly"), "start_date": kw.get("start", "2026-06-01"),
        "end_date": None,
        "supply_type": supply, "invoice_type": inv_type, "is_reverse_charge": rcm,
        # 0%, because the template is an EXEMPT reverse-charge supply and both
        # of those mean no tax is charged (CGST §2(47); §9(3)/(4) with Rule
        # 46(p)). This fixture carried 18% until SALES-16 made the invoice
        # path refuse a classification its own tax contradicts — and a
        # RECURRING template is the worst place for that, because generation
        # runs unattended and would have minted the same bad invoice monthly.
        "lines": [{"service_catalogue_id": "SVC-1", "description": "Retainer", "hsn_sac": "998222",
                   "rate_paise": 100000, "gst_rate_percent": 0.0, "is_service": True}],
    }, created_by="u1")


def test_template_stores_the_classification():
    t = _make_classified()
    assert t["supply_type"] == "exempt"
    assert t["invoice_type"] == "SEZ_without_payment"
    assert t["is_reverse_charge"] is True


def test_generated_invoice_carries_the_template_classification():
    """The whole point. Before this, the draft was stamped taxable/Regular."""
    _make_classified()
    res = rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)
    assert res["generated_count"] == 1
    inv = stores.CLIENT_SALES_INVOICES[0]
    assert inv["supply_type"] == "exempt"
    assert inv["invoice_type"] == "SEZ_without_payment"
    assert inv["is_reverse_charge"] is True


def test_every_occurrence_inherits_it_not_just_the_first():
    """An SEZ retainer is an SEZ supply in June and again in July — the unattended
    runs are exactly where a first-occurrence-only fix would go unnoticed."""
    _make_classified(start="2026-06-01")
    rec.generate_due_recurring_invoices("F1", as_of=date(2026, 8, 1), actor=ACTOR)
    assert len(stores.CLIENT_SALES_INVOICES) >= 3
    for inv in stores.CLIENT_SALES_INVOICES:
        assert inv["supply_type"] == "exempt", inv.get("recurring_occurrence")
        assert inv["is_reverse_charge"] is True, inv.get("recurring_occurrence")


def test_a_plain_template_still_generates_a_plain_taxable_invoice():
    """Templates created before migration 270 keep the behaviour they had."""
    _make()
    rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)
    inv = stores.CLIENT_SALES_INVOICES[0]
    assert inv["supply_type"] == "taxable"
    assert inv["invoice_type"] == "Regular"
    assert inv["is_reverse_charge"] is False


def test_a_template_row_missing_the_columns_falls_back_rather_than_crashing():
    """A row written before migration 270 has no such keys. Generation must not
    KeyError inside the unattended job."""
    t = _make()
    for key in ("supply_type", "invoice_type", "is_reverse_charge"):
        t.pop(key, None)
    rec.generate_due_recurring_invoices("F1", as_of=date(2026, 6, 1), actor=ACTOR)
    inv = stores.CLIENT_SALES_INVOICES[0]
    assert inv["supply_type"] == "taxable"
    assert inv["invoice_type"] == "Regular"


def test_classification_is_editable_after_the_fact():
    """A CA who mis-set an engagement must be able to correct every future
    occurrence — including setting reverse charge back OFF, which a truthiness
    check on the update path would silently refuse."""
    t = _make_classified(rcm=True)
    rec.update_template("F1", t["id"], {"supply_type": "zero_rated", "is_reverse_charge": False})
    updated = rec.get_template("F1", t["id"])
    assert updated["supply_type"] == "zero_rated"
    assert updated["is_reverse_charge"] is False


def test_an_invalid_classification_is_rejected_at_save_time():
    """Not left to migration 270's CHECK — a template the invoice table would
    refuse fails inside the unattended job, the worst place to find out."""
    import pytest as _pytest
    from fastapi import HTTPException

    with _pytest.raises(HTTPException) as e:
        _make_classified(supply="exemtp")
    assert e.value.status_code == 422
    assert "supply_type" in str(e.value.detail)

    with _pytest.raises(HTTPException) as e2:
        _make_classified(inv_type="SEZ maybe")
    assert e2.value.status_code == 422

    t = _make()
    with _pytest.raises(HTTPException):
        rec.update_template("F1", t["id"], {"supply_type": "nonsense"})
