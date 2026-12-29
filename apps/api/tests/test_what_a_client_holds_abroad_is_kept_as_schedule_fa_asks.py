"""Schedule FA, the foreign assets of a resident (POST-C-103): the form's own ten tables, held to the Department's schema."""
from __future__ import annotations

import pytest

from domain.income_tax import foreign_assets as fa
from domain.income_tax.itr_schema import load_schema

FY = "2025-26"
BANK = {"CountryCodeExcludingIndia": "65", "Bankname": "DBS Bank", "AddressOfBank": "Marina Bay", "ZipCode": "018982", "ForeignAccountNumber": "0011", "OwnerStatus": "OWNER",
        "AccOpenDate": "2021-06-01", "PeakBalanceDuringYear": 12_34_567_50, "ClosingBalance": 10_00_000_00, "IntrstAccured": 4_321_49}
ACCOUNT = {"NameOfInstitution": "HSBC", "AddressOfInstitution": "Queen's Road", "CountryCodeExcludingIndia": "852", "ZipCode": "999077", "NameMentionedInAccnt": "Acme Ltd",
           "InstitutionAccountNumber": "77", "PeakBalanceOrInvestment": 100, "IncAccuredTaxFlag": "N"}


def worked(*rows, fy=FY):
    return fa.compute([fa.Row(str(i), t, v) for i, (t, v) in enumerate(rows)], fy=fy)


def test_every_box_of_the_returns_ten_tables_is_asked_for_and_no_other():
    definitions = load_schema("ITR-3")["definitions"]
    held = definitions["ScheduleFA"]["properties"]
    assert [t.key for t in fa.TABLES] == list(held) and [t.item for t in fa.TABLES] == ["A1", "A2", "A3", "A4", "B", "C", "D", "E", "F", "G"]
    for t in fa.TABLES:
        spec = definitions[held[t.key]["items"]["$ref"].rsplit("/", 1)[-1]]
        # The country's name is the code's own, so it is not asked for twice.
        assert {f.key for f in fa.fields(t.key)} == set(spec["properties"]) - {"CountryName"}
        assert {f.key for f in fa.fields(t.key) if f.required} == set(spec["required"]) - {"CountryName"}
        assert t.named_by in {f.key for f in fa.fields(t.key)} and (t.since is None or t.since in {f.key for f in fa.fields(t.key)})


def test_a_full_row_is_given_back_in_the_forms_order_and_in_whole_rupees():
    out = worked(("DetailsForiegnBank", BANK))
    assert out["gaps"] == [] and out["rows"] == 1
    boxes = {b["key"]: b["value"] for b in out["tables"][0]["rows"][0]["boxes"]}
    assert (boxes["PeakBalanceDuringYear"], boxes["ClosingBalance"], boxes["IntrstAccured"]) == (12_34_568, 10_00_000, 4_321)
    assert (boxes["CountryCodeExcludingIndia"], boxes["OwnerStatus"], boxes["AccOpenDate"]) == ("65 Singapore", "Owner", "01 Jun 2021")


def test_what_a_row_lacks_is_named_and_the_row_is_kept():
    out = worked(("DetailsForiegnBank", {"Bankname": "DBS Bank"}))
    assert out["rows"] == 1 and "DBS Bank (table A1): still to fill in: country, its address" in out["gaps"][0]


def test_the_income_boxes_are_asked_for_only_where_the_income_is_taxed_in_the_clients_hands():
    assert worked(("DetailsOfAccntsHvngSigningAuth", ACCOUNT))["gaps"] == []
    out = worked(("DetailsOfAccntsHvngSigningAuth", {**ACCOUNT, "IncAccuredTaxFlag": "Y"}))
    assert "income in the account, amount taxed in this return, schedule it is offered in" in out["gaps"][0]


@pytest.mark.parametrize("over,words", [
    ({"CountryCodeExcludingIndia": "91"}, "the return's own list"), ({"OwnerStatus": "Owner"}, "own choices"), ({"AccOpenDate": "01/06/2021"}, "is not a date"),
    ({"ZipCode": "0189829999"}, "10 characters long and the return takes 8"), ({"PeakBalanceDuringYear": "12"}, "is not an amount"), ({"Colour": "red"}, "no box called Colour"),
    ({"AccOpenDate": "2026-01-01"}, "it belongs in next year's"),
])
def test_a_box_the_return_would_refuse_is_refused_in_words(over, words):
    with pytest.raises(fa.WorksheetRefused, match=words):
        worked(("DetailsForiegnBank", {**BANK, **over}))


def test_the_calendar_year_binds_tables_a_to_e_only():
    trust = {"DateHeld": "2026-02-01", "NameOfTrust": "Family Trust"}
    assert worked(("DetailsOfTrustOutIndiaTrustee", trust))["rows"] == 1
    assert "31 Dec 2025" in worked(("DetailsForiegnBank", BANK))["caveats"][0]
    assert "31 Dec 2024" in worked(("DetailsForiegnBank", BANK), fy="2024-25")["caveats"][0]


def test_an_investment_cannot_be_below_nil_and_an_overdrawn_balance_can():
    with pytest.raises(fa.WorksheetRefused, match="cannot be below nil"):
        worked(("DetailsOthAssets", {"NatureOfAsset": "Gold", "TotalInvestment": -1_00}))
    assert worked(("DetailsForiegnBank", {**BANK, "ClosingBalance": -50_00}))["tables"][0]["rows"][0]["boxes"][8]["value"] == -50


def test_a_later_year_says_its_return_is_not_published():
    said = " ".join(worked(("DetailsForiegnBank", BANK), fy="2026-27")["caveats"])
    assert "not published yet" in said and "section 139(1)" in said
    assert "not published" not in " ".join(worked(("DetailsForiegnBank", BANK))["caveats"]) and worked()["caveats"] == []


# ── Through the door ────────────────────────────────────────────

CALLER = {"id": "u1", "firm_id": "f1", "role": "Partner", "auth_user_id": "a1", "email": "p@x.in"}


@pytest.fixture(autouse=True)
def _clean():
    from services import income_tax_worksheet_service as svc
    svc._reset_mock_state()
    yield
    svc._reset_mock_state()


def _put(monkeypatch, kind, payload, fy=FY):
    from routers import income_tax_worksheets as wsr
    kept = []
    monkeypatch.setattr(wsr, "log_event", lambda *a, **k: kept.append(k["new_data"]))
    monkeypatch.setattr(wsr, "assert_client_access", lambda *a, **k: None)
    out = wsr.save_worksheet(kind, wsr.SaveWorksheetRequest(client_id="c1", financial_year=fy, payload=payload), CALLER)["data"]
    return out, kept[0], wsr.read_worksheet(kind, "c1", fy, True, CALLER)["data"]


def test_the_register_is_kept_and_read_back_and_no_account_number_reaches_the_edit_log(monkeypatch):
    saved, logged, read = _put(monkeypatch, "foreign_assets", {"rows": [{"key": "r1", "table": "DetailsForiegnBank", "values": BANK}]})
    assert saved["result"] == read["result"] and read["payload"]["rows"][0]["values"]["ForeignAccountNumber"] == "0011"
    assert logged["payload"]["rows"][0]["values"]["ForeignAccountNumber"] == "[redacted]" and logged["payload"]["rows"][0]["values"]["Bankname"] == "DBS Bank"
    assert [t["item"] for t in read["choices"]["tables"]][:2] == ["A1", "A2"] and len(read["choices"]["countries"]) == 249


def test_the_credit_is_kept_and_read_back_for_the_year_asked(monkeypatch):
    payload = {"countries": [{"code": "65", "relief": "treaty", "tax_id": "S1"}], "year": {"total_income_paise": 20_00_000_00, "tax_paise": 3_00_000_00, "minimum_tax_payable": None},
               "incomes": [{"key": "a", "country": "65", "head": "other_sources", "description": "Interest", "income_paise": 1_00_000_00, "currency": "SGD", "foreign_tax": "200",
                            "paid_on": "2025-11-14", "rate": "66.50"}]}
    saved, logged, read = _put(monkeypatch, "foreign_tax_credit", payload)
    assert saved["result"]["credit_paise"] == read["result"]["credit_paise"] == 13_300_00 and logged["payload"]["countries"][0]["tax_id"] == "[redacted]"
    assert [h["key"] for h in read["choices"]["heads"]] == ["salary", "house_property", "business", "capital_gains", "other_sources"]
    later, _, _ = _put(monkeypatch, "foreign_tax_credit", payload, fy="2026-27")
    assert later["result"]["statement"]["form"] == "Form 44"


def test_a_later_year_names_the_later_acts_section_on_the_way_out(monkeypatch):
    saved, _, _ = _put(monkeypatch, "foreign_assets", {"rows": [{"key": "r1", "table": "DetailsForiegnBank", "values": BANK}]}, fy="2026-27")
    assert "section 263(1)" in " ".join(saved["result"]["caveats"])


def test_a_refusal_reaches_the_screen_as_its_own_sentence(monkeypatch):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        _put(monkeypatch, "foreign_assets", {"rows": [{"key": "r1", "table": "DetailsForiegnBank", "values": {**BANK, "OwnerStatus": "x"}}]})
    assert e.value.status_code == 422 and str(e.value.detail).startswith("DBS Bank: held as must be one of")
