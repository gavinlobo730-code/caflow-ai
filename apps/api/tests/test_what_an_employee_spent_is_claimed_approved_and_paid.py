"""An employee claims what they spent, somebody approves it, and the next payroll pays it; a flexible benefit is drawn against bills (POST-B-149, migration 987).

WHAT WAS MISSING
    Money an employee spent for the employer could only be typed by the practice as a one-time payment: nobody could ask, no bill was kept, and nobody was recorded as having
    approved it. A flexible benefit had no place at all.

Every figure is worked by hand. Asha has basic pay of Rs 30,000 and is outside ESI.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import routers.payroll as P
from services.payroll import attendance_sheet, run_builder, slip_gaps
from tests import seams
import routers.payroll_claims as R
import routers.portal_employee_claims as E
import services.expense_claim_service as S
from middleware.portal_auth import get_current_portal_employee
from core.storage_door import FolderStorage
from domain.payroll import claims as C
from domain.payroll.annexure2 import build_annexure_ii
from tests.e2e_harness import FakeDB, wire_e2e

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
FIRM = "00000000-0000-4000-8000-000000000001"
CLIENT, UNREACHED = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"
ITS_CLIENTS = {FIRM: [CLIENT]}
ITS_MEMBERS = {FIRM: ["Executive-1", "Reviewer-1"]}
ASHA, BALA, FAR = (f"aaaaaaaa-0000-4000-8000-00000000000{i}" for i in (1, 2, 3))
TODAY, FY = date(2026, 12, 10), "2026-27"
PDF = b"%PDF-1.4\n%a bill\n"


def _text(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


# ── the law ─────────────────────────────────────────────────────────────

def test_the_texts_say_what_the_module_says_they_say():
    code = _text("labour-codes/code-on-social-security-2020.txt")
    assert "(e) any sum paid to the employed person to defray special expenses entailed on him by the nature of his employment" in code and '"wages" means all remuneration' in code
    old = _text("income-tax/income-tax-rules-1962-part-1.txt")
    section = old[old.index("2BB. (1) For the purposes"):]
    for key, clause, words in (("tour", "a", "cost of travel on tour or on transfer"), ("daily", "b", "whether granted on tour or for the period of journey"),
                               ("conveyance", "c", "expenditure incurred on conveyance in performance of duties"), ("helper", "d", "expenditure incurred on a helper"),
                               ("academic", "e", "academic, research and training pursuits"), ("uniform", "f", "purchase or maintenance of uniform")):
        at = section.index(f"({clause}) any allowance")
        assert words in section[at:at + 260] and C.NATURES[key].rule_1962 == f"Rule 2BB(1)({clause})", key
    assert "complete details in respect of such expenditure are maintained by the employer which may, inter alia, include the date of expenditure and the nature of expenditure" in old
    assert "expenses on telephones including a mobile phone actually incurred on behalf of the employee by the employer" in old
    new = _text("income-tax/income-tax-rules-2026-pages-301-400.txt")
    section = new[new.index("280. (1) The following, by whatever name called"):]
    for key, clauses, words in (("tour", ("a", "b"), "travel on tour or on transfer"), ("daily", ("c",), "ordinary daily charges"), ("conveyance", ("d",), "expenditure incurred on conveyance"),
                                ("helper", ("e",), "expenditure incurred on a helper"), ("academic", ("f",), "academic, research"), ("uniform", ("g",), "maintenance of uniform")):
        at = section.index(f"({clauses[0]}) any ")
        assert words in section[at:at + 300] and all(f"({c})" in C.NATURES[key].rule_2026 for c in clauses), key
    assert "incurred wholly and exclusively for the performance of official duties" in _text("income-tax/income-tax-rules-2026-pages-001-100.txt")
    told = C.for_the_screen()["natures"]
    assert [n["key"] for n in told if n["pf_wages"]] == ["other"]
    assert {n["key"]: n["tax_free"] for n in told} == {"work": "both", "tour": "both", "daily": "both", "conveyance": "both", "helper": "old", "academic": "old", "uniform": "old",
                                                       "telephone": "both", "other": "none"}


@pytest.mark.parametrize("over, words", [
    ({"name": "x"}, "2 to 60 letters"), ({"name": "Travel"}, "already a kind called Travel"), ({"nature": "gym"}, "Choose what it is"),
    ({"nature": "uniform", "tax_free": "both"}, "taxed less than that"), ({"nature": "other", "tax_free": "old"}, "taxed less than that"),
    ({"month_limit_paise": 0}, "more than nothing"), ({"month_limit_paise": 5_00, "year_limit_paise": 4_00}, "cannot be more than the limit for a year")])
def test_a_kind_that_cannot_be_is_refused_in_words(over, words):
    asked = {"name": "Client visits", "nature": "work", "tax_free": "both", "month_limit_paise": None, "year_limit_paise": None, **over}
    assert any(words in p for p in C.kind_problems(asked, ["travel"]))
    assert C.kind_problems({**asked, "name": "Client visits", "nature": "work", "tax_free": "none", "month_limit_paise": 1, "year_limit_paise": 1}, []) == []


# ── the world ───────────────────────────────────────────────────────────

class Bucket:
    def __init__(self):
        self.files = {}

    def upload(self, path, file, file_options):
        self.files[path] = file

    def remove(self, paths):
        return [self.files.pop(p, None) for p in paths]

    def create_signed_url(self, path, expires_in):
        assert path in self.files
        return {"signedURL": f"https://store.example.com/{path}?for={expires_in}"}


@pytest.fixture
def world(monkeypatch, dev_header_auth):
    from main import app
    db, bucket, reads = FakeDB(), Bucket(), []
    wire_e2e(monkeypatch, db, [P, R, E])
    seams.put(monkeypatch, (P, R), "_db", lambda: db)
    seams.put(monkeypatch, (P, R), "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    seams.put(monkeypatch, "payroll", "income_tax_rate_gap", lambda fy: None)
    monkeypatch.setattr(E.db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(S, "privileged_for", lambda _db: db)
    monkeypatch.setattr(S, "service_db_or_503", lambda _what: db)
    monkeypatch.setattr(S, "ist_today", lambda: TODAY)
    monkeypatch.setattr(FolderStorage, "_store", lambda self: bucket)
    monkeypatch.setattr(R.personal_data_access, "record", lambda user, **k: reads.append(k))
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2026-04-01"})
    db.seed("client_payroll_settings", {"id": "cps", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True})
    for i, name, client, reports_to in ((ASHA, "Asha", CLIENT, BALA), (BALA, "Bala", CLIENT, None), (FAR, "Far", UNREACHED, None)):
        db.seed("payroll_employees", {"id": i, "name": name, "basic_paise": 30_000_00, "da_percent": 0, "hra_percent": 0, "other_allowances_paise": 0, "pf_applicable": True,
                                      "eps_eligible": True, "esi_applicable": False, "pt_applicable": False, "firm_id": FIRM, "client_id": client, "status": "active", "is_active": True,
                                      "joining_date": "2024-04-01", "reports_to_employee_id": reports_to, "pan": "ABCPA1234A"})
        db.seed("attendance", {"firm_id": FIRM, "employee_id": i, "month": 12, "year": 2026, "working_days": 26, "days_present": 26, "casual_leaves": 0, "sick_leaves": 0,
                               "earned_leaves": 0, "lop_days": 0})
    who = {"id": ASHA}
    app.dependency_overrides[get_current_portal_employee] = lambda: {"employee_id": who["id"], "firm_id": FIRM, "client_id": CLIENT, "auth_user_id": "auth-1", "email": "a@x.test"}
    yield type("W", (), {"db": db, "bucket": bucket, "http": TestClient(app, raise_server_exceptions=False), "reads": reads, "who": who})
    app.dependency_overrides.pop(get_current_portal_employee, None)


def _h(role="Partner"):
    return {"X-User-Role": role, "X-Firm-Id": FIRM, "X-User-Id": f"{role}-1"}


def _staff(world, method, tail, body=None, *, ok=True, **kw):
    r = world.http.request(method, f"/api/payroll/claims{tail}", json=body, headers=_h(), **kw)
    assert not ok or r.status_code == 200, r.text
    return r.json()["data"] if ok else (r.status_code, r.json().get("detail") or r.json().get("error"))


def _portal(world, method, tail="", body=None, *, ok=True, **kw):
    r = world.http.request(method, f"/api/portal/employee/claims{tail}", json=body, **kw)
    assert not ok or r.status_code == 200, r.text
    return r.json()["data"] if ok else (r.status_code, r.json().get("detail") or r.json().get("error"))


def _kind(world, name="Client visits", nature="work", tax_free="both", wages=False, **over) -> str:
    return _staff(world, "POST", "/kinds", {"client_id": CLIENT, "name": name, "nature": nature, "tax_free": tax_free, "pf_wages": wages, "esi_wages": wages, "needs_bill": False,
                                            **over})["id"]


def _claim(world, kind, amount=2_000_00, *, on="2026-12-02", what="Taxi to a client", bill=None, ok=True):
    data = {"kind_id": kind, "spent_on": on, "amount_paise": str(amount), "what": what}
    r = world.http.post("/api/portal/employee/claims", data=data, files={"bill": bill} if bill else None)
    assert not ok or r.status_code == 200, r.text
    return r.json()["data"]["id"] if ok else (r.status_code, r.json().get("detail") or r.json().get("error"))


def _decide(world, claim, *, ok=True, **over):
    return _staff(world, "POST", f"/{claim}/decide", {"client_id": CLIENT, "approve": True, **over}, ok=ok)


def _run(month="2026-12") -> dict:
    with pytest.MonkeyPatch.context() as only_here:                                  # a sign-in by header works only where no database is named
        only_here.setenv("SUPABASE_URL", "test://db")
        return P.create_run(run_builder.PayrollRunIn(client_id=CLIENT, month=month), {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"})["data"]


def _slip(world, run, employee=ASHA) -> dict:
    return next(s for s in world.db.rows("payroll_slips") if s["run_id"] == run["id"] and s["employee_id"] == employee)


def _release(world, run) -> None:
    next(r for r in world.db.rows("payroll_runs") if r["id"] == run["id"])["status"] = "finalized"


def _mine(world) -> dict:
    return _portal(world, "GET", params={"financial_year": FY})


# ── a claim ─────────────────────────────────────────────────────────────

def test_a_claim_with_its_bill_is_asked_approved_and_paid_in_the_next_run_without_tax(world):
    """The ledger's own acceptance: asked with a proof, approved, in the next run as a reimbursement that is not taxed; and a refused one is not."""
    kind = _kind(world, needs_bill=True)
    assert _claim(world, kind, ok=False)[1].startswith("Client visits needs the bill")
    paid = _claim(world, kind, 2_000_00, bill=("taxi.pdf", PDF, "application/pdf"))
    refused = _claim(world, kind, 900_00, what="Lunch", bill=("lunch.pdf", PDF, "application/pdf"))
    path = next(iter(world.bucket.files))
    assert path.startswith(f"{FIRM}/{CLIENT}/employee-claims/{ASHA}/{paid}_")
    assert _staff(world, "GET", f"/{paid}/bill", params={"client_id": CLIENT})["download_url"].endswith("?for=300")
    assert _decide(world, refused, approve=False, ok=False) == (422, "Say why it is refused. The employee sees it.")
    _decide(world, refused, approve=False, note="Not for work")
    assert _decide(world, paid)["pay_month"] == "2026-12"

    without = _slip(world, _run(), BALA)
    slip = next(s for s in world.db.rows("payroll_slips") if s["employee_id"] == ASHA)
    assert slip["gross_paise"] - without["gross_paise"] == 2_000_00 == slip["net_paise"] - without["net_paise"]
    assert (slip["one_time_earnings_paise"], slip["one_time_taxable_paise"]) == (2_000_00, 0)
    assert (slip["pf_wages_paise"], slip["pf_employee_paise"], slip["tds_paise"]) == (without["pf_wages_paise"], without["pf_employee_paise"], without["tds_paise"])
    assert [(x["label"], x["amount_paise"], x["kind"], x["claim_id"], x["perquisite"]) for x in slip["one_time_lines"]] == [
        ("Client visits", 2_000_00, "reimbursement", paid, False)]
    assert {c["id"]: (c["status"], c["payment"]) for c in _mine(world)["claims"]} == {paid: ("approved", "to_pay"), refused: ("refused", None)}
    _release(world, {"id": slip["run_id"]})
    assert {c["id"]: c["payment"] for c in _mine(world)["claims"]}[paid] == "paid"
    assert _staff(world, "POST", f"/{paid}/cancel", {"client_id": CLIENT, "note": "Wrong"}, ok=False)[1].startswith("The released payslip of December 2026 pays this.")


def test_part_of_a_claim_is_approved_with_a_reason_and_a_second_decision_is_refused(world):
    claim = _claim(world, _kind(world))
    assert _decide(world, claim, approved_paise=3_000_00, ok=False)[1].startswith("Approve what was claimed or part of it.")
    assert _decide(world, claim, approved_paise=1_500_00, ok=False)[1].startswith("Say why only part of it")
    _decide(world, claim, approved_paise=1_500_00, note="No receipt for the rest")
    assert _decide(world, claim, ok=False) == (409, "This claim has already been decided or withdrawn.")
    told = _mine(world)["claims"][0]
    assert (told["approved_paise"], told["decision_note"]) == (1_500_00, "No receipt for the rest")
    assert _portal(world, "POST", f"/{claim}/withdraw", ok=False)[0] == 409


def test_a_claim_is_for_money_already_spent_by_somebody_already_here(world):
    kind = _kind(world)
    assert _claim(world, kind, on="2026-12-11", ok=False)[1].startswith("11 Dec 2026 has not come yet.")
    assert "joined on 01 Apr 2024" in _claim(world, kind, on="2024-03-31", ok=False)[1]
    assert _claim(world, kind, 0, ok=False)[0] == 422 and _claim(world, kind, what="  ", ok=False)[0] == 422


def test_a_limit_counts_what_waits_and_what_was_approved_and_not_what_was_refused(world):
    kind = _kind(world, name="Phone", nature="telephone", month_limit_paise=1_000_00, year_limit_paise=1_500_00)
    first = _claim(world, kind, 800_00)
    assert _claim(world, kind, 300_00, ok=False) == (409, "Phone is limited to ₹1,000.00 for December 2026. ₹800.00 of it is claimed already, so ₹200.00 is left.")
    _decide(world, first, approve=False, note="No")
    _claim(world, kind, 1_000_00)
    assert _claim(world, kind, 600_00, on="2026-11-20", ok=False)[1] == "Phone is limited to ₹1,500.00 for 2026-27. ₹1,000.00 of it is claimed already, so ₹500.00 is left."
    assert _claim(world, kind, 600_00, on="2026-03-20")                       # another year


def test_a_uniform_is_taxed_under_the_new_regime_and_not_under_the_old(world):
    rows = C.rows_of_a_month([{"id": "c", "employee_id": e, "kind_id": "k", "approved_paise": 500_00} for e in ("a", "b", "c")],
                             {"k": {"name": "Uniform", "nature": "uniform", "pf_wages": False, "esi_wages": False, "tax_free": "old"}}, [], {"a": "old", "b": "new"})
    assert [(r["employee_id"], r["taxable"], r["perquisite"]) for r in rows] == [("a", False, False), ("b", True, True), ("c", True, True)]


def test_a_gym_bill_is_taxed_is_wages_and_is_a_perquisite_in_the_years_statement(world):
    claim = _claim(world, _kind(world, name="Gym", nature="other", tax_free="none", wages=True), 5_000_00, what="A gym")
    _decide(world, claim)
    run = _run()
    slip, plain = _slip(world, run), _slip(world, run, BALA)
    assert (slip["one_time_pf_wages_paise"], plain["one_time_pf_wages_paise"]) == (5_000_00, 0) and slip["one_time_taxable_paise"] == 5_000_00
    people = {i: {"id": i, "name": n, "pan": "ABCPA1234A", "joining_date": "2024-04-01"} for i, n in ((ASHA, "Asha"), (BALA, "Bala"))}
    rows = {r.employee_id: r for r in build_annexure_ii(slips=[slip, plain], employees_by_id=people, financial_year=FY, standard_deduction_paise=75_000_00).rows}
    assert rows[ASHA].perquisites_17_2_paise == 5_000_00 and rows[BALA].perquisites_17_2_paise == 0
    assert rows[ASHA].salary_17_1_paise == rows[BALA].salary_17_1_paise


# ── released months and changes ────────────────────────────────────────

def test_a_claim_approved_after_the_run_was_made_is_said_at_release_and_can_be_moved_on(world):
    kind = _kind(world)
    run = _run()
    claim = _claim(world, kind)
    _decide(world, claim)
    slip = _slip(world, run)
    said = slip_gaps._claim_gaps([slip], {ASHA: {"name": "Asha"}}, "2026-12", attendance_sheet._claim_rows_for(world.db, FIRM, CLIENT, "2026-12"))
    assert said == ["Asha: the claims approved for December 2026 are ₹2,000.00 and the payslip pays ₹0.00. Make the run again so that it pays what was approved."]
    assert slip_gaps._claim_gaps([], {}, "2026-12", attendance_sheet._claim_rows_for(world.db, FIRM, CLIENT, "2026-12"))[0].startswith("An employee with no payslip in this run: ")
    _release(world, run)
    assert _mine(world)["claims"][0]["payment"] == "left_out"
    assert _staff(world, "POST", f"/{claim}/month", {"client_id": CLIENT, "pay_month": "2026-12"}, ok=False)[1].startswith("The payroll of December 2026 is released")
    assert _staff(world, "POST", f"/{claim}/month", {"client_id": CLIENT})["pay_month"] == "2027-01"
    assert _staff(world, "POST", f"/{claim}/month", {"client_id": CLIENT, "pay_month": "2025-10"}, ok=False)[1] == "Claims are paid in November 2025 or later."
    _staff(world, "POST", f"/{claim}/cancel", {"client_id": CLIENT, "note": "Paid in cash"})
    assert _mine(world)["claims"][0]["status"] == "cancelled" and attendance_sheet._claim_rows_for(world.db, FIRM, CLIENT, "2027-01") == []


def test_a_kind_with_a_claim_stays_and_keeps_what_it_is(world):
    kind = _kind(world)
    body = {"client_id": CLIENT, "name": "Client visits", "nature": "tour", "tax_free": "both", "pf_wages": False, "esi_wages": False}
    assert _staff(world, "PUT", f"/kinds/{kind}", {**body, "nature": "work"})["name"] == "Client visits"
    _claim(world, kind, bill=("t.pdf", PDF, "application/pdf"))
    assert _staff(world, "PUT", f"/kinds/{kind}", body, ok=False)[0] == 409
    assert "Switch it off instead" in _staff(world, "DELETE", f"/kinds/{kind}", params={"client_id": CLIENT}, ok=False)[1]
    _staff(world, "PUT", f"/kinds/{kind}", {**body, "nature": "work", "is_active": False})
    assert _claim(world, kind, ok=False) == (409, "Client visits is switched off.") and _mine(world)["kinds"] == []
    other = _kind(world, name="Tolls", nature="tour")
    _staff(world, "DELETE", f"/kinds/{other}", params={"client_id": CLIENT})
    assert [k["name"] for k in world.db.rows("payroll_claim_kinds")] == ["Client visits"]


# ── the portal ──────────────────────────────────────────────────────────

def test_the_person_somebody_reports_to_decides_their_claims_and_nobody_elses(world):
    kind = _kind(world)
    mine = _claim(world, kind)
    assert (_mine(world)["decides_for"], _mine(world)["waiting"]) == (0, [])
    assert _portal(world, "POST", f"/{mine}/decide", {"approve": True}, ok=False)[0] == 404              # not one's own
    world.who["id"] = BALA
    theirs = _claim(world, kind, what="Bala's taxi")
    told = _mine(world)
    assert told["decides_for"] == 1 and [(w["name"], w["what"], w["amount_paise"]) for w in told["waiting"]] == [("Asha", "Taxi to a client", 2_000_00)]
    assert _portal(world, "POST", f"/{theirs}/decide", {"approve": True}, ok=False)[0] == 404
    assert _portal(world, "POST", f"/{mine}/withdraw", ok=False)[0] == 404
    assert _portal(world, "POST", f"/{mine}/decide", {"approve": True, "pay_month": "2027-03"})["pay_month"] == "2026-12"       # the month is the practice's
    world.who["id"] = ASHA
    assert _mine(world)["claims"][0]["decided_by_name"] == "Bala"
    assert _portal(world, "GET", f"/{theirs}/bill", ok=False)[0] == 404


def test_a_claim_of_another_client_and_a_client_out_of_reach_are_not_there(world, monkeypatch):
    kind = _kind(world)
    claim = _claim(world, kind)
    world.db.rows("payroll_claims")[0]["client_id"] = UNREACHED
    assert _decide(world, claim, ok=False) == (404, S.NO_CLAIM)
    monkeypatch.setattr("core.authz.can_access_client", lambda user, client: False)
    monkeypatch.setattr(R, "assert_client_access", lambda user, client: (_ for _ in ()).throw(R.expense_claim_service._refuse("no", 404)))
    assert _staff(world, "GET", "", params={"client_id": UNREACHED, "financial_year": FY}, ok=False)[0] == 404


def test_a_bill_whose_claim_could_not_be_saved_is_taken_out_again(world, monkeypatch):
    kind = _kind(world)
    monkeypatch.setattr(S, "service_db_or_503", lambda _what: (_ for _ in ()).throw(RuntimeError("away")))
    assert _claim(world, kind, bill=("t.pdf", PDF, "application/pdf"), ok=False)[0] == 500 and world.bucket.files == {}


# ── the flexible benefit ────────────────────────────────────────────────

def _plan(world, total, choices, *, ok=True, **over):
    return _staff(world, "PUT", "/flexible", {"client_id": CLIENT, "employee_id": ASHA, "financial_year": FY, "total_paise": total, "choices": choices, **over}, ok=ok)


def test_a_flexible_benefit_is_divided_claimed_against_bills_and_what_is_left_is_paid_as_pay(world):
    phone, uniform = _kind(world, name="Phone", nature="telephone", is_flexible=True), _kind(world, name="Uniform", nature="uniform", tax_free="old", is_flexible=True)
    assert _claim(world, phone, ok=False)[1] == "Phone comes out of the flexible benefit, and nothing of it is put under Phone for 2026-27."
    assert _plan(world, 10_000_00, {phone: 11_000_00}, ok=False)[1].startswith("₹11,000.00 is put under the kinds")
    _plan(world, 10_000_00, {}, choose_by="2026-12-31")
    assert _portal(world, "PUT", "/flexible", {"choices": {phone: 3_000_00, uniform: 2_000_00}}, params={"financial_year": FY})["id"]
    assert _claim(world, phone, 3_500_00, ok=False)[1] == "Phone is limited to ₹3,000.00 by what is put under it for 2026-27."
    claim = _claim(world, phone, 2_500_00)
    assert _portal(world, "PUT", "/flexible", {"choices": {phone: 1_000_00}}, params={"financial_year": FY}, ok=False)[1].startswith("Phone: ₹2,500.00 is claimed already")
    plan = _mine(world)["plan"]
    assert (plan["left_paise"], plan["waiting"], plan["chosen"]) == (10_000_00, 1, True)
    left = f"/flexible/{plan['id']}/pay-what-is-left"
    assert _staff(world, "POST", left, {"client_id": CLIENT, "pay_month": "2027-03"}, ok=False)[1] == "A claim on this benefit is still waiting. Decide it first."
    _decide(world, claim, pay_month="2027-01")
    assert _staff(world, "POST", left, {"client_id": CLIENT, "pay_month": "2026-12"}) == {"payout_month": "2026-12", "payout_paise": 7_500_00}
    assert "already set to be paid in December 2026" in _claim(world, phone, 100_00, ok=False)[1]
    assert _plan(world, 20_000_00, {}, ok=False)[0] == 409
    assert _staff(world, "POST", f"/{claim}/cancel", {"client_id": CLIENT, "note": "Wrong"}, ok=False)[1].startswith("What was left of the flexible benefit for 2026-27 is set")
    run = _run()
    slip, plain = _slip(world, run), _slip(world, run, BALA)
    assert slip["gross_paise"] - plain["gross_paise"] == 7_500_00 == slip["one_time_taxable_paise"] == slip["one_time_pf_wages_paise"]
    assert [x["label"] for x in slip["one_time_lines"]] == ["Flexible benefit not claimed, 2026-27"] and C.perquisite_of(slip) == 0
    _release(world, run)
    assert _staff(world, "POST", left, {"client_id": CLIENT}, ok=False)[0] == 409


def test_the_time_to_choose_ends(world):
    phone = _kind(world, name="Phone", nature="telephone", is_flexible=True)
    assert _portal(world, "PUT", "/flexible", {"choices": {}}, params={"financial_year": FY}, ok=False)[0] == 404
    _plan(world, 5_000_00, {phone: 5_000_00}, choose_by="2026-12-09")
    assert _portal(world, "PUT", "/flexible", {"choices": {phone: 1_00}}, params={"financial_year": FY}, ok=False)[1].startswith("The time to choose is over.")


# ── the register ────────────────────────────────────────────────────────

def test_the_register_lists_the_paid_work_expenses_with_the_employers_certificate(world):
    kind, tour = _kind(world), _kind(world, name="Tours", nature="tour")
    for k, amount, what in ((kind, 1_23_456_78, "=HYPERLINK(1)"), (kind, 500_00, "Taxi"), (tour, 700_00, "Hotel")):
        _decide(world, _claim(world, k, amount, what=what))
    told = _staff(world, "GET", "/register", params={"client_id": CLIENT, "financial_year": FY})
    assert told["rows"] == 0                                                        # nothing is paid yet
    _release(world, _run())
    told = _staff(world, "GET", "/register", params={"client_id": CLIENT, "financial_year": FY})
    lines = told["csv"].splitlines()
    assert told["rows"] == 2 and "123456.78" in told["csv"] and "Hotel" not in told["csv"] and ",=HYPERLINK" not in told["csv"]
    assert C.CERTIFICATE in lines[-2] and [r["route"] for r in world.reads][-1] == "/api/payroll/claims/register"


@pytest.mark.parametrize("role, method, tail", [("Executive", "GET", "/setup"), ("Reviewer", "GET", ""), ("Executive", "POST", "/kinds")])
def test_the_payroll_tier_alone_reaches_the_practices_side(world, role, method, tail):
    r = world.http.request(method, f"/api/payroll/claims{tail}", params={"client_id": CLIENT, "financial_year": FY}, json={}, headers=_h(role))
    assert r.status_code == 403
