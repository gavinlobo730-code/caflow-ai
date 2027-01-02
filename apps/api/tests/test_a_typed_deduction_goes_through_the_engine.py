"""
A deduction a CA types in is computed by the engine, not by the browser.

WHAT WAS WRONG (TDS-05)
    apps/web/app/tds/page.tsx carried its own section/rate table and its own
    arithmetic — `Math.round((grossPaise * tdsRate) / 100)` — and inserted the
    result straight into tds_deductions over PostgREST. There was no endpoint
    anywhere in apps/api that created such a row, so the browser was the only
    thing that could, and rbac() never ran on the path it used.

    The table was wrong in eight ways, not the two the finding named. Every one
    below is asserted against the engine rather than described:

      s.194C   flat 2%   -> 1% for an individual/HUF. Double.
      s.194D   flat 5%   -> 2% individual, 10% company. Wrong BOTH ways, and the
                            company case UNDER-deducts, which is the direction
                            that disallows the expenditure under s.40(a)(ia).
      s.194H   5%        -> 2%. Finance (No. 2) Act 2024. 2.5x.
      s.194Q   0.1% of the whole sum -> 0.1% of the EXCESS over Rs.50 lakh.
      s.194IA  offered at 1% -> not in the registry at all; the engine raises.
      s.192    selecting it left the PREVIOUS rate in the box, so salary was
               written at 10% into a register 26Q is assembled from.
      every section: no threshold test at all.
      every section: no FY aggregate, so nothing was ever credited under s.200.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.e2e_harness import FakeDB
from core.auth import get_current_user

FIRM = "F1"
CLIENT = "C1"
ITS_CLIENTS = {FIRM: [CLIENT]}
ITS_MEMBERS = {FIRM: ["u2", "u1"]}
EXEC = {"id": "u2", "firm_id": FIRM, "role": "Executive",
        "email": "e@f1.test", "auth_user_id": "auth-exec"}
MANAGER = {"id": "u1", "firm_id": FIRM, "role": "Manager",
           "email": "m@f1.test", "auth_user_id": "auth-mgr"}
REVIEWER = {"id": "u3", "firm_id": FIRM, "role": "Reviewer",
            "email": "r@f1.test", "auth_user_id": "auth-rev"}

# 4th char P = individual, C = company (is_company_pan reads exactly that).
PAN_INDIVIDUAL = "AAAPA1234A"
PAN_COMPANY = "AAACA1234A"


@pytest.fixture
def app_db(monkeypatch):
    import routers.tds_workspace as mod
    db = FakeDB()
    monkeypatch.setattr(mod, "log_event", lambda *a, **k: None)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
    # The register is written with the privileged client (POST-A-443), which in production reaches the same database: the double stands in for both.
    monkeypatch.setattr("core.supabase_client.get_service_supabase", lambda: db)
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.test")
    app = FastAPI()
    app.include_router(mod.router)
    return app, db


def _client(app, user=EXEC):
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app, raise_server_exceptions=False)


def _post(app, user=EXEC, **over):
    body = {"client_id": CLIENT, "deductee_name": "Acme Services",
            "deductee_pan": PAN_COMPANY, "section": "194J(B)",
            "payment_amount_paise": 1_00_000_00,
            "transaction_date": "2026-06-15"}
    body.update(over)
    return _client(app, user).post("/api/tds-workspace/deductions", json=body)


# ── the eight wrong numbers, each asserted ───────────────────────────────────

def test_194c_charges_an_individual_one_percent_not_two(app_db):
    """The browser charged everyone the company rate."""
    app, db = app_db
    r = _post(app, section="194C", deductee_pan=PAN_INDIVIDUAL,
              payment_amount_paise=5_00_000_00)   # Rs.5,00,000, over both limbs
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["tds_rate_pct"] == 1.0, "s.194C is 1% for an individual/HUF"
    assert d["tds_paise"] == 5_00_000_00 // 100      # 1%
    # ...and the browser would have said:
    assert round(5_00_000_00 * 2 / 100) == 2 * d["tds_paise"]


def test_194d_is_two_percent_for_an_individual_and_ten_for_a_company(app_db):
    """The browser's flat 5% was wrong in both directions. The company case is
    the dangerous one: under-deducting disallows the whole expenditure."""
    app, db = app_db
    ind = _post(app, section="194D", deductee_pan=PAN_INDIVIDUAL,
                payment_amount_paise=1_00_000_00).json()["data"]
    assert ind["tds_rate_pct"] == 2.0

    db2 = _post(app, section="194D", deductee_pan=PAN_COMPANY,
                payment_amount_paise=1_00_000_00).json()["data"]
    assert db2["tds_rate_pct"] == 10.0, "s.194D is 10% for a domestic company"
    assert db2["tds_paise"] > round(1_00_000_00 * 5 / 100), (
        "the browser's 5% UNDER-deducted a company by half")


def test_194h_is_two_percent(app_db):
    """Finance (No. 2) Act 2024 cut it from 5%."""
    app, _ = app_db
    d = _post(app, section="194H", payment_amount_paise=1_00_000_00).json()["data"]
    assert d["tds_rate_pct"] == 2.0
    assert d["tds_paise"] == 2_000_00


def test_194q_is_charged_on_the_excess_not_the_whole_sum(app_db):
    """s.194Q(1): '0.1 per cent of such sum EXCEEDING fifty lakh rupees'."""
    app, _ = app_db
    d = _post(app, section="194Q", payment_amount_paise=60_00_000_00).json()["data"]
    assert d["tds_paise"] == 10_00_000_00 // 1000, "0.1% of the Rs.10L excess"
    assert d["tds_paise"] == 1_000_00
    # the browser charged 0.1% of the whole Rs.60L — six times as much
    assert round(60_00_000_00 * 0.1 / 100) == 6 * d["tds_paise"]


def test_a_section_the_engine_does_not_hold_is_refused(app_db):
    """s.194IA was in the old dropdown at 1% and is absent from the registry.
    Every row recorded under it was a number no backend path could reproduce."""
    app, db = app_db
    r = _post(app, section="194IA", payment_amount_paise=50_00_000_00)
    assert r.status_code == 422
    assert "194IA" in r.json()["detail"]
    assert db.rows("tds_deductions") == []


@pytest.mark.parametrize("section, word", [("192", "salary"), ("206C", "collected"), ("194N", "bank")])
def test_a_section_the_engine_answers_wrongly_for_is_refused_before_it_is_asked(app_db, section, word):
    """Section 192 resolves to a nil, section 206C to 0.1% of every rupee and section 194N to its ordinary rate: none of the three
    RAISES, so the refusal that used to be made only when the engine raised never reached them, and a row was recorded at a figure
    nobody would defend. The deduction form does not offer them; the save refuses them too."""
    app, db = app_db
    r = _post(app, section=section, payment_amount_paise=50_00_000_00)
    assert r.status_code == 422, r.text
    assert word in r.json()["detail"].lower(), r.json()["detail"]
    assert db.rows("tds_deductions") == []


def test_every_section_the_server_marks_unavailable_for_a_deduction_is_refused_by_the_save(app_db):
    """The rule, not three spellings of it: `register_eligible` on GET /api/tds/sections and this save are one function's answer
    (asked for the register), so a section added to the registry that the function refuses is refused here as well."""
    from domain.tds.residency import deduction_section_refusal
    from domain.tds.section_rates import tds_rates_for
    app, db = app_db
    refused = [s for s in tds_rates_for("2026-27").sections if deduction_section_refusal(s, "2026-27", on="register")]
    assert {"192", "206C"} <= set(refused), refused
    for section in refused:
        r = _post(app, section=section, payment_amount_paise=50_00_000_00)
        assert r.status_code == 422, (section, r.status_code, r.text)
    assert db.rows("tds_deductions") == []


def test_correcting_a_row_recorded_under_a_refused_section_is_refused_and_deleting_it_is_not(app_db):
    """Rows recorded before the save refused these exist (the old screen offered section 192). They can be removed; they cannot be
    re-saved as if the engine had answered for them."""
    app, db = app_db
    db.seed("tds_deductions", {
        "id": "D7", "firm_id": FIRM, "client_id": CLIENT, "section": "192", "deductee_name": "Old row",
        "deductee_pan": PAN_INDIVIDUAL, "payment_amount_paise": 50_00_000_00, "tds_paise": 0, "tds_rate_pct": 0,
        "transaction_date": "2026-06-15"})
    r = _client(app, MANAGER).patch("/api/tds-workspace/deductions/D7", json={"deductee_name": "Renamed"})
    assert r.status_code == 422, r.text
    assert db.rows("tds_deductions")[0]["deductee_name"] == "Old row"
    assert _client(app, MANAGER).delete("/api/tds-workspace/deductions/D7").status_code == 200
    assert db.rows("tds_deductions") == []


def test_below_the_threshold_nothing_is_deducted(app_db):
    """The browser applied a rate from the first rupee. s.194J's threshold is
    Rs.50,000, so a Rs.20,000 fee carries nothing."""
    app, _ = app_db
    d = _post(app, section="194J(B)", payment_amount_paise=20_000_00).json()["data"]
    assert d["tds_paise"] == 0
    assert d["explain"]["applies"] is False
    assert d["explain"]["reason"] == "below_threshold"
    # The RATE stored is 0 too, not 10 — a s.203 certificate must not later
    # claim a rate was applied when nothing was deducted.
    assert d["tds_rate_pct"] == 0


def test_no_pan_floors_the_rate_at_twenty_percent(app_db):
    """IT Act s.206AA. The browser had no PAN awareness at all."""
    app, _ = app_db
    d = _post(app, section="194H", deductee_pan=None,
              payment_amount_paise=1_00_000_00).json()["data"]
    assert d["tds_rate_pct"] == 20.0
    assert d["tds_paise"] == 20_000_00


# ── which limb of the rate was applied, and why (sweep-tds-mca-08) ───────────
#
# is_company_pan() reads the PAN's 4th character to pick 194C's 1%/2% split,
# and defaults to the higher, non-individual rate wherever it cannot — so a
# freshly-typed vendor with a synthetic or absent PAN was silently charged the
# higher rate with nothing on the row saying so. rate_basis names the limb and
# the character (or the absence) that decided it, on every row.

def test_rate_basis_names_the_individual_limb_and_the_pan_character(app_db):
    app, _ = app_db
    d = _post(app, section="194C", deductee_pan=PAN_INDIVIDUAL,
              payment_amount_paise=5_00_000_00).json()["data"]
    basis = d["explain"]["rate_basis"]
    assert "individual/HUF" in basis
    assert "PAN 4th character P" in basis


def test_rate_basis_names_the_non_individual_limb_and_the_pan_character(app_db):
    app, _ = app_db
    d = _post(app, section="194C", deductee_pan=PAN_COMPANY,
              payment_amount_paise=5_00_000_00).json()["data"]
    basis = d["explain"]["rate_basis"]
    assert "non-individual" in basis
    assert "PAN 4th character C" in basis


def test_rate_basis_explains_the_default_when_there_is_no_pan(app_db):
    """A freshly-typed vendor with no matching record must not silently get
    the higher rate with no statement of why — the finding's own complaint. It used to name "the non-individual rate", which is 2% here, beside a tax of 20%."""
    app, _ = app_db
    d = _post(app, section="194C", deductee_pan=None,
              payment_amount_paise=5_00_000_00).json()["data"]
    basis = d["explain"]["rate_basis"]
    assert "non-individual" not in basis
    assert "no PAN is on file" in basis and "20%, whichever is higher" in basis
    assert d["tds_rate_pct"] == 20.0
    bought = _post(app, section="194Q", deductee_pan=None, payment_amount_paise=60_00_000_00).json()["data"]
    assert "5%, whichever is higher" in bought["explain"]["rate_basis"]


# ── the aggregate, which the browser had no notion of ────────────────────────

def test_the_fy_aggregate_triggers_and_credits_what_was_already_withheld(app_db):
    """Four Rs.30,000 fees under s.194J. Nothing crosses the Rs.50,000 single
    threshold, but the FY aggregate limb does — and once it does the charge is
    on the WHOLE aggregate, with s.200 crediting what earlier entries withheld.
    """
    app, db = app_db
    paid = []
    for n in range(4):
        d = _post(app, section="194J(B)", payment_amount_paise=30_000_00,
                  transaction_date=f"2026-0{5 + n}-10").json()["data"]
        paid.append(d["tds_paise"])

    # 1st and 2nd: below the aggregate too (Rs.30k, Rs.60k > Rs.50k at the 2nd).
    assert paid[0] == 0, "first Rs.30,000 is under both limbs"
    # The one that crosses carries the year's tax on the whole aggregate...
    assert paid[1] == 6_000_00, "10% of the Rs.60,000 aggregate"
    # ...and each later one charges the new aggregate less what is already in.
    assert paid[2] == 3_000_00, "10% of Rs.90,000 less the Rs.6,000 already held"
    assert paid[3] == 3_000_00
    assert sum(paid) == 12_000_00, "10% of the Rs.1,20,000 year, once"


def test_the_aggregate_is_per_payee_and_per_section(app_db):
    """A second payee's payments must not push the first over a threshold."""
    app, _ = app_db
    _post(app, section="194J(B)", deductee_pan=PAN_COMPANY,
          payment_amount_paise=45_000_00)
    other = _post(app, section="194J(B)", deductee_pan="AAACB9999B",
                  deductee_name="Other Co",
                  payment_amount_paise=20_000_00).json()["data"]
    assert other["tds_paise"] == 0, "a stranger's payments are not this payee's"


def test_a_row_with_no_pan_is_never_aggregated_with_another(app_db):
    """Two unrelated payees both missing a PAN are not the same person."""
    app, _ = app_db
    _post(app, section="194H", deductee_pan=None, payment_amount_paise=15_000_00)
    second = _post(app, section="194H", deductee_pan=None,
                   deductee_name="Someone Else",
                   payment_amount_paise=15_000_00).json()["data"]
    assert second["explain"]["fy_prior_taxable_paise"] == 0


# ── what it stores, and what it says about itself ────────────────────────────

def test_the_quarter_is_the_one_vocabulary_the_bill_path_uses(app_db):
    """The screen used to write "Q1 (Apr-Jun)" and the bill path "Q3 2026-27" —
    three spellings on a column that had no CHECK, matched by nothing
    downstream. Migration 347 settles it on the schema's own: the bare quarter
    here, the year in financial_year, as on the other three TDS tables."""
    app, db = app_db
    _post(app, transaction_date="2026-11-20", payment_amount_paise=1_00_000_00)
    from services.tds_register_service import fy_label, fy_quarter
    from datetime import date
    row = db.rows("tds_deductions")[0]
    assert row["quarter"] == fy_quarter(date(2026, 11, 20)) == "Q3"
    assert row["financial_year"] == fy_label(date(2026, 11, 20)) == "2026-27"


def test_a_deduction_that_names_no_supplier_says_its_year_has_no_bills_in_it(app_db):
    """A deduction that names no supplier (none holds its PAN here) is added up with the other typed deductions for its PAN that name none,
    and not with any supplier's bills: said on the row, because the number is right about what it saw (POST-A-078)."""
    app, _ = app_db
    d = _post(app, payment_amount_paise=1_00_000_00).json()["data"]
    from domain.tds.manual_register import GAP_NO_SUPPLIER
    assert d["vendor_id"] is None and d["explain"]["supplier"] is None
    assert GAP_NO_SUPPLIER in d["explain"]["gaps"]
    assert any("purchase bills" in m.lower() and "pick the supplier" in m.lower() for m in d["explain"]["gap_messages"])


def test_the_request_cannot_carry_a_rate_or_an_amount(app_db):
    """The engine's answers are not the caller's to supply. A request model
    that accepted them would keep the browser's arithmetic alive behind an
    endpoint that looks authoritative."""
    import routers.tds_workspace as mod
    fields = set(mod.CreateDeductionRequest.model_fields)
    assert not fields & {"tds_rate_pct", "tds_paise", "tds_rate_bps",
                         "rate", "rate_pct"}


# ── who may do it ────────────────────────────────────────────────────────────

def test_a_reviewer_cannot_record_a_deduction(app_db):
    """tds:compute is Executive+. This is the app-layer half of migration 345."""
    app, db = app_db
    r = _post(app, user=REVIEWER)
    assert r.status_code == 403
    assert db.rows("tds_deductions") == []


def test_deleting_needs_manager_not_executive(app_db):
    """tds:write, matching the DELETE tier migration 345 gives the table:
    removing a statutory register row is not data entry."""
    app, db = app_db
    made = _post(app).json()["data"]
    assert _client(app, EXEC).delete(
        f"/api/tds-workspace/deductions/{made['id']}").status_code == 403
    assert _client(app, MANAGER).delete(
        f"/api/tds-workspace/deductions/{made['id']}").status_code == 200
    assert db.rows("tds_deductions") == []


def test_a_bill_sourced_row_is_not_editable_here(app_db):
    """sync_for_bill owns it and rebuilds it on every receive, so an edit would
    look like it worked and silently revert."""
    app, db = app_db
    db.seed("tds_deductions", {
        "id": "D9", "firm_id": FIRM, "client_id": CLIENT, "purchase_bill_id": "B1",
        "section": "194J(B)", "deductee_name": "V", "deductee_pan": PAN_COMPANY,
        "payment_amount_paise": 1_00_000_00, "tds_paise": 10_000_00,
        "tds_rate_pct": 10, "transaction_date": "2026-06-15"})

    r = _client(app, EXEC).patch("/api/tds-workspace/deductions/D9",
                                 json={"payment_amount_paise": 1})
    assert r.status_code == 409
    assert "purchase bill" in r.json()["detail"]
    assert db.rows("tds_deductions")[0]["payment_amount_paise"] == 1_00_000_00


def test_correcting_a_typed_row_re_runs_the_engine(app_db):
    """And excludes the row itself from its own aggregate."""
    app, db = app_db
    made = _post(app, section="194H", payment_amount_paise=1_00_000_00).json()["data"]
    assert made["tds_paise"] == 2_000_00

    fixed = _client(app, EXEC).patch(
        f"/api/tds-workspace/deductions/{made['id']}",
        json={"payment_amount_paise": 2_00_000_00}).json()["data"]
    assert fixed["tds_paise"] == 4_000_00, "2% of the corrected amount, once"
    assert fixed["explain"]["fy_prior_taxable_paise"] == 0, (
        "a row must not aggregate with itself")


def test_another_firms_row_is_not_found(app_db):
    app, db = app_db
    db.seed("tds_deductions", {"id": "D8", "firm_id": "F2", "client_id": "C9",
                               "section": "194J(B)", "deductee_name": "X",
                               "payment_amount_paise": 1, "tds_paise": 0,
                               "tds_rate_pct": 0, "transaction_date": "2026-06-15"})
    r = _client(app, MANAGER).delete("/api/tds-workspace/deductions/D8")
    assert r.status_code == 404 and r.json()["detail"] == "Not found"
    assert len(db.rows("tds_deductions")) == 1


# ── the firm's own practice is a Partner's, on the doors that name a row (POST-A-443) ──

PARTNER = {"id": "u0", "firm_id": FIRM, "role": "Partner", "email": "p@f1.test", "auth_user_id": "auth-partner"}


def _the_client_is_the_practice(monkeypatch):
    """CLIENT is the firm's internal practice client (migration 074's G1). The router's own guard reads a client id off a request; a correction and
    a removal name a ROW, so the route asks the row's client itself now that the privileged client writes the register."""
    import services.internal_client_service as ics
    monkeypatch.setattr(ics, "get_internal_client_id", lambda firm_id: CLIENT if firm_id == FIRM else None)


def test_a_manager_cannot_correct_or_remove_a_deduction_of_the_firms_own_practice(app_db, monkeypatch):
    app, db = app_db
    r = _post(app, user=PARTNER, section="194J(B)", payment_amount_paise=1_00_000_00)
    assert r.status_code == 200, r.text
    row_id = r.json()["data"]["id"]
    _the_client_is_the_practice(monkeypatch)
    before = [dict(x) for x in db._tables.get("tds_deductions", [])]
    fixed = _client(app, MANAGER).patch(f"/api/tds-workspace/deductions/{row_id}", json={"payment_amount_paise": 2_00_000_00})
    gone = _client(app, MANAGER).delete(f"/api/tds-workspace/deductions/{row_id}")
    assert fixed.status_code == 404 and gone.status_code == 404, (fixed.text, gone.text)
    assert [dict(x) for x in db._tables.get("tds_deductions", [])] == before, "nothing was written"


def test_a_partner_still_corrects_and_removes_one(app_db, monkeypatch):
    app, db = app_db
    r = _post(app, user=PARTNER, section="194J(B)", payment_amount_paise=1_00_000_00)
    row_id = r.json()["data"]["id"]
    _the_client_is_the_practice(monkeypatch)
    fixed = _client(app, PARTNER).patch(f"/api/tds-workspace/deductions/{row_id}", json={"payment_amount_paise": 2_00_000_00})
    assert fixed.status_code == 200 and fixed.json()["success"] is True, fixed.text
    gone = _client(app, PARTNER).delete(f"/api/tds-workspace/deductions/{row_id}")
    assert gone.status_code == 200 and gone.json()["success"] is True, gone.text
    assert db._tables.get("tds_deductions", []) == []


# ── POST-A-591, POST-A-722: 194R, 194O and 194S are recorded on the register, from FY 2025-26 ─────────────────────────────

def test_a_benefit_is_ten_percent_once_the_years_value_passes_twenty_thousand(app_db):
    app, _ = app_db
    below = _post(app, section="194R", deductee_pan=PAN_INDIVIDUAL, payment_amount_paise=15_000_00)
    assert below.status_code == 200, below.text
    assert below.json()["data"]["tds_paise"] == 0
    above = _post(app, section="194R", deductee_pan=PAN_INDIVIDUAL, payment_amount_paise=25_000_00, transaction_date="2026-07-01")
    assert above.status_code == 200, above.text
    # The year's aggregate (₹15,000 + ₹25,000) passes ₹20,000, and s. 393(1)(a) deducts "on the entire amount": the engine takes the
    # earlier ₹15,000 with this one, as it does for every section with a year's aggregate.
    assert above.json()["data"]["tds_paise"] == 4_000_00


def test_an_operators_deduction_is_point_one_percent_and_a_digital_asset_one_percent(app_db):
    app, _ = app_db
    eco = _post(app, section="194O", deductee_pan=PAN_COMPANY, payment_amount_paise=10_00_000_00)
    assert eco.status_code == 200 and eco.json()["data"]["tds_paise"] == 1_000_00
    vda = _post(app, section="194S", deductee_pan=PAN_COMPANY, payment_amount_paise=1_00_000_00)
    assert vda.status_code == 200 and vda.json()["data"]["tds_paise"] == 1_000_00


def test_in_fy_2025_26_the_three_are_computed_from_the_1961_act(app_db):
    """POST-A-722: s.194R(1) 10% above ₹20,000 a year (its second proviso), s.194-O(1) 0.1% of the gross, s.194S(1) 1% above ₹10,000
    (s.194S(3)(b)), read in the 1961 Act on 17-12-2026. They were refused for FY 2025-26 until then."""
    app, _ = app_db
    benefit = _post(app, section="194R", deductee_pan=PAN_INDIVIDUAL, payment_amount_paise=25_000_00, transaction_date="2025-10-01")
    assert benefit.status_code == 200, benefit.text
    assert benefit.json()["data"]["tds_paise"] == 2_500_00
    eco = _post(app, section="194O", deductee_pan=PAN_COMPANY, payment_amount_paise=10_00_000_00, transaction_date="2025-10-01")
    assert eco.status_code == 200 and eco.json()["data"]["tds_paise"] == 1_000_00, eco.text
    vda = _post(app, section="194S", deductee_pan=PAN_COMPANY, payment_amount_paise=9_000_00, transaction_date="2025-10-01")
    assert vda.status_code == 200 and vda.json()["data"]["tds_paise"] == 0, vda.text
