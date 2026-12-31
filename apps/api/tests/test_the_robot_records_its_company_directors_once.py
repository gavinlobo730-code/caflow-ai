"""The robot CA records its company's directors before the MCA forms, and records each only once (POST-A-648, 7 December 2026).

That evening the robot stopped at its company's first ADT-1: the product's walk-through of an MCA form refused it, rightly, because
no director was on record to sign it with a DIN. A CA enters the board when the company is taken on, so the robot does too. These
hold:
  * on a company with no director, both of the made-up directors are recorded, by DIN, against the company's MCA record, appointed
    on the day the company was incorporated;
  * a director already held is not sent again (the product refuses a DIN twice for one client, and a night that stopped resumes);
  * the DINs and PANs are well formed, since the product refuses one that is not, and every name says "Demo".
"""
from __future__ import annotations

from domain.validators import validate_din, validate_pan
from scripts.robot_ca import books as B
from scripts.robot_ca import company as co


class _Api:
    def __init__(self, held):
        self.held, self.posts, self.doing = held, [], ""

    def get(self, path, params=None):
        assert params == {"client_id": "c"}
        if path == "/api/mca-workspace/companies":
            return [{"id": "m1", "cin": co.COMPANY_CIN}]
        assert path == "/api/mca-workspace/directors"
        return self.held

    def post(self, path, body=None, key=None):
        self.posts.append((path, body))
        return body


def _books(held):
    b = B.Books.__new__(B.Books)
    b.api, b.said = _Api(held), []
    b.say = b.said.append
    return b


def test_a_company_with_no_director_gets_both_once():
    b = _books([])
    b._board("c")
    assert [p for p, _ in b.api.posts] == ["/api/mca-workspace/directors"] * 2
    bodies = [body for _, body in b.api.posts]
    assert [x["din"] for x in bodies] == [din for _, din, _ in co.DIRECTORS]
    assert all(x["company_id"] == "m1" and x["date_of_appointment"] == co.START.isoformat() and x["client_id"] == "c"
               for x in bodies)
    assert len(b.said) == 2


def test_a_director_already_held_is_not_sent_again():
    b = _books([{"din": co.DIRECTORS[0][1]}])
    b._board("c")
    assert [body["din"] for _, body in b.api.posts] == [co.DIRECTORS[1][1]]
    b = _books([{"din": din} for _, din, _ in co.DIRECTORS])
    b._board("c")
    assert b.api.posts == []


def test_the_board_is_made_up_and_well_formed():
    assert len(co.DIRECTORS) == 2 and co.DIRECTORS[0][0] == co.DIRECTOR.name
    for name, din, pan in co.DIRECTORS:
        assert "Demo" in name and validate_din(din) is None and validate_pan(pan) is None
