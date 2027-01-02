"""POST-A-996: the State somebody works in is one question, asked of everyone, and a State that is not built is named and never silent.

WHAT WAS WRONG
    The employee form offered ten States and "No Professional Tax". For somebody in Gujarat nothing was deducted, the run named nothing, the slabs the firm
    had recorded could not be reached, and the Labour Welfare Fund of Delhi or Goa was lost with the State, because both read one column.

WHAT IS HELD
    * all thirty-six are offered, each with what payroll works out there and what it does not, and a State whose text nobody read is said to be unread;
    * a State given with nothing said of its tax brings the tax with it, at every door, and a recorded "no" stays;
    * somebody with no State is named on the run and at the release;
    * a State written in words or by another code is kept as its code, and what is not a State is refused.
"""
from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from domain.payroll import employee_import as imp
from domain.payroll import exceptions, lwf, professional_tax as pt, work_state as ws
from models.payroll import EmployeeIn, EmployeeUpdateIn, PTSlabSetIn
from services import compliance_obligation_service as ob
from services.payroll import client_payroll, employee_records, pt_schedule, run_builder, run_release, slip_gaps
from tests.e2e_harness import FakeDB, wire_e2e
from tests.staff_file import SAID_OF_SOMEBODY_NEW

FIRM, CLIENT = "firm-1", "client-1"
ON = date(2026, 12, 31)
USER = {"id": "u1", "auth_user_id": "a1", "firm_id": FIRM, "role": "Partner", "email": "ca@example.in"}


def _form(recorded=(), acts=lwf.ACTS, on=ON):
    return {s["code"]: s for s in ws.for_the_form(recorded=recorded, acts=acts, on=on)}


def _emp(**kw):
    return {**dict(id="E1", name="Asha", firm_id=FIRM, client_id=CLIENT, status="active", is_active=True, basic_paise=30_000_00, da_percent=0, hra_percent=0,
                   pf_applicable=False, esi_applicable=False, pt_applicable=True, pt_state="GJ", joining_date="2024-06-01"), **kw}


# ── the thirty-six ──────────────────────────────────────────────────────────

def test_every_state_and_union_territory_is_offered_once():
    assert len(ws.STATES) == 36 and len(set(ws.STATES.values())) == 36
    assert set(lwf.LEVYING_STATES) <= set(ws.STATES)
    assert not (set(pt.UNSETTLED_STATES) & (set(pt.LEVYING_STATES) | set(pt.NON_LEVYING_STATES) | set(pt.ENDED_STATES)))


@pytest.mark.parametrize("written, code", [
    ("GJ", "GJ"), (" gj ", "GJ"), ("Gujarat", "GJ"), ("TS", "TG"), ("Orissa", "OD"), ("Jammu and Kashmir", "JK"), ("Jammu & Kashmir", "JK"),
    ("Dadra and Nagar Haveli and Daman and Diu", "DN"), ("DD", "DN"), ("Pondicherry", "PY"), ("Mumbai", None), ("ZZ", None), ("", None)])
def test_a_state_is_read_as_a_person_writes_it(written, code):
    assert ws.code_of(written) == code


def test_what_is_not_a_state_is_refused_at_every_door():
    for made in (lambda: EmployeeIn(client_id="c", name="A", pt_state="Mumbai"), lambda: EmployeeUpdateIn(pt_state="ZZ"),
                 lambda: PTSlabSetIn(state="ZZ", effective_from="2026-04-01", notification_reference="n", notification_date="2026-04-01", bands=[])):
        with pytest.raises(ValidationError, match="is not a State or union territory"):
            made()
    read = imp.validate([{"name": "Asha", "basic": "20000", "pt_state": "Mumbai"}], existing_by_code={})
    assert any(p.startswith("Row 1: 'Mumbai' is not a State") for p in read.problems)


# ── what the form is told ───────────────────────────────────────────────────

def test_the_form_says_what_is_worked_out_and_what_is_not():
    form = _form()
    assert form["KA"]["professional_tax"] == {"status": "worked_out", "note": "Nil below Rs 25,000, Rs 200 (Rs 300 in February) above that, by the month's pay."}
    assert "For women: nil up to Rs 25,000" in form["MH"]["professional_tax"]["note"]
    assert "nil up to Rs 2,25,000" in form["MP"]["professional_tax"]["note"] and "by the year's salary" in form["JH"]["professional_tax"]["note"].lower()
    assert form["TN"]["professional_tax"]["status"] == "by_town"
    for code in ("BR", "PY", "GA", "DN"):
        assert form[code]["professional_tax"]["status"] == "not_built" and "Nothing is deducted" in form[code]["professional_tax"]["note"]
    assert "tells a municipal council to" in form["GA"]["professional_tax"]["note"] and "Rs 1,000 where the income is above Rs 3,00,000" in form["BR"]["professional_tax"]["note"]
    assert form["DL"]["labour_welfare_fund"]["status"] == "not_built", "Delhi charges no professional tax on the list and has a fund"


def test_the_note_follows_the_rates_of_the_day():
    assert "Nil up to Rs 10,000" in _form(on=date(2026, 9, 30))["WB"]["professional_tax"]["note"]
    assert "Nil up to Rs 20,000" in _form(on=date(2026, 10, 1))["WB"]["professional_tax"]["note"]


def test_a_list_nobody_checked_never_reads_as_a_finding():
    """A "none" rests on an ended Act that was read, or says that no official text was."""
    for code, s in _form().items():
        for levy in (s["professional_tax"], s["labour_welfare_fund"]):
            if levy["status"] == "none":
                assert "We have not read an official text" in levy["note"] or code in pt.ENDED_STATES or pt.WHY_NONE[code] in levy["note"], (code, levy)


def test_the_reasons_a_person_is_left_out_of_the_fund_are_the_acts_own():
    form, said = _form(), {s["state"]: s["leaves_out"] for s in lwf.for_the_screen(ON)}
    assert {c: s["labour_welfare_fund"]["leaves_out"] for c, s in form.items() if s["labour_welfare_fund"]["leaves_out"]} == said


def _slabs(state):
    return {"firm_id": FIRM, "state": state, "effective_from": "2026-04-01", "notification_reference": "GJ/1", "notification_date": "2026-03-20",
            "basis": "monthly", "months": None, "from_paise": 0, "to_paise": None, "amount_paise": 200_00}


def test_the_route_reads_what_the_firm_recorded(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [pt_schedule])
    assert {s["code"]: s["professional_tax"]["status"] for s in pt_schedule.work_states(current_user=USER)}["BR"] == "not_built"
    db.seed("firm_pt_slabs", _slabs("BR"))
    assert {s["code"]: s["professional_tax"]["status"] for s in pt_schedule.work_states(current_user=USER)}["BR"] == "recorded"


# ── the tax follows from the State ──────────────────────────────────────────

def test_a_state_brings_its_tax_unless_somebody_says_no():
    def charged(**kw):
        return EmployeeIn(client_id="c", name="A", **kw).pt_applicable
    assert charged(pt_state="Gujarat") is True and EmployeeIn(client_id="c", name="A", pt_state="Gujarat").pt_state == "GJ"
    assert charged(pt_state="GJ", pt_applicable=False) is False
    assert charged() is False, "nobody said where they work, so nothing is charged and the run names them"


@pytest.mark.parametrize("stored, sent, after", [
    ({"pt_state": None, "pt_applicable": False}, {"pt_state": "GJ"}, True),
    ({"pt_state": "MH", "pt_applicable": False}, {"pt_state": "GJ"}, False),
    ({"pt_state": None, "pt_applicable": False}, {"pt_state": "GJ", "pt_applicable": False}, False),
])
def test_an_edit_that_gives_the_first_state_brings_the_tax(monkeypatch, stored, sent, after):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [employee_records])
    db.seed("payroll_employees", _emp(**stored))
    monkeypatch.setattr(employee_records.payroll_scope, "_assert_employee_scope", lambda *a, **k: CLIENT)
    employee_records.update_employee(employee_id="E1", data=EmployeeUpdateIn(**sent), current_user=USER)
    row = db.table("payroll_employees").select("*").eq("id", "E1").execute().data[0]
    assert (row["pt_state"], row["pt_applicable"]) == ("GJ", after)


def test_an_import_reads_the_state_the_same_way():
    def read(row, **kw):
        out = imp.validate([{**SAID_OF_SOMEBODY_NEW, "name": "Asha", "basic": "20000", "employee_code": "E1", **row}], existing_by_code=kw.pop("on_file", {}), **kw)
        assert not out.problems, out.problems
        return out
    made = read({"pt_state": "Kerala"}).to_create[0]
    assert (made["pt_state"], made["pt_applicable"]) == ("KL", True)
    assert read({"pt_state": "KL", "pt_applicable": "no"}).to_create[0]["pt_applicable"] is False
    assert read({}).to_create[0]["pt_applicable"] is False
    on_file = {"e1": "row-1"}
    assert read({"pt_state": "KL"}, on_file=on_file, with_no_state=frozenset({"row-1"})).to_update[0][1]["pt_applicable"] is True
    assert "pt_applicable" not in read({"pt_state": "KL"}, on_file=on_file).to_update[0][1], "a recorded no is not overwritten by a file that does not say"


# ── the run and the release ─────────────────────────────────────────────────

def test_somebody_with_no_state_is_named_once_for_the_run():
    nobody = [_emp(id=str(i), name=f"P{i}", pt_state=None, pt_applicable=False) for i in range(7)]
    [said] = ws.gaps(nobody + [_emp()])
    assert said.startswith("The State they work in is not recorded for P0, P1, P2, P3, P4 and 2 more") and "not known" in said
    assert ws.gaps([_emp(pt_state="DL", pt_applicable=False)]) == [], "a State with the tax unticked is an answer"
    assert ws.gaps([_emp(pt_state=None)]) == [], "ticked with no State has a sentence of its own"


@pytest.mark.parametrize("state, words", [("BR", "its amounts are not worked out here"), ("GA", "Whether Goa collects professional tax is not settled"),
                                         ("DN", "fixed by a notification that was not found")])
def test_a_state_that_is_not_built_is_a_gap_on_the_run(state, words):
    assert any(words in g and "NOTHING has been deducted" in g for g in slip_gaps._statutory_gaps(_emp(pt_state=state)))


@pytest.fixture()
def paid(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [run_builder, run_release])
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Demo"})
    db.seed("client_payroll_settings", {"client_id": CLIENT, "firm_id": FIRM, "payroll_enabled": True})
    return db


def test_the_run_and_the_release_both_name_them(paid):
    from models.payroll import PayrollRunIn
    paid.seed("payroll_employees", _emp(pt_state=None, pt_applicable=False))
    made = run_builder.create_run(data=PayrollRunIn(client_id=CLIENT, month="2026-11"), current_user=USER)
    assert any("The State they work in is not recorded for Asha" in g for g in made["statutory_gaps"])
    run = paid.table("payroll_runs").select("*").execute().data[0]
    assert any("The State they work in is not recorded for Asha" in g for g in run_release._release_gaps(paid, FIRM, run))


def test_the_list_of_missing_details_asks_for_it_and_knows_what_the_firm_recorded():
    def kinds(emp, **kw):
        return {g["kind"] for g in exceptions.for_employee({"pan": "ABCPE1234F", "bank_account_no": "1", "bank_ifsc": "HDFC0001234", **emp}, **kw)}
    assert kinds(_emp(pt_state=None, pt_applicable=False)) == {"work_state"}
    assert kinds(_emp(pt_state="BR")) == {"pt_state"} and kinds(_emp(pt_state="BR"), pt_covered=frozenset({"BR"})) == set() == kinds(_emp())
    assert {"work_state", "pt_state"} <= set(exceptions.KINDS)


def test_the_list_is_given_the_states_the_firm_recorded(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [client_payroll, pt_schedule])
    monkeypatch.setattr(client_payroll.personal_data_access, "record_for_clients", lambda *a, **k: None)
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Demo"})
    db.seed("client_payroll_settings", {"client_id": CLIENT, "firm_id": FIRM, "payroll_enabled": True})
    db.seed("payroll_employees", _emp(pan="ABCPE1234F", bank_account_no="1", bank_ifsc="HDFC0001234", pt_state="BR"))
    assert [x["kind"] for x in client_payroll.payroll_employee_exceptions(financial_year="2026-27", current_user=USER)["exceptions"]] == ["pt_state"]
    db.seed("firm_pt_slabs", _slabs("BR"))
    assert client_payroll.payroll_employee_exceptions(financial_year="2026-27", current_user=USER)["exceptions"] == []


def test_the_calendar_says_it_has_no_date_for_a_state_that_was_not_read():
    _rows, said = ob._professional_tax_obligations("2026-27", [ob.PtState("GA"), ob.PtState("DL")])
    assert any("Professional tax for Goa has no date here" in s for s in said)
