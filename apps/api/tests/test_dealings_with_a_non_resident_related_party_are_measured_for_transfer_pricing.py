"""When dealings with a related party reach the transfer-pricing sections (POST-C-204): the Acts' and Rules' own tests, and what the
supplier master and the bills can say about them. A flag on every inter-company loan was removed on 18-10-2026 because it rested on a
fact no loan records; this one rests on a residence the supplier master does record, and leaves the rest to the CA in words."""
from __future__ import annotations

from pathlib import Path

import pytest

import services.related_party_service as service
from domain.related_party import transfer_pricing as tp

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
CRORE = 1_00_00_000_00


def _flat(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def test_the_texts_say_what_the_module_holds():
    act, new = _flat("ita-1961-pages-0301-0400.txt"), _flat("income-tax-act-2025.txt")
    assert 'means a transaction between two or more associated enterprises, either or both of whom are non-residents' in act
    assert "shares carrying not less than twenty-six per cent of the voting power in the other enterprise" in act
    assert "aggregate of such transactions entered into by the assessee in the previous year exceeds a sum of twenty crore rupees" in act
    assert "shares carrying not less than 26% of the voting power" in new and "exceeds a sum of twenty crore rupees" in new
    assert "Every person who has entered into an international transaction or specified domestic transaction" in _flat("ita-1961-pages-0401-0500.txt")
    assert "of international transactions entered into by the assessee does not exceed one crore rupees" in _flat("income-tax-rules-1962-part-2.txt")
    assert ("international transactions entered into by the assessee during the tax year does not exceed one crore rupees"
            in _flat("income-tax-rules-2026-pages-001-100.txt"))


@pytest.mark.parametrize("billed,above", [(CRORE, False), (CRORE + 1, True), (1, False)])
def test_the_documents_are_owed_above_one_crore_and_the_report_at_any_amount(billed, above):
    out = tp.assess("2025-26", [tp.NonResidentDealing("Overseas Holdings", None, billed)])
    assert out["above_documentation_threshold"] is above
    first, second = out["sentences"]
    assert "whatever the amount (section 92E)" in first and "If that party is an associated enterprise (section 92A" in first
    assert ("above" if above else "not above") in second and "rule 10D" in second and "together" in second


def test_the_limit_is_on_the_years_total_and_not_on_each_party():
    half = [tp.NonResidentDealing(n, None, 60_00_000_00) for n in ("A", "B")]
    assert tp.assess("2025-26", half)["above_documentation_threshold"] is True


def test_a_year_under_the_2025_act_names_its_own_sections_and_a_26_per_cent_holding_is_named():
    out = tp.assess("2026-27", [tp.NonResidentDealing("Parent Inc", 26.0, 5_00_000_00), tp.NonResidentDealing("Cousin Ltd", 25.9, 5_00_000_00)])
    said = " ".join(out["sentences"])
    assert "section 162 of the Income-tax Act 2025" in said and "section 172" in said and "section 171 with rule 84" in said and "92" not in said
    assert "Parent Inc: a recorded holding of 26% or more" in said


def test_no_such_bill_is_not_known_and_never_not_owed():
    out = tp.assess("2025-26", [])
    assert out["above_documentation_threshold"] is None and out["sentences"] == []


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def select(self, *a, **k):
        return self

    def eq(self, column, value):
        return _Query([r for r in self.rows if r.get(column, value) == value])

    def in_(self, column, values):
        return _Query([r for r in self.rows if r.get(column) in values])


class _Db:
    def __init__(self, **tables):
        self.tables = tables

    def table(self, name):
        return _Query(self.tables.get(name, []))


def test_the_note_totals_the_years_bills_of_a_supplier_recorded_as_non_resident_only(monkeypatch):
    monkeypatch.setattr(service, "fetch_all", lambda q, **k: q().rows)
    monkeypatch.setattr(service, "privileged_for", lambda db: db)
    monkeypatch.setattr(service, "ist_fy_label", lambda: "2026-27")

    def bill(i, vendor, day, paise, status="received"):
        return {"id": i, "vendor_id": vendor, "bill_date": day, "total_paise": paise, "net_payable_paise": paise, "outstanding_paise": 0, "status": status}
    db = _Db(
        entity_roles=[{"id": "r1", "entity_id": "e1", "role": "Shareholder", "ownership_percent": 40.0},
                      {"id": "r2", "entity_id": "e1", "role": "Director", "ownership_percent": None},
                      {"id": "r3", "entity_id": "e2", "role": "Director", "ownership_percent": None}],
        entities=[{"id": "e1", "full_name": "Overseas Holdings", "pan": "AAACO1234A"}, {"id": "e2", "full_name": "A Resident", "pan": "AAAPR1234B"}],
        vendors=[{"id": "v1", "pan": "AAACO1234A", "residential_status": "non_resident"}, {"id": "v2", "pan": "AAAPR1234B", "residential_status": "resident"}],
        purchase_bills=[bill("b1", "v1", "2026-05-01", 1_20_00_000_00), bill("b2", "v1", "2026-06-01", 50_00_000_00, "draft"),
                        bill("b3", "v1", "2025-12-31", 30_00_000_00), bill("b4", "v2", "2026-05-01", 9_00_00_000_00)])
    this, last = service.as_payload(service.RelatedPartyService(db).disclosure("f", "c"))["transfer_pricing"]
    assert (this["financial_year"], this["non_resident_billed_paise"], this["above_documentation_threshold"]) == ("2026-27", 1_20_00_000_00, True)
    assert (last["financial_year"], last["non_resident_billed_paise"], last["above_documentation_threshold"]) == ("2025-26", 30_00_000_00, False)
    assert this["parties"] == ["Overseas Holdings"] and any("26% or more" in s for s in this["sentences"])
