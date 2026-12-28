"""An accepted proposal leads to its engagement letter and, once that is signed, to its billing (POST-A-201, second slice).

WHAT WAS MISSING
    A client could accept a proposal and nothing followed. The proposal had one figure and no word of how often it is charged, the letter was typed again, and the
    billing was set up by hand from memory of what had been agreed.

WHAT IS HELD
    * a proposal offers up to six prices, each with how often it is charged; the client accepts one of them, and what was accepted is kept as it stood;
    * acceptance drafts ONE letter, with the fee accepted, who accepted it and the words of what was agreed, and tells the firm; text a person typed is text in it;
    * nothing is recorded or billed until the letter is signed and names a client; then the engagement and the schedule are made once, on the terms a Partner set;
    * the terms are a Partner's: a member who may write a client and not the practice's billing cannot set them;
    * a link is mailed only where the practice's own mail is switched on, and the answer says which.
"""
from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import routers.engagement_letters as el
import routers.lifecycle as lc
from core import db_provider
from domain.practice import proposal_terms as terms
from services import billing_service, email_service, practice_mail_service
from services import proposal_follow_on_service as follow

PARTNER = {"auth_user_id": "a-partner", "id": "u-partner", "firm_id": "firm-1", "email": "p@test.example", "role": "Partner"}
MANAGER = {**PARTNER, "auth_user_id": "a-manager", "id": "u-manager", "role": "Manager"}
OPTIONS = [{"name": "Returns only", "fee_paise": 300000, "how_often": "monthly"},
           {"name": "Returns and books", "detail": "Books kept <every> month.", "fee_paise": 800000, "how_often": "monthly"}]


# ---- what a proposal offers ------------------------------------------------------------------------------------------------------------------

def test_one_fee_is_one_offer_and_several_must_be_chosen_between():
    single = {"title": "Audit", "fee_paise": 1500000, "how_often": "annual", "options": []}
    assert terms.chosen(single, None) == {"id": "1", "name": "Audit", "detail": None, "fee_paise": 1500000, "how_often": "annual"}
    several = {"title": "GST", "options": [{"id": str(n), **o} for n, o in enumerate(OPTIONS, 1)]}
    assert terms.chosen(several, "2")["fee_paise"] == 800000
    with pytest.raises(terms.NotOffered, match="Choose one"):
        terms.chosen(several, None)
    with pytest.raises(terms.NotOffered, match="not one of the options"):
        terms.chosen(several, "3")


@pytest.mark.parametrize("how_often, words, billed", [
    ("monthly", "₹5,000.00 every month", {"arrangement": "retainer", "cadence": "monthly", "amount_paise": 500000}),
    ("one_time", "₹5,000.00 once", {"arrangement": "one_time", "cadence": "one_time", "amount_paise": 500000}),
    (None, "₹5,000.00", None),
])
def test_how_often_is_said_after_the_fee_and_billed_as_it_is_said(how_often, words, billed):
    assert terms.fee_words(500000, how_often) == words
    assert terms.billing_terms({"fee_paise": 500000, "how_often": how_often}) == billed


def test_the_letter_says_what_was_agreed_and_typed_text_is_text_in_it():
    proposal = {"proposal_no": "PROP-2026-0004", "title": "GST <b>", "scope_of_work": "Line one\n\nLine <two>", "accepted_by_name": "Meera & Co",
                "options": [{"id": "1", **OPTIONS[0]}, {"id": "2", **OPTIONS[1]}]}
    text = terms.letter_body(proposal, terms.chosen(proposal, "2"), None, "28 Dec 2026")
    assert "PROP-2026-0004 was accepted by Meera &amp; Co on 28 Dec 2026: Returns and books. The fee is ₹8,000.00 every month." in text
    assert "GST &lt;b&gt;" in text and "Books kept &lt;every&gt; month." in text and "<p>Line &lt;two&gt;</p>" in text and "{{client_name}}" in text
    assert terms.GST_IS_ADDED in text
    assert terms.letter_body(proposal, terms.chosen(proposal, "1"), "<p>Our template</p>", "x").startswith("<p>Our template</p><h3>What was agreed</h3>")


# ---- the client accepts one of the prices, and a letter is drafted ----------------------------------------------------------------------

@pytest.fixture
def app(monkeypatch):
    from core.auth import get_current_user
    from main import app as api
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.test")
    monkeypatch.setattr(lc, "_db", lambda: None)
    monkeypatch.setattr(el, "_db", lambda: None)
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: None)
    told: list = []
    from repositories.notifications_repository import notifications_repo
    monkeypatch.setattr(notifications_repo, "create", lambda row, db=None: told.append(row))
    monkeypatch.setattr(follow, "_who_to_tell", lambda _f, _p: [{"id": "u-partner"}])
    kept = (list(lc._MOCK_PROPOSALS), list(el._MOCK_ENGAGEMENTS))
    lc._MOCK_PROPOSALS.clear(); el._MOCK_ENGAGEMENTS.clear()     # noqa: E702
    who = {"user": PARTNER}
    api.dependency_overrides[get_current_user] = lambda: who["user"]
    try:
        yield SimpleNamespace(http=TestClient(api), who=who, told=told)
    finally:
        api.dependency_overrides.pop(get_current_user, None)
        lc._MOCK_PROPOSALS[:], el._MOCK_ENGAGEMENTS[:] = kept


def _made(app, **body):
    r = app.http.post("/api/lifecycle/proposals", json={"title": "GST work", "description": "Returns.", **body})
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _token(app, proposal, **body):
    data = app.http.post(f"/api/lifecycle/proposals/{proposal['id']}/link", json=body or None).json()["data"]
    return data["link"].split("?t=", 1)[1]


def test_the_page_offers_the_prices_and_the_acceptance_drafts_one_letter_for_the_price_chosen(app):
    p = _made(app, options=OPTIONS)
    t = _token(app, p)
    view = app.http.get(f"/api/public/proposals/{t}").json()["data"]
    assert [(o["id"], o["name"], o["fee_words"]) for o in view["options"]] == [("1", "Returns only", "₹3,000.00 every month"), ("2", "Returns and books", "₹8,000.00 every month")]
    assert view["gst_note"] == terms.GST_IS_ADDED
    unsaid = app.http.post(f"/api/public/proposals/{t}/accept", json={"name": "Meera Shah", "consent": True})
    assert unsaid.status_code == 422 and "Choose one of the options" in unsaid.text and el._MOCK_ENGAGEMENTS == []
    done = app.http.post(f"/api/public/proposals/{t}/accept", json={"name": "Meera Shah", "consent": True, "option_id": "2"})
    assert done.status_code == 200 and done.json()["data"]["accepted_option"] == "2"
    kept = lc._MOCK_PROPOSALS[0]
    assert kept["accepted_option"]["name"] == "Returns and books" and kept["fee_paise"] == kept["total_value_paise"] == 800000
    [letter] = el._MOCK_ENGAGEMENTS
    assert (letter["status"], letter["fee_amount_paise"], letter["recipient_name"], letter["proposal_id"]) == ("Draft", 800000, "Meera Shah", p["id"])
    assert "₹8,000.00 every month" in letter["content"]
    assert [n["title"] for n in app.told] == [f"{p['proposal_no']} was accepted"] and "₹8,000.00 every month" in app.told[0]["body"]
    again = app.http.post(f"/api/lifecycle/proposals/{p['id']}/letter").json()["data"]
    assert again["id"] == letter["id"] and len(el._MOCK_ENGAGEMENTS) == 1


def test_a_letter_that_cannot_be_drafted_does_not_undo_the_acceptance_and_is_offered_again(app, monkeypatch):
    import routers.proposal_public as public
    p = _made(app, total_value_paise=1500000, how_often="annual")
    t = _token(app, p)

    def down(*_a):
        raise RuntimeError("down")
    monkeypatch.setattr(public, "write_letter_from_proposal", down)
    assert app.http.post(f"/api/public/proposals/{t}/accept", json={"name": "Meera Shah", "consent": True}).status_code == 200
    assert el._MOCK_ENGAGEMENTS == [] and lc._MOCK_PROPOSALS[0]["status"] == "Accepted"
    assert app.http.post(f"/api/lifecycle/proposals/{p['id']}/letter").json()["data"]["fee_amount_paise"] == 1500000


def test_a_letter_is_drafted_only_from_an_accepted_proposal_and_a_declined_one_is_told(app):
    p = _made(app, total_value_paise=1500000)
    assert app.http.post(f"/api/lifecycle/proposals/{p['id']}/letter").status_code == 409
    t = _token(app, p)
    app.http.post(f"/api/public/proposals/{t}/decline", json={"reason": "Too dear"})
    assert "Too dear" in app.told[0]["body"] and el._MOCK_ENGAGEMENTS == []


def test_an_acceptance_the_practice_records_says_which_price(app):
    p = _made(app, options=OPTIONS)
    assert app.http.patch(f"/api/lifecycle/proposals/{p['id']}/status", json={"status": "Accepted"}).status_code == 422
    kept = app.http.patch(f"/api/lifecycle/proposals/{p['id']}/status", json={"status": "Accepted", "option_id": "1"}).json()["data"]
    assert kept["accepted_option"]["fee_paise"] == 300000


# ---- who may say how it is billed, and how the link is mailed -------------------------------------------------------------------------

BILLING = {"service_id": "s1", "sac_code": "998221", "gst_rate": 18}


def test_the_billing_terms_are_a_partners_to_set(app, monkeypatch):
    monkeypatch.setattr(lc.practice_sac, "sac_problem", lambda _v: None)
    app.who["user"] = MANAGER
    refused = app.http.post("/api/lifecycle/proposals", json={"title": "GST", "total_value_paise": 500000, "how_often": "monthly", "billing": BILLING})
    assert refused.status_code == 403 and "ask one of them" in refused.text and lc._MOCK_PROPOSALS == []
    app.who["user"] = PARTNER
    unsaid = app.http.post("/api/lifecycle/proposals", json={"title": "GST", "total_value_paise": 500000, "billing": BILLING})
    assert unsaid.status_code == 422 and "how often the fee is charged" in unsaid.text


def test_the_link_is_mailed_only_where_the_practices_mail_is_on_and_the_answer_says_so(app, monkeypatch):
    sent: list = []
    monkeypatch.setattr(email_service, "_send", lambda to, subject, html, **k: sent.append((to, subject, html)) or True)
    p = _made(app, total_value_paise=1500000, valid_until="2099-03-31")
    monkeypatch.setattr(practice_mail_service, "mail_enabled", lambda: False)
    off = app.http.post(f"/api/lifecycle/proposals/{p['id']}/link", json={"email_to": "m@client.example"}).json()["data"]
    assert off["mailed"] is False and "switched off" in off["note"] and sent == [] and lc._MOCK_PROPOSALS[0].get("link_emailed_to") is None
    monkeypatch.setattr(practice_mail_service, "mail_enabled", lambda: True)
    on = app.http.post(f"/api/lifecycle/proposals/{p['id']}/link", json={"email_to": "m@client.example"}).json()["data"]
    assert on["mailed"] is True and sent[0][0] == "m@client.example" and on["link"] in sent[0][2] and "31 Mar 2099" in sent[0][2]
    assert lc._MOCK_PROPOSALS[0]["link_emailed_to"] == "m@client.example"
    assert "not an email address" in app.http.post(f"/api/lifecycle/proposals/{p['id']}/link", json={"email_to": "nobody"}).json()["data"]["note"]


# ---- the signed letter starts the work, once ---------------------------------------------------------------------------------------------

class _Rows:
    """A database of plain rows, enough for what `start_work` asks."""
    def __init__(self, **tables):
        self.tables, self.ids = {k: list(v) for k, v in tables.items()}, itertools.count(1)

    def table(self, name):
        return _Asked(self, self.tables.setdefault(name, []))


class _Asked:
    def __init__(self, db, rows): self.db, self.rows, self.tests, self.new, self.changed = db, rows, [], None, None
    def select(self, *_a, **_k): return self
    def limit(self, _n): return self
    def eq(self, col, v): self.tests.append(lambda r: r.get(col) == v); return self
    def is_(self, col, _v): self.tests.append(lambda r: r.get(col) is None); return self
    def in_(self, col, vs): self.tests.append(lambda r: r.get(col) in vs); return self
    def insert(self, row): self.new = {"id": f"new-{next(self.db.ids)}", **row}; return self
    def update(self, values): self.changed = values; return self

    def execute(self):
        if self.new is not None:
            self.rows.append(self.new)
            return SimpleNamespace(data=[self.new])
        found = [r for r in self.rows if all(t(r) for t in self.tests)]
        for r in found:
            r.update(self.changed or {})
        return SimpleNamespace(data=[dict(r) for r in found])


LETTER = {"id": "e1", "proposal_id": "p1", "client_id": "c1", "status": "Signed", "title": "GST work", "fee_amount_paise": 800000, "start_date": "2027-01-01",
          "engagement_number": "EL-2026-0007", "template_id": None}


@pytest.fixture
def books(monkeypatch):
    db = _Rows(proposals=[{"id": "p1", "firm_id": "firm-1", "accepted_option": {"fee_paise": 800000, "how_often": "quarterly"}}],
               proposal_billing_terms=[{"proposal_id": "p1", "firm_id": "firm-1", "service_id": "s1", "sac_code": "998221", "gst_rate": "18.00", "set_by": "a-partner", "started_at": None}])
    made: list = []

    def create(firm_id, data, by):
        made.append((firm_id, data, by))
        return {"id": "sch1"}
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(billing_service, "create_schedule", create)
    return SimpleNamespace(db=db, made=made)


def test_a_signed_letter_records_the_engagement_and_starts_the_billing_once(books):
    said = follow.start_work("firm-1", LETTER)
    assert said == ["The engagement is recorded for the client.", "Billing starts on 01 Jan 2027: ₹8,000.00 every quarter, as draft invoices in My practice, Billing."]
    [engagement] = books.db.tables["fee_engagements"]
    assert (engagement["billing_cycle"], engagement["fee_paise"], engagement["engagement_letter_id"], engagement["service_type"]) == ("Quarterly", 800000, "e1", "GST work")
    [(firm, data, by)] = books.made
    assert (firm, by) == ("firm-1", "a-partner")
    assert data == {"arrangement": "retainer", "cadence": "quarterly", "amount_paise": 800000, "client_id": "c1", "service_id": "s1", "sac_code": "998221", "gst_rate": 18.0,
                    "next_run_date": "2027-01-01", "engagement_letter_id": "e1"}
    assert books.db.tables["proposal_billing_terms"][0]["schedule_id"] == "sch1"
    assert follow.start_work("firm-1", LETTER) == [] and len(books.made) == 1 and len(books.db.tables["fee_engagements"]) == 1


def test_the_fee_billed_is_the_signed_letters_where_the_ca_changed_it_in_the_draft(books):
    assert "₹7,500.00 every quarter" in follow.start_work("firm-1", {**LETTER, "fee_amount_paise": 750000})[-1]
    assert books.made[0][1]["amount_paise"] == 750000 and books.db.tables["fee_engagements"][0]["fee_paise"] == 750000


@pytest.mark.parametrize("change", [{"status": "Sent"}, {"client_id": None}, {"proposal_id": None}])
def test_nothing_starts_before_the_letter_is_signed_names_a_client_and_came_from_a_proposal(books, change):
    assert follow.start_work("firm-1", {**LETTER, **change}) == [] and books.made == [] and "fee_engagements" not in books.db.tables


def test_a_schedule_that_cannot_be_made_is_said_and_can_be_tried_again(books, monkeypatch):
    def refuse(*_a):
        raise RuntimeError("no internal client")
    monkeypatch.setattr(billing_service, "create_schedule", refuse)
    assert follow.start_work("firm-1", LETTER)[-1] == follow.COULD_NOT_BILL
    assert books.db.tables["proposal_billing_terms"][0]["started_at"] is None


def test_with_no_terms_the_engagement_is_recorded_and_nothing_is_billed(books):
    books.db.tables["proposal_billing_terms"].clear()
    assert follow.start_work("firm-1", LETTER) == ["The engagement is recorded for the client."] and books.made == []


def test_a_lead_that_is_converted_has_its_engagement_already_and_only_the_billing_starts(books):
    assert len(follow.start_work("firm-1", LETTER, engagement_recorded=True)) == 1 and "fee_engagements" not in books.db.tables and len(books.made) == 1


def test_the_list_says_what_became_of_each_and_the_billing_only_to_who_may_read_it(books):
    books.db.tables["engagements"] = [{"id": "e1", "proposal_id": "p1", "firm_id": "firm-1", "engagement_number": "EL-2026-0007", "status": "Draft", "is_deleted": False}]
    [seen] = follow.what_became_of(books.db, "firm-1", [{"id": "p1"}], with_billing=True)
    assert seen["letter"] == {"id": "e1", "number": "EL-2026-0007", "status": "Draft"} and seen["billing"] == {"started_at": None}
    assert follow.what_became_of(books.db, "firm-1", [{"id": "p1"}], with_billing=False)[0]["billing"] is None
