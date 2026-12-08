"""The salary TDS certificate as TRACES issued it, uploaded by the firm and shown to its employee (POST-B-147, migration 801).

THE RULES UNDER TEST
    * A file whose name carries exactly one PAN, carried by exactly one of the client's employees, is matched to them; any other
      file is kept, listed as not matched with the reason, and never dropped. A file that is not a PDF is refused on its own.
    * The form is the year's: Form 16 under the 1961 Act, Form 130 under the 2025 Act.
    * Every upload is held: the employee sees nothing until a member who may release payroll shows it, and only a matched one.
    * Showing a corrected certificate withdraws the one shown before for that employee and year.
    * A held one can be assigned to an employee of its own client only, and deleted with its file; a shown one is withdrawn, never
      deleted.
    * The employee's portal lists only their own shown certificates and opens only those: a colleague's, a held one and a made-up
      id are the same 404. The PDF is the file that was uploaded, and nothing is cached on the way.
    * The list and every link opened are recorded as a read of a person's payroll record; the audit log never carries the PAN.
    * Upload, assign and delete need `payroll` `write`; show and withdraw need `payroll` `finalize` (a Partner's to start with).
"""
from __future__ import annotations

import inspect
import io

import pytest
from fastapi import HTTPException, UploadFile

import routers.portal_employee as P
import routers.salary_tds_certificates as C
from core.permissions import can_user
from services import personal_data_access

FIRM = "00000000-0000-4000-8000-0000000014f1"
CLIENT, OTHER_CLIENT = "00000000-0000-4000-8000-0000000014c1", "00000000-0000-4000-8000-0000000014c2"
PARTNER = {"id": "00000000-0000-4000-8000-0000000014a1", "auth_user_id": "auth-p", "firm_id": FIRM, "role": "Partner",
           "email": "p@f16.in"}
MANAGER = {**PARTNER, "id": "00000000-0000-4000-8000-0000000014a2", "role": "Manager"}
ASHA, RAVI, NEEL = ("00000000-0000-4000-8000-0000000014e1", "00000000-0000-4000-8000-0000000014e2",
                    "00000000-0000-4000-8000-0000000014e3")
PDF = b"%PDF-1.4\n% a certificate\n%%EOF\n"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    C._MOCK.clear()
    C._MOCK_FILES.clear()
    C._MOCK_EMPLOYEES.clear()
    C._MOCK_EMPLOYEES[(FIRM, CLIENT)] = [
        {"id": ASHA, "name": "Asha Rao", "pan": "ABCDE1234F", "portal_enabled": True},
        {"id": RAVI, "name": "Ravi Iyer", "pan": "pqrst5678k", "portal_enabled": False},
    ]
    C._MOCK_EMPLOYEES[(FIRM, OTHER_CLIENT)] = [{"id": NEEL, "name": "Neel", "pan": "ZZZZZ9999Z", "portal_enabled": True}]
    personal_data_access._MOCK.clear()
    events = []
    monkeypatch.setattr(C, "log_event", lambda *a, **k: events.append((a, k)))
    monkeypatch.setattr(C, "assert_client_access", lambda user, cid, **k: events.append((("scope", cid), {})))
    yield events
    C._MOCK.clear()
    C._MOCK_FILES.clear()
    personal_data_access._MOCK.clear()


def _file(name: str, content: bytes = PDF) -> UploadFile:
    return UploadFile(filename=name, file=io.BytesIO(content))


def _upload(*names: str, fy: str = "2025-26", client: str = CLIENT, user: dict = PARTNER) -> dict:
    return C.upload_certificates(client_id=client, financial_year=fy, files=[_file(n) for n in names], current_user=user)["data"]


def _employee(eid: str, client: str = CLIENT) -> dict:
    return {"firm_id": FIRM, "client_id": client, "employee_id": eid, "auth_user_id": f"auth-{eid[-2:]}"}


def test_the_pan_in_a_files_name_finds_its_employee_and_anything_else_is_kept_and_listed():
    out = _upload("ABCDE1234F_2025-26.pdf", "Form16 PQRST5678K.pdf", "no-pan.pdf", "AAAAA0000A_2025-26.pdf",
                  "ABCDE1234F and PQRST5678K.pdf")
    by_name = {r["file_name"]: r for r in out["rows"]}
    assert out["kept"] == 5 and out["matched"] == 2 and out["not_matched"] == 3 and out["refused"] == []
    assert by_name["ABCDE1234F_2025-26.pdf"]["employee_id"] == ASHA and by_name["ABCDE1234F_2025-26.pdf"]["employee_name"] == "Asha Rao"
    assert by_name["Form16 PQRST5678K.pdf"]["employee_id"] == RAVI, "a PAN stored in lower case still matches"
    assert by_name["no-pan.pdf"]["why_not_matched"] == "The file's name carries no single PAN."
    assert "No employee" in by_name["AAAAA0000A_2025-26.pdf"]["why_not_matched"]
    assert by_name["ABCDE1234F and PQRST5678K.pdf"]["why_not_matched"] == "The file's name carries no single PAN."
    assert all(r["status"] == "held" for r in out["rows"]) and len(C._MOCK_FILES) == 5


def test_two_employees_carrying_one_pan_match_neither():
    C._MOCK_EMPLOYEES[(FIRM, CLIENT)].append({"id": NEEL, "name": "Rehired", "pan": "ABCDE1234F", "portal_enabled": False})
    row = _upload("ABCDE1234F.pdf")["rows"][0]
    assert row["employee_id"] is None and "More than one employee" in row["why_not_matched"]


def test_a_file_that_is_not_a_pdf_is_refused_on_its_own_and_the_others_are_kept():
    out = C.upload_certificates(client_id=CLIENT, financial_year="2025-26",
                                files=[_file("ABCDE1234F.pdf"), _file("PQRST5678K.pdf", b"not a pdf at all"),
                                       _file("PQRST5678K.docx", b"PK\x03\x04")], current_user=PARTNER)["data"]
    assert out["kept"] == 1 and [r["file_name"] for r in out["refused"]] == ["PQRST5678K.pdf", "PQRST5678K.docx"]
    assert all(r["reason"] for r in out["refused"])


def test_the_form_is_the_years_sixteen_under_the_1961_act_and_one_thirty_under_the_2025_act():
    assert _upload("ABCDE1234F.pdf", fy="2025-26")["rows"][0]["form"] == "16"
    assert _upload("ABCDE1234F.pdf", fy="2026-27")["rows"][0]["form"] == "130"


def test_too_many_files_or_none_is_refused_in_words():
    with pytest.raises(HTTPException) as e:
        C.upload_certificates(client_id=CLIENT, financial_year="2025-26", files=[], current_user=PARTNER)
    assert e.value.status_code == 422
    with pytest.raises(HTTPException) as e:
        _upload(*[f"x{i}.pdf" for i in range(C.MAX_FILES + 1)])
    assert e.value.status_code == 422 and str(C.MAX_FILES) in e.value.detail


def test_nothing_is_shown_until_a_member_shows_it_and_only_a_matched_one():
    out = _upload("ABCDE1234F.pdf", "nobody.pdf")
    matched, unmatched = out["rows"][0]["id"], out["rows"][1]["id"]
    assert C.shown_to_employee(_employee(ASHA)) == [], "an upload alone shows the employee nothing"
    done = C.show_certificates(C.ShowIn(certificate_ids=[matched, unmatched, "made-up"]), current_user=PARTNER)["data"]
    assert done["shown"] == [matched]
    reasons = {n["id"]: n["reason"] for n in done["not_shown"]}
    assert "assign it first" in reasons[unmatched] and reasons["made-up"] == C.NOT_FOUND
    assert [r["id"] for r in C.shown_to_employee(_employee(ASHA))] == [matched]


def test_showing_a_corrected_certificate_withdraws_the_one_shown_before():
    first = _upload("ABCDE1234F.pdf")["rows"][0]["id"]
    C.show_certificates(C.ShowIn(certificate_ids=[first]), current_user=PARTNER)
    corrected = _upload("ABCDE1234F revised.pdf")["rows"][0]["id"]
    C.show_certificates(C.ShowIn(certificate_ids=[corrected]), current_user=PARTNER)
    states = {r["id"]: r["status"] for r in C._MOCK}
    assert states == {first: "withdrawn", corrected: "shown"}
    assert [r["id"] for r in C.shown_to_employee(_employee(ASHA))] == [corrected]


def test_a_held_one_is_assigned_only_to_an_employee_of_its_own_client_and_then_can_be_shown():
    cid = _upload("scan.pdf")["rows"][0]["id"]
    with pytest.raises(HTTPException) as e:
        C.assign_certificate(cid, C.AssignIn(employee_id=NEEL), current_user=PARTNER)
    assert e.value.status_code == 422
    assert C.assign_certificate(cid, C.AssignIn(employee_id=RAVI), current_user=PARTNER)["data"]["employee_name"] == "Ravi Iyer"
    assert C.show_certificates(C.ShowIn(certificate_ids=[cid]), current_user=PARTNER)["data"]["shown"] == [cid]
    with pytest.raises(HTTPException) as e:
        C.assign_certificate(cid, C.AssignIn(employee_id=ASHA), current_user=PARTNER)
    assert e.value.status_code == 409, "a shown certificate is not re-pointed at somebody else"


def test_a_held_one_is_deleted_with_its_file_and_a_shown_one_is_withdrawn_never_deleted():
    held, shown = (r["id"] for r in _upload("PQRST5678K.pdf", "ABCDE1234F.pdf")["rows"])
    C.delete_certificate(held, current_user=PARTNER)
    assert all(r["id"] != held for r in C._MOCK) and len(C._MOCK_FILES) == 1
    C.show_certificates(C.ShowIn(certificate_ids=[shown]), current_user=PARTNER)
    with pytest.raises(HTTPException) as e:
        C.delete_certificate(shown, current_user=PARTNER)
    assert e.value.status_code == 409
    assert C.withdraw_certificate(shown, current_user=PARTNER)["data"]["status"] == "withdrawn"
    assert C.shown_to_employee(_employee(ASHA)) == [] and len(C._MOCK_FILES) == 1, "a withdrawn certificate keeps its file"


def test_the_portal_lists_and_opens_only_the_callers_own_shown_certificates():
    mine, ravis, held = (r["id"] for r in _upload("ABCDE1234F.pdf", "PQRST5678K.pdf", "ABCDE1234F again.pdf")["rows"])
    C.show_certificates(C.ShowIn(certificate_ids=[mine, ravis]), current_user=PARTNER)
    listed = P.employee_tax_certificates(employee=_employee(ASHA))["data"]["rows"]
    assert [r["id"] for r in listed] == [mine] and "storage_path" not in listed[0]
    pdf = P.employee_tax_certificate_pdf(mine, employee=_employee(ASHA))
    assert pdf.body == PDF and pdf.headers["cache-control"] == "private, no-store"
    for other in (ravis, held, "made-up"):
        with pytest.raises(HTTPException) as e:
            P.employee_tax_certificate_pdf(other, employee=_employee(ASHA))
        assert e.value.status_code == 404 and e.value.detail == P._NO_CERTIFICATE, other
    assert P.employee_tax_certificates(employee=_employee(ASHA, OTHER_CLIENT))["data"]["rows"] == []


def test_the_portals_certificate_routes_take_no_person_and_no_client():
    for fn in (P.employee_tax_certificates, P.employee_tax_certificate_pdf):
        params = set(inspect.signature(fn).parameters)
        assert not params & {"employee_id", "client_id", "firm_id"}, fn.__name__


def test_the_list_and_every_link_are_recorded_and_the_audit_log_never_carries_the_pan(_fresh):
    cid = _upload("ABCDE1234F.pdf")["rows"][0]["id"]
    C.list_certificates(client_id=CLIENT, financial_year=None, limit=50, offset=0, current_user=PARTNER)
    C.certificate_download_url(cid, current_user=PARTNER)
    kinds = [(r["kind"], r["route"], r["client_id"]) for r in personal_data_access._MOCK]
    assert kinds == [("payroll", "/api/payroll/tax-certificates", CLIENT),
                     ("payroll", "/api/payroll/tax-certificates/{certificate_id}/download-url", CLIENT)]
    audits = repr([e for e in _fresh if e[0] and e[0][0] == FIRM])
    assert "upload" in audits and "ABCDE1234F" not in audits and "Asha" not in audits


def test_an_empty_list_records_nothing_because_nothing_was_read():
    C.list_certificates(client_id=CLIENT, financial_year="2025-26", limit=50, offset=0, current_user=PARTNER)
    assert personal_data_access._MOCK == []


def test_each_route_asks_its_pair_and_show_is_the_pair_that_releases_payroll():
    pairs = {C.list_certificates: 'rbac("payroll", "read")', C.certificate_download_url: 'rbac("payroll", "read")',
             C.upload_certificates: 'rbac("payroll", "write")', C.assign_certificate: 'rbac("payroll", "write")',
             C.delete_certificate: 'rbac("payroll", "write")', C.show_certificates: 'rbac("payroll", "finalize")',
             C.withdraw_certificate: 'rbac("payroll", "finalize")'}
    for fn, pair in pairs.items():
        assert pair in inspect.getsource(fn), fn.__name__
    assert can_user(PARTNER, "payroll", "finalize") and not can_user(MANAGER, "payroll", "finalize")
    assert can_user(MANAGER, "payroll", "write")


def test_every_route_with_a_certificate_asks_its_clients_assignment(_fresh):
    cid = _upload("ABCDE1234F.pdf")["rows"][0]["id"]
    _fresh.clear()
    C.certificate_download_url(cid, current_user=PARTNER)
    C.show_certificates(C.ShowIn(certificate_ids=[cid]), current_user=PARTNER)
    C.withdraw_certificate(cid, current_user=PARTNER)
    assert [e for e in _fresh if e[0] == ("scope", CLIENT)] and len([e for e in _fresh if e[0] == ("scope", CLIENT)]) == 3


def test_another_firms_certificate_is_not_found():
    cid = _upload("ABCDE1234F.pdf")["rows"][0]["id"]
    stranger = {**PARTNER, "firm_id": "00000000-0000-4000-8000-0000000014f2"}
    for call in (lambda: C.certificate_download_url(cid, current_user=stranger),
                 lambda: C.delete_certificate(cid, current_user=stranger),
                 lambda: C.assign_certificate(cid, C.AssignIn(employee_id=None), current_user=stranger)):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 404 and e.value.detail == C.NOT_FOUND


def test_the_pan_reader_takes_one_pan_shaped_word_and_nothing_else():
    assert C.pan_in_name("ABCDE1234F_2025-26.pdf") == "ABCDE1234F"
    assert C.pan_in_name("abcde1234f.pdf") == "ABCDE1234F"
    assert C.pan_in_name("XABCDE1234F.pdf") is None, "a PAN inside a longer word is not a PAN"
    assert C.pan_in_name("ABCDE1234F ABCDE1234F.pdf") == "ABCDE1234F", "the same PAN twice is one PAN"
    assert C.pan_in_name("Form16.pdf") is None


# ── the TDS certificate register is marked issued when a certificate is shown (POST-A-623) ─────────────────────────────────

def _register(monkeypatch, *rows):
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    for r in rows:
        db.seed("tds_certificates", {"firm_id": FIRM, "client_id": CLIENT, "certificate_type": "16", "financial_year": "2025-26",
                                     "deductee_pan": "ABCDE1234F", "status": "pending", "issued_at": None, **r})
    monkeypatch.setattr(C, "_register_db", lambda: db)
    return db


def test_showing_a_form_16_marks_its_register_row_issued_and_only_that_row(monkeypatch):
    db = _register(monkeypatch, {"id": "mine"}, {"id": "other-year", "financial_year": "2024-25"},
                   {"id": "someone-else", "deductee_pan": "ZZZZZ9999Z"}, {"id": "downloaded", "status": "downloaded",
                                                                           "financial_year": "2023-24"})
    cid = _upload("ABCDE1234F.pdf")["rows"][0]["id"]
    done = C.show_certificates(C.ShowIn(certificate_ids=[cid]), current_user=PARTNER)["data"]
    assert done["register"] == [{"id": cid, "register": "marked", "why": None}]
    rows = {r["id"]: r for r in db.rows("tds_certificates")}
    assert rows["mine"]["status"] == "issued" and rows["mine"]["issued_at"]
    assert [rows[k]["status"] for k in ("other-year", "someone-else", "downloaded")] == ["pending", "pending", "downloaded"]


def test_a_certificate_with_no_register_row_is_shown_and_says_so(monkeypatch):
    _register(monkeypatch)
    cid = _upload("ABCDE1234F.pdf")["rows"][0]["id"]
    done = C.show_certificates(C.ShowIn(certificate_ids=[cid]), current_user=PARTNER)["data"]
    assert done["shown"] == [cid] and done["register"][0]["register"] == "not_marked"
    assert "No pending row" in done["register"][0]["why"]


def test_a_year_under_the_2025_act_marks_its_register_row_too(monkeypatch):
    """Form 130's register row is stored under the key "16" like Form 16's, so showing it marks it issued (POST-A-623)."""
    db = _register(monkeypatch, {"id": "mine", "financial_year": "2026-27"})
    cid = _upload("ABCDE1234F.pdf", fy="2026-27")["rows"][0]["id"]
    done = C.show_certificates(C.ShowIn(certificate_ids=[cid]), current_user=PARTNER)["data"]
    assert done["shown"] == [cid] and done["register"][0]["register"] == "marked"
    assert db.rows("tds_certificates")[0]["status"] == "issued"
