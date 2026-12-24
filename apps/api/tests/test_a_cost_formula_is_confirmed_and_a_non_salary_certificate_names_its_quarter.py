"""Confirming the weighted average needs no date, a non-salary TDS certificate names its quarter, and the robot CA records both
(POST-A-691, the demo company's tidy, 8-12-2026 IST).

WHAT WAS WRONG
  * The demo company's Inventory screen said "Cost formula: Not recorded". The robot's step asked whether the policy READ answered
    at all, and it always does (the weighted average is in force when nothing is recorded), so it never recorded one. Recording it
    by hand was refused too: confirming the weighted average for a client whose stock has moved asked for a date after the last
    movement, although the rule's own comment says such a confirmation "is not a change" and every movement was priced on it.
  * The certificate register could not hold Form 16A as the Rules issue it. Rule 31(3) of the Income-tax Rules 1962 (its table:
    Form 16A, "Quarterly", fifteen days after the statement's due date) and Rule 215(1) of the 2026 Rules (Form 131, the same),
    both read from docs/compliance/sources/income-tax on 8-12-2026, make it one certificate per quarter's statement; the request
    had no quarter, so four certificates of one person and section in a year were four identical rows. And the product told the
    CA "Form 131 is issued QUARTERLY, where Form 16A was annual", which the 1962 Rule's own table contradicts.

WHAT THIS HOLDS
  * a client with nothing recorded confirms the weighted average with no date, and with a date before a movement; a change to
    FIFO behind a movement is still refused;
  * a Form 16A / 131 certificate is refused without a quarter and stored with it; Form 16 / 130, 16B and 16C are refused with one;
  * the robot records the formula when the read says it is not recorded, and not when it is;
  * the robot records one certificate per person and section for each filed 26Q quarter, the quarter's tax summed, the body
    accepted by the route's own model, and records nothing for a quarter already in the register or a statement not filed.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from domain.inventory import costing
from routers import tds_workspace as tw
from services import inventory_costing_policy_service as svc

CLIENT = "client-1"


# ── the cost formula ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_confirming_the_weighted_average_needs_no_date_and_cannot_fall_behind_a_movement():
    assert costing.switch_refusal(current=None, wanted="moving_average", effective_from=None) is None
    assert costing.switch_refusal(current=None, wanted="moving_average", effective_from="2025-10-01",
                                  movement_on_or_after="2025-10-03") is None


def test_a_change_to_fifo_behind_a_movement_is_still_refused():
    r = costing.switch_refusal(current=None, wanted="fifo", effective_from="2025-10-01", movement_on_or_after="2025-10-03")
    assert r and "03 Oct 2025" in r and "nothing is re-costed" in r


def test_the_service_records_the_confirmation_after_stock_has_moved():
    from tests.test_which_cost_formula_prices_an_issue import CLIENT as C, FIRM as F, _DB, _in
    db = _DB()
    _in(db, 5, 500_00, date="2026-04-10")
    out = svc.set_policy(db, firm_id=F, client_id=C, method="moving_average", effective_from="2026-04-01")
    assert out["ok"] is True, out
    assert db.store["clients"][0]["inventory_costing_method"] == "moving_average"


# ── the certificate's quarter ──────────────────────────────────────────────────────────────────────────────────────────────

def _cert(**kw):
    base = dict(client_id=CLIENT, deductee_pan="ABCDE1234F", deductee_name="X", financial_year="2025-26",
                certificate_type="16A", tds_amount_paise=1000, section="194A")
    return tw.CreateCertificateRequest(**{**base, **kw})


def test_a_non_salary_certificate_without_a_quarter_is_refused():
    with pytest.raises(ValidationError, match="each quarter"):
        _cert()
    with pytest.raises(ValidationError, match="each quarter"):
        _cert(certificate_type="131", financial_year="2026-27")


@pytest.mark.parametrize("kind", ["16", "130", "16B", "16C"])
def test_a_certificate_that_is_not_quarterly_refuses_a_quarter(kind):
    with pytest.raises(ValidationError, match="Leave the quarter"):
        _cert(certificate_type=kind, quarter="Q1")
    assert _cert(certificate_type=kind).quarter is None


def test_the_quarter_is_stored_on_the_register_row():
    assert tw._USE_MOCK, "this test runs the route in mock mode"
    out = tw.create_certificate(_cert(quarter="Q3"), current_user={"firm_id": "f1", "role": "Partner", "id": "u"})
    assert out["success"] and out["data"]["quarter"] == "Q3" and out["data"]["certificate_type"] == "16A"
    tw._MOCK_CERTIFICATES.pop(out["data"]["id"], None)


def test_the_note_on_form_131_says_quarterly_as_form_16a_was():
    note = tw._certificate_display("16A", "2026-27")["certificate_note"]
    assert "quarter" in note and "annual" not in note.lower()


# ── the robot ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

class _Api:
    def __init__(self, answers: dict):
        self.answers, self.sent, self.doing = answers, [], ""

    def get(self, path, params=None):
        return self.answers.get(path)

    def put(self, path, body):
        self.sent.append(("PUT", path, body))

    def post(self, path, body=None, **_):
        self.sent.append(("POST", path, body))
        return {"id": "made"}


@pytest.mark.parametrize("recorded,writes", [(False, 1), (True, 0)])
def test_the_robot_records_the_formula_only_when_the_read_says_it_is_not_recorded(recorded, writes):
    from scripts.robot_ca.books import Books
    api = _Api({"/api/inventory/costing-policy": {"method": "moving_average", "is_recorded": recorded}})
    Books(api, say=lambda *_: None)._costing_policy(CLIENT)
    assert len(api.sent) == writes
    if writes:
        assert api.sent[0][2]["method"] == "moving_average"


def _deduction(pan, section, tax, name="Demo Director One", form="26Q"):
    return {"deductee_pan": pan, "deductee_name": name, "section": section, "tds_paise": tax, "return_type": form}


def test_the_robot_records_one_certificate_per_person_and_section_for_each_filed_quarter():
    from scripts.robot_ca.payroll import Payroll
    api = _Api({"/api/tds-workspace/deductions": {"deductions": [
        _deduction("ZZDPD4001G", "194A", 193_972), _deduction("ZZDPD4001G", "194A", 193_973),
        _deduction("ZZDPD4001G", "194C", 5_000), _deduction("ABCDE1234F", "194A", 0),
        _deduction("ABCDE1234F", "192", 9_000, form="24Q")]}})
    p = Payroll(api, say=lambda *_: None)
    p.client = CLIENT
    p.statements = {("26Q", "2025-26", "Q3"): {"status": "filed"}, ("26Q", "2025-26", "Q4"): {"status": "ca_approved"},
                    ("24Q", "2025-26", "Q3"): {"status": "filed"}}
    p.certificates_due()
    bodies = [b for m, path, b in api.sent if path == "/api/tds-workspace/certificates"]
    assert [(b["deductee_pan"], b["section"], b["quarter"], b["tds_amount_paise"]) for b in bodies] == [
        ("ZZDPD4001G", "194A", "Q3", 387_945), ("ZZDPD4001G", "194C", "Q3", 5_000)]
    for b in bodies:
        tw.CreateCertificateRequest.model_validate(b)
    p.certificates_due()
    assert len([1 for _, path, _ in api.sent if path == "/api/tds-workspace/certificates"]) == 2, "a quarter is recorded once"


def test_the_robot_leaves_a_quarter_already_in_the_register():
    from scripts.robot_ca.payroll import Payroll
    api = _Api({"/api/tds-workspace/deductions": {"deductions": [_deduction("ZZDPD4001G", "194A", 1_000)]}})
    p = Payroll(api, say=lambda *_: None)
    p.client = CLIENT
    p.statements = {("26Q", "2025-26", "Q3"): {"status": "filed"}}
    p.certified = {("2025-26", "Q3")}
    p.certificates_due()
    assert api.sent == []
