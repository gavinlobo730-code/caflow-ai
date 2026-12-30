"""One supplier billing several of a firm's clients, laid side by side where they treated it differently (POST-B-183)."""
from __future__ import annotations

import pytest

import services.supplier_treatment_service as service
from domain.practice import supplier_treatment as X
from routers import supplier_treatment as door

G = "27AAPFU0939F1ZV"
A, B, C = "ca", "cb", "cc"
CLIENTS = {A: "Asha Mills", B: "Bala Stores", C: "Chand Foods"}


def _bill(client, paise=100_000_00, tds=0, section=None, rate=0, rcm=False, n=1, gstin=G):
    return {"gstin": gstin, "client_id": client, "tds_section": section, "tds_rate_bps": rate, "withheld": tds > 0, "reverse_charge": rcm, "bills": n, "taxable_paise": paise, "tds_paise": tds,
            "examples": [{"id": f"{client}-{section}-{rate}", "no": f"B/{client}", "date": "2026-05-01"}]}


def _line(client, account="Repairs", hsn="9987", credit=True, gst=18_000_00, paise=100_000_00, stock=False):
    return {"gstin": G, "client_id": client, "hsn": hsn, "booked_to": account, "to_stock": stock, "credit": credit, "bills": 1, "taxable_paise": paise, "gst_paise": gst,
            "examples": [{"id": f"{client}-{account}", "no": f"B/{client}", "date": "2026-05-01"}]}


def _set(client, section=None, name="Volt Services"):
    return {"gstin": G, "client_id": client, "name": name, "tds_applicable": section is not None, "tds_section": section}


def _found(bills, lines=(), suppliers=None):
    return X.differences({"clients": CLIENTS, "suppliers": suppliers or [_set(r["client_id"]) for r in bills], "bills": bills, "lines": list(lines)})


def _kinds(found):
    return [(d["kind"], [(c["client_name"], c["said"]) for c in d["clients"]]) for s in found for d in s["differences"]]


# ── tax withheld ──

def test_withheld_at_one_and_not_set_for_it_at_another():
    assert _kinds(_found([_bill(A, tds=2_000_00, section="194C", rate=200), _bill(B)])) == [
        ("tds", [("Asha Mills", "Rs 2,000 withheld under section 194C at 2%"), ("Bala Stores", "nothing withheld, and the supplier is not set for it")])]


def test_a_limit_not_reached_yet_is_not_a_difference():
    assert _found([_bill(A, tds=2_000_00, section="194C", rate=200), _bill(B, 5_000_00)], suppliers=[_set(A, "194C"), _set(B, " 194c ")]) == []


def test_two_sections_are_a_difference_and_so_are_two_rates_of_one():
    two = _kinds(_found([_bill(A, tds=2_000_00, section="194C", rate=200), _bill(B, tds=10_000_00, section="194J", rate=1000)]))
    assert two[0][1][1] == ("Bala Stores", "Rs 10,000 withheld under section 194J at 10%")
    rates = _kinds(_found([_bill(A, tds=2_000_00, section="194J", rate=200), _bill(B, tds=10_000_00, section="194J", rate=1000)]))
    assert [k for k, _ in rates] == ["tds"] and "at 2%" in rates[0][1][0][1]


def test_a_client_is_compared_on_the_greater_part_of_its_bills_and_every_part_is_shown():
    mixed = [_bill(A, tds=2_000_00, section="194C", rate=200), _bill(A, 1_000_00), _bill(B, tds=4_000_00, section="194C", rate=200)]
    assert _found(mixed) == [], "one small bill of Asha's was not withheld on, and the rest agree"
    got = _kinds(_found([*mixed, _bill(C)]))
    assert got[0][1][0] == ("Asha Mills", "Rs 2,000 withheld under section 194C at 2% on Rs 1,00,000; nothing withheld, and the supplier is not set for it on Rs 1,000")


# ── where it went, the credit and the reverse charge ──

def test_the_same_code_booked_to_two_accounts_and_stock_beside_an_expense():
    bills = [_bill(A), _bill(B)]
    assert _found(bills, [_line(A, "Repairs"), _line(B, " repairs. ")]) == [], "the same name typed twice is one account"
    got = _kinds(_found(bills, [_line(A, "Repairs"), _line(B, "Compressor", stock=True)]))
    assert got == [("account", [("Asha Mills", "Repairs"), ("Bala Stores", "stock (Compressor)")])]


def test_different_goods_are_not_compared_with_each_other():
    assert _found([_bill(A), _bill(B)], [_line(A, "Repairs", hsn="9987"), _line(B, "Rent", hsn="9972")]) == []


def test_credit_taken_here_and_left_there_and_a_line_with_no_gst_says_nothing():
    bills = [_bill(A), _bill(B)]
    got = _kinds(_found(bills, [_line(A), _line(B, credit=False)]))
    assert got == [("credit", [("Asha Mills", "taken as credit"), ("Bala Stores", "marked as no credit")])]
    assert _found(bills, [_line(A), _line(B, credit=False, gst=0)]) == []


def test_reverse_charge_marked_by_one_alone():
    assert [k for k, _ in _kinds(_found([_bill(A, rcm=True), _bill(B)]))] == ["reverse_charge"]


def test_the_supplier_most_is_billed_by_is_first_and_every_name_it_has_is_said():
    other = "29AAACB1234B1ZX"
    found = X.differences({"clients": CLIENTS, "lines": [], "suppliers": [_set(A), _set(B, name="Volt Svcs")],
                           "bills": [_bill(A, rcm=True), _bill(B), _bill(A, 900_000_00, rcm=True, gstin=other), _bill(B, gstin=other)]})
    assert [s["gstin"] for s in found] == [other, G]
    assert (found[1]["supplier"], found[1]["also_called"], found[1]["clients"], found[1]["taxable_paise"]) == ("Volt Services", ["Volt Svcs"], 2, 200_000_00)
    assert found[1]["differences"][0]["clients"][0]["examples"][0]["no"] == "B/ca"


# ── whose clients ──

class _Db:
    def __init__(self):
        self.asked = []

    def rpc(self, name, args):
        self.asked.append((name, args))
        answer = {"clients": {}, "suppliers": [], "bills": [], "lines": []}
        return type("Q", (), {"execute": lambda _s: type("R", (), {"data": answer})()})()


@pytest.mark.parametrize("scope,asked", [(None, None), ({"c2", "c1"}, ["c1", "c2"])])
def test_the_database_is_told_which_clients_the_person_may_see(monkeypatch, scope, asked):
    db = _Db()
    monkeypatch.setattr(service, "privileged_for", lambda _db: db)
    monkeypatch.setattr(door, "_db", lambda: db)
    monkeypatch.setattr(door, "effective_client_ids", lambda _u: scope)
    got = door.list_suppliers_treated_differently("2026-27", current_user={"firm_id": "F1"})["data"]
    assert db.asked == [("supplier_treatment_by_client", {"p_firm": "F1", "p_clients": asked, "p_from": "2026-04-01", "p_to": "2027-03-31"})]
    assert got["suppliers"] == [] and "Different is not wrong" in got["note"]


@pytest.mark.parametrize("scope", [set(), {"c1"}])
def test_somebody_with_no_client_or_one_is_never_answered_for_the_whole_firm(monkeypatch, scope):
    db = _Db()
    monkeypatch.setattr(service, "privileged_for", lambda _db: db)
    got = service.suppliers_treated_differently(db, firm_id="F1", client_ids=scope, financial_year="2026-27")
    assert db.asked == [] and got["too_few_clients"] is True and got["suppliers"] == []


def test_an_answer_that_is_not_one_is_not_read_as_no_differences(monkeypatch):
    db = _Db()
    monkeypatch.setattr(db, "rpc", lambda *_a: type("Q", (), {"execute": lambda _s: type("R", (), {"data": None})()})())
    monkeypatch.setattr(service, "privileged_for", lambda _db: db)
    with pytest.raises(RuntimeError):
        service.suppliers_treated_differently(db, firm_id="F1", client_ids=None, financial_year="2026-27")
