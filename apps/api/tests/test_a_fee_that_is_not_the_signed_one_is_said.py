"""A fee names the signed letter it came from, and a fee that has come to differ from it is SAID (POST-B-332).

The owner's decision of 1-12-2026: each billing engagement links to the signed engagement letter it came from, a later edit that makes the fee
differ from the signed amount is flagged, and nothing changes automatically. The practice bills from billing schedules now, so a schedule names its
letter too. There is no tolerance, and the letter's fee field carries no period, so the sentence states both figures and judges neither.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from domain.practice.letter_fee import difference
from routers.billing import BillingScheduleUpdateIn
from services import billing_service, engagement_letter_link_service as link, named_row_ownership

LETTER = {"id": "L1", "engagement_number": "EL-2026-0004", "title": "Audit and GST", "fee_amount_paise": 25_000_00}
FIRM, CLIENT = "firm-1", "c1"


def test_the_sentence_gives_both_figures_and_how_often():
    assert difference(LETTER, 30_000_00, "monthly") == (
        "EL-2026-0004, as signed, says ₹25,000.00. This charges ₹30,000.00 every month. "
        "Nothing is changed for you: correct whichever one is wrong.")
    assert "This charges ₹30,000.00. Nothing" in difference(LETTER, 30_000_00, "Fortnightly")


@pytest.mark.parametrize("letter, amount", [
    (LETTER, 25_000_00), (None, 30_000_00), ({**LETTER, "fee_amount_paise": 0}, 30_000_00), ({**LETTER, "fee_amount_paise": None}, 1), (LETTER, None)],
    ids=["the signed fee", "no letter", "a letter with no fee", "a letter whose fee is unknown", "no fee here"])
def test_nothing_is_said_where_there_is_nothing_to_compare(letter, amount):
    assert difference(letter, amount, "monthly") is None


def test_a_difference_of_one_paisa_is_a_difference():
    assert difference(LETTER, 25_000_01, "monthly") is not None


class _Q:
    def __init__(self, rows, log):
        self.rows, self.log, self.where, self.payload, self.op = rows, log, [], None, "select"

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.where.append((col, val))
        return self

    def in_(self, col, vals):
        self.where.append((col, set(vals)))
        return self

    def order(self, *_a, **_k):
        return self

    limit = gt = order

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def execute(self):
        if self.op == "insert":
            self.log.append(("insert", self.payload))
            return type("R", (), {"data": [{"id": "new", **self.payload}]})()
        found = [r for r in self.rows if all(r.get(c) in v if isinstance(v, set) else r.get(c) == v for c, v in self.where)]
        if self.op == "update":
            self.log.append(("update", self.payload))
            found = [{**r, **self.payload} for r in found]
        return type("R", (), {"data": found})()


class _Db:
    def __init__(self, **tables):
        self.tables, self.log = tables, []

    def table(self, name):
        return _Q(self.tables.get(name, []), self.log)


def _letters(*rows):
    return [{"firm_id": FIRM, "client_id": CLIENT, "is_deleted": False, "status": "Signed", **LETTER, **r} for r in rows]


def test_every_row_is_served_with_its_letter_and_none_is_changed(monkeypatch):
    db = _Db(engagements=_letters({}))
    for name in ("service_db", "service_db_or_none"):
        monkeypatch.setattr(link.db_provider, name, lambda: db)
    rows = [{"id": "s1", "engagement_letter_id": "L1", "amount_paise": 30_000_00, "cadence": "monthly"},
            {"id": "s2", "engagement_letter_id": "L1", "amount_paise": 25_000_00, "cadence": "monthly"},
            {"id": "s3", "engagement_letter_id": None, "amount_paise": 1, "cadence": "monthly"},
            {"id": "s4", "engagement_letter_id": "L9", "amount_paise": 1, "cadence": "monthly"}]
    served = link.with_letters(FIRM, rows, "amount_paise", "cadence")
    assert [bool((r["letter"] or {}).get("difference")) for r in served] == [True, False, False, False]
    assert [(r["letter"] or {}).get("number") for r in served] == ["EL-2026-0004", "EL-2026-0004", None, None]
    assert all("letter" not in r for r in rows)


@pytest.mark.parametrize("letter, status", [
    ({}, None), ({"client_id": "c2"}, 404), ({"firm_id": "firm-2"}, 404), ({"is_deleted": True}, 404), ({"status": "Sent"}, 422)],
    ids=["the client's signed letter", "another client's", "another firm's", "a deleted one", "one not signed yet"])
def test_a_schedule_names_a_signed_letter_of_its_own_client(letter, status):
    db = _Db(engagements=_letters(letter))
    if status is None:
        named_row_ownership.signed_letter_is_the_clients(db, FIRM, CLIENT, "L1")
        return
    with pytest.raises(HTTPException) as refused:
        named_row_ownership.signed_letter_is_the_clients(db, FIRM, CLIENT, "L1")
    assert refused.value.status_code == status
    assert refused.value.detail == ("That engagement letter was not found." if status == 404 else named_row_ownership.LETTER_NOT_SIGNED)


def test_an_edit_can_name_a_letter_take_it_off_and_leave_it_alone():
    db = _Db(engagements=_letters({}), billing_schedules=[{"id": "s1", "firm_id": FIRM, "client_id": CLIENT, "engagement_letter_id": "L1"}])

    def _edit(**body):
        db.log.clear()
        billing_service.update_schedule(FIRM, "s1", BillingScheduleUpdateIn(**body).model_dump(exclude_unset=True), db=db, client_id=CLIENT)
        return db.log[-1][1]
    assert _edit(engagement_letter_id="L1")["engagement_letter_id"] == "L1"
    assert _edit(engagement_letter_id=None)["engagement_letter_id"] is None
    assert "engagement_letter_id" not in _edit(amount_paise=30_000_00)


def test_an_edit_cannot_name_another_clients_letter():
    db = _Db(engagements=_letters({"client_id": "c2"}), billing_schedules=[{"id": "s1", "firm_id": FIRM, "client_id": CLIENT}])
    with pytest.raises(HTTPException) as refused:
        billing_service.update_schedule(FIRM, "s1", {"engagement_letter_id": "L1"}, db=db, client_id=CLIENT)
    assert refused.value.status_code == 404 and db.log == []
