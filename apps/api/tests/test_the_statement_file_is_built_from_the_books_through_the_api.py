"""The TDS statement file end to end: a bill, the challan that paid its tax, who signs, and the file (POST-B-132).

The writer is held to the published format next door (`test_the_tds_statement_file_follows_the_published_format`). Here the routes are: the file
carries what the books hold, the person responsible is recorded once and asked of nobody again, the last statement's token is read from the client's
own filed returns of the SAME form, and an answer nobody gave is asked for and never assumed.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.tds_statement_file as route
from core.auth import get_current_user
from tests.test_a_deductee_row_names_the_challan_that_paid_it import FIRM, _bill, _setup

ITS_MEMBERS = {"FIRM-A": ["u-int"]}
ITS_CLIENTS = {"FIRM-A": ["CLI"]}
ITS_MEMBERS = {"FIRM-A": ["u-int"]}



AT = "/api/tds/statement-file"
ASK = {"client_id": "CLI", "financial_year": "2025-26", "quarter": "Q1"}
PERSON = {"client_id": "CLI", "name": "Ravi  Kulkarni", "designation": "Partner", "pan": "abcpk1234l", "address": "4 Lake View", "city": "Pune",
          "state": "Maharashtra", "pincode": "411004", "email": "ravi@example.com", "mobile": "+91 98200 22222", "deductor_category": None}
SAID = {"filed_before": False, "deductor_moved": False, "responsible_moved": False}


def _caller(role="Partner"):
    return {"id": "u-int", "firm_id": FIRM, "role": role, "auth_user_id": "auth", "email": "ca@f.test"}


@pytest.fixture
def books(monkeypatch):
    db = _setup(monkeypatch)
    db.rows("clients")[0].update({"client_name": "Apex", "legal_name": "Apex Trading Solutions", "pan": "AAACA1234B", "entity_type": "Private Limited",
                   "address_line1": "12 MG Road", "city": "Mumbai", "state": "Maharashtra", "pincode": "400001", "email": "accounts@example.com",
                   "mobile": "9820011111"})
    db.seed("client_statutory_identity", {"firm_id": FIRM, "client_id": "CLI", "tan": "MUMF12345G"})
    db.rows("vendors")[0]["tds_section"] = "194J(b)"
    bill = _bill(db, "B-APR", 1_00_000_00, "2025-04-15")
    db.seed("tds_challans", {"firm_id": FIRM, "client_id": "CLI", "challan_no": "77", "bsr_code": "0510308", "payment_date": "2025-05-07",
                             "financial_year": "2025-26", "quarter": "Q1", "section": "194J", "tds_paise": bill["tds_paise"], "surcharge_paise": 0,
                             "interest_paise": 0, "penalty_paise": 0, "total_paise": bill["tds_paise"], "minor_head": "200", "status": "deposited"})
    monkeypatch.setattr(route, "_db", lambda: db)
    return db


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(route.router)
    app.dependency_overrides[get_current_user] = _caller
    return TestClient(app)


def test_nothing_recorded_is_asked_for_in_words_and_no_file_is_offered(books, api):
    out = api.post(AT, json=ASK).json()["data"]
    assert out["text"] is None and out["filename"] is None
    said = " ".join(out["stops"])
    assert "person responsible for deducting tax: the statement needs the name" in said and "earlier quarter" in said


def test_the_person_is_recorded_once_and_the_file_carries_the_bill_and_its_challan(books, api):
    assert api.put(f"{AT}/person", json=PERSON).status_code == 200
    shown = api.get(AT, params={**ASK, "return_type": "26Q"}).json()["data"]
    assert shown["person"]["name"] == "Ravi Kulkarni" and shown["person"]["pan"] == "ABCPK1234L" and shown["person"]["mobile"] == "9820022222"
    assert shown["category_from_record"] == "K" and shown["asks_about_addresses"] is True and shown["last_furnished"] is None

    out = api.post(AT, json={**ASK, **SAID}).json()["data"]
    assert out["stops"] == [] and out["filename"] == "26QQ1.txt" and (out["challans"], out["rows"]) == (1, 1)
    batch, challan, payee = [line.split("^") for line in out["text"].splitlines()[1:]]
    assert (batch[12], batch[14], batch[18]) == ("MUMF12345G", "AAACA1234B", "Apex Trading Solutions")
    assert (challan[11], challan[15], challan[17]) == ("00077", "0510308", "07052025")
    assert (payee[12], payee[9], payee[32], payee[21]) == ("Sharma Consulting Pvt Ltd", "AAACS1234C", "4JB", "100000.00")


def test_the_last_statement_of_the_same_form_gives_its_token(books, api):
    api.put(f"{AT}/person", json=PERSON)
    for fy, quarter, prn, status in (("2024-25", "Q3", "111111111111111", "filed"), ("2024-25", "Q4", "222222222222222", "filed"),
                                     ("2025-26", "Q2", "333333333333333", "filed"), ("2023-24", "Q4", "444444444444444", "prepared")):
        books.seed("tds_returns", {"firm_id": FIRM, "client_id": "CLI", "return_type": "26Q", "financial_year": fy, "quarter": quarter, "prn": prn, "status": status})
    assert api.get(AT, params=ASK).json()["data"]["last_furnished"] == {"financial_year": "2024-25", "quarter": "Q4", "token": "222222222222222"}
    batch = api.post(AT, json={**ASK, "deductor_moved": False, "responsible_moved": False}).json()["data"]["text"].splitlines()[1].split("^")
    assert batch[8] == "222222222222222" and batch[51] == "Y"
    # A 26Q is not the statement before the first Form 140.
    assert api.get(AT, params={**ASK, "financial_year": "2026-27"}).json()["data"]["last_furnished"] is None


def test_a_statement_whose_file_is_not_built_is_refused_in_words(books, api):
    r = api.post(AT, json={**ASK, "return_type": "24Q"})
    assert r.status_code == 422 and "old Form 24Q is not built here" in r.json()["detail"]
    assert api.get(AT, params={**ASK, "return_type": "24Q"}).json()["data"]["built"] is False


def test_the_non_residents_statement_asks_what_the_supplier_s_record_does_not_say_keeps_it_there_and_is_built(books, api):
    api.put(f"{AT}/person", json=PERSON)
    ask = {**ASK, "return_type": "27Q", **SAID}
    books.seed("vendors", {"id": "SG1", "firm_id": FIRM, "client_id": "CLI", "name": "Lim Consulting", "pan": "AAAPL1234C", "residential_status": "non_resident",
                           "country_of_residence": "SG", "non_resident_payee_class": "individual_huf", "tds_applicable": True})
    books.seed("purchase_bills", {"id": "NR1", "firm_id": FIRM, "client_id": "CLI", "vendor_id": "SG1", "bill_no": "L-1", "bill_date": "2025-05-20", "status": "received",
                                  "taxable_amount_paise": 10_000_00, "total_paise": 10_000_00, "tds_paise": 1_000_00, "tds_rate_bps": 1000, "tds_section": "195",
                                  "tds_nature_of_income": "royalty", "tds_basis": "treaty", "tds_surcharge_paise": 0, "tds_cess_paise": 0})
    books.seed("tds_challans", {"firm_id": FIRM, "client_id": "CLI", "challan_no": "91", "bsr_code": "0510308", "payment_date": "2025-06-07", "financial_year": "2025-26",
                                "quarter": "Q1", "section": "195", "tds_paise": 1_000_00, "surcharge_paise": 0, "interest_paise": 0, "penalty_paise": 0,
                                "total_paise": 1_000_00, "minor_head": "200", "status": "deposited"})
    first = api.post(AT, json=ask).json()["data"]
    assert first["text"] is None and [(a["vendor_id"], a["asks"]) for a in first["asks"]] == [("SG1", ["opts_out", "grossed_up"])], first["stops"]
    assert api.put(f"{AT}/supplier", json={"client_id": "CLI", "vendor_id": "SG1", "opts_out": False, "grossed_up": True}).status_code == 200
    supplier = next(v for v in books.rows("vendors") if v["id"] == "SG1")
    assert (supplier["tds_opts_out_of_new_regime"], supplier["tds_grossed_up"]) == (False, True) and supplier["tds_statement_status"] is None

    out = api.post(AT, json=ask).json()["data"]
    assert out["stops"] == [] and out["asks"] == [] and out["filename"] == "27QQ1.txt" and out["rows"] == 1
    row = out["text"].splitlines()[3].split("^")
    assert (row[7], row[9], row[26], row[32], row[34], row[35], row[37], row[48]) == ("02", "AAAPL1234C", "Y", "195", "B", "49", "221", "N")


def test_an_answer_is_kept_only_for_a_non_resident_supplier_of_that_client(books, api):
    resident = books.rows("vendors")[0]
    for vendor in (resident["id"], "nobody"):
        r = api.put(f"{AT}/supplier", json={"client_id": "CLI", "vendor_id": vendor, "grossed_up": True})
        assert r.status_code == 404 and "living outside India" in r.json()["detail"]
    assert api.put(f"{AT}/supplier", json={"client_id": "CLI", "vendor_id": "x", "status": 11}).status_code == 422
    api.app.dependency_overrides[get_current_user] = lambda: _caller("Reviewer")
    assert api.put(f"{AT}/supplier", json={"client_id": "CLI", "vendor_id": "x", "grossed_up": True}).status_code == 403


@pytest.mark.parametrize("field, bad, says", [
    ("pan", "123", "PAN"), ("pincode", "0110", "six digits"), ("mobile", "12345", "ten digits"), ("state", "Bavaria", "from the list"),
    ("email", "nobody", "email address"), ("designation", "x" * 21, "at most 20"), ("name", "  ", "Enter the name"), ("deductor_category", "Z", "kind of deductor"),
])
def test_what_the_format_would_refuse_is_refused_at_the_door(books, api, field, bad, says):
    r = api.put(f"{AT}/person", json={**PERSON, field: bad})
    assert r.status_code == 422 and says in str(r.json()["detail"])


def test_a_reviewer_reads_and_does_not_write(books, api):
    api.app.dependency_overrides[get_current_user] = lambda: _caller("Reviewer")
    assert api.put(f"{AT}/person", json=PERSON).status_code == 403 and api.post(AT, json=ASK).status_code == 403


def test_the_salary_statement_also_asks_for_payroll(books, api):
    """As `POST /api/tds/24q/from-books` does: a member who may compute TDS and may not read payroll gets the residents' file and not the salary one."""
    api.app.dependency_overrides[get_current_user] = lambda: _caller("Executive")
    assert api.post(AT, json=ASK).status_code == 200
    refused = api.post(AT, json={**ASK, "financial_year": "2026-27", "quarter": "Q2", "return_type": "24Q"})
    assert refused.status_code == 403 and "permission to view payroll" in refused.json()["detail"]


def test_the_change_is_in_the_audit_log_by_the_names_of_the_boxes_only(books, api, monkeypatch):
    seen = []
    import services.audit_service as audit
    monkeypatch.setattr(audit, "log_event", lambda *a, **k: seen.append((a, k)))
    api.put(f"{AT}/person", json=PERSON)
    api.put(f"{AT}/person", json={**PERSON, "city": "Nashik"})
    api.put(f"{AT}/person", json={**PERSON, "city": "Nashik"})
    assert [a[3] for a, _ in seen] == ["create", "update"]
    assert seen[1][1]["old_data"] == {"changed": ["city"]} and seen[1][1]["actor_id"] == "auth" and "ABCPK1234L" not in str(seen)


def test_the_salary_statement_is_built_from_the_finalised_payroll_and_its_challan(books, api):
    api.put(f"{AT}/person", json=PERSON)
    books.seed("payroll_employees", {"id": "E1", "firm_id": FIRM, "client_id": "CLI", "name": "Meera Test", "pan": "ABCPT1234F"})
    books.seed("payroll_runs", {"id": "R1", "firm_id": FIRM, "client_id": "CLI", "month": "2026-07", "status": "finalized"})
    books.seed("payroll_slips", {"id": "S1", "run_id": "R1", "employee_id": "E1", "gross_paise": 1_00_000_00, "tds_paise": 5_000_00})
    books.seed("tds_challans", {"firm_id": FIRM, "client_id": "CLI", "challan_no": "88", "bsr_code": "0510308", "payment_date": "2026-08-07",
                                "financial_year": "2026-27", "quarter": "Q2", "section": "192", "tds_paise": 5_000_00, "surcharge_paise": 0,
                                "interest_paise": 0, "penalty_paise": 0, "total_paise": 5_000_00, "minor_head": "200", "status": "deposited"})
    ask = {**ASK, "financial_year": "2026-27", "quarter": "Q2", "return_type": "24Q"}
    out = api.post(AT, json={**ask, "filed_before": False}).json()["data"]
    assert out["stops"] == [] and out["filename"] == "138Q2.txt" and out["form"] == "138"
    row = out["text"].splitlines()[3].split("^")
    assert (row[7], row[8], row[14], row[19], row[23], row[28]) == ("ABCPT1234F", "Meera Test", "1002", "100000.00", "5000.00", "07082026")
    refused = api.post(AT, json={**ask, "quarter": "Q4"})
    assert refused.status_code == 422 and "salary details" in refused.json()["detail"]
