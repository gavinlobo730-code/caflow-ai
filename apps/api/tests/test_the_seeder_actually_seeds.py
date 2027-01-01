"""The demo seeder is RUN here, against the real routers, not read.

── WHY THIS MODULE EXISTS ───────────────────────────────────────────────────
`scripts/seed_demo_firm.py` and `domain/demo/fixture.py` shipped with 32 tests
between them and the script **had never once been executed**. Every one of
those tests read the FIXTURE — the counts, the GSTIN check digits, the dates —
which is the half that was right. The first real run died on the first client's
first invoice:

    POST /api/sales-invoices/ → HTTP 422
    "Product/Service is required on every line item … a new client has an
     empty catalogue until somebody adds to it."

`client_sales_invoice_lines` has required a `service_catalogue_id` since
migration 206, and `routers/service_catalogue._hsn_in_library` in turn refuses
a catalogue item whose HSN is not in the firm's own library (Decision C). So
the real order is **library → catalogue → document**, three steps where the
seeder had one, and no amount of reading the fixture could have said so.

CLAUDE.md already records the general form of this, from `fetch_all`'s two
broken call sites: *"a service whose job is to FETCH needs a test that
FETCHES"*. A seeder whose job is to WRITE needs a test that WRITES.

── HOW IT RUNS WITHOUT A SERVER ─────────────────────────────────────────────
`seed()` takes anything with `.get(path)` and `.post(path, body)`, so the
adapter below speaks that to a `TestClient` instead of to a socket. The
ROUTERS are real — rbac, the validators, the invoice-series rule, the GSTIN
check digit and the catalogue gate all run — which is the whole property the
seeder's own header claims for itself.

THE WHOLE PRACTICE, ONCE. Until 31-12-2026 the server answered some doors from lists kept in the process, so payroll, the GST and TDS
returns, the capital, the time sheets and the MSMED classification were switched off here, and each test seeded the firm again. The
tests' database is behind every door now (POST-A-043): the fixture is seeded once, with nothing left out, and every test reads that run.

⚠️ WHAT THIS DOES NOT PROVE. The database is `tests/e2e_harness.FakeDB`, not Postgres, so this says nothing about anything a CHECK, a
key or a row policy enforces. It proves the ORDER, the payload shapes, the preconditions and what the product then holds.
"""
from types import SimpleNamespace

import pytest

from tests import stores
from tests.e2e_harness import FakeDB

FIRM = "firm-001"
pytestmark = pytest.mark.usefixtures("dev_header_auth")


class _TestClientApi:
    """The seeder's `Api` surface, spoken to a TestClient. Mirrors its
    behaviour where it matters: it RAISES on a non-2xx rather than returning
    the body, because a seeder that walks past a 422 writes a hundred rows
    pointing at nothing — the same reason the real client has no retries."""

    def __init__(self, client, sent: list | None = None):
        self.client, self.sent = client, [] if sent is None else sent

    def _check(self, method: str, path: str, resp):
        if method != "GET":
            self.sent.append(path)
        assert resp.status_code < 300, (
            f"{method} {path} → HTTP {resp.status_code}\n{resp.text[:400]}"
        )
        body = resp.json()
        assert body.get("success") is not False, (
            f"{method} {path} answered success=false: {str(body)[:300]}"
        )
        return body

    def get(self, path):
        return self._check("GET", path, self.client.get(path))

    def post(self, path, body=None):
        return self._check("POST", path, self.client.post(path, json=body or {}))

    def upload(self, path, fields, filename, content):
        return self._check("POST", path, self.client.post(path, data=fields, files={"file": (filename, content, "text/csv")}))

    def put(self, path, body=None):
        return self._check("PUT", path, self.client.put(path, json=body or {}))

    def patch(self, path, body=None):
        return self._check("PATCH", path, self.client.patch(path, json=body or {}))


PRACTICE_PAN = "AABFL1234C"   # the practice's own: without one there are no books of its own to bill the fees from


@pytest.fixture(scope="module")
def seeded():
    """The demo practice seeded once through the real doors: the firm, what the seeder counted, every path it sent to in order, and the database."""
    from fastapi.testclient import TestClient
    from main import app
    from domain.demo import fixture
    from scripts.seed_demo_firm import seed
    from services.coa_seed_service import seed_firm_coa

    db = FakeDB()
    db.seed("firms", {"id": FIRM, "name": "The Practice", "pan": PRACTICE_PAN, "state": "Maharashtra", "deleted_at": None})
    firm, sent = fixture.build(), []
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("APP_ENV", "development")
        mp.delenv("SUPABASE_URL", raising=False)
        stores.serve(db, mp)
        mp.setattr("routers.gst_credit_ledger._db", lambda: db)   # this door answers 503 with no database configured, and none is here
        seed_firm_coa(FIRM)
        written = seed(_TestClientApi(TestClient(app), sent), firm, add_to_existing=True)
    return SimpleNamespace(db=db, firm=firm, written=written, sent=sent)


@pytest.fixture
def api(seeded, monkeypatch):
    """The real routers over the seeded practice."""
    from fastapi.testclient import TestClient
    from main import app
    stores.serve(seeded.db, monkeypatch)
    return _TestClientApi(TestClient(app))


def test_the_whole_practice_writes_through_the_doors(seeded):
    """The run the 32 fixture tests could not do. Every document goes through
    the router that would refuse it."""
    from domain.demo import fixture
    firm, written = seeded.firm, seeded.written

    s = fixture.summary(firm)
    assert written["clients"] == s["clients"]
    assert written["sales_invoices"] == s["sales_invoices"]
    assert written["purchase_bills"] == s["purchase_bills"]
    # The two steps the first run did not know about.
    assert written["hsn_library"] > 0, "no HSN library was written"
    assert written["catalogue"] == sum(len(c.catalogue) for c in firm.clients)
    # And the three modules this tranche added, each of which was empty in the
    # demo until now.
    assert written["bank_accounts"] == s["bank_accounts"] > 0
    assert written["fixed_assets"] == s["fixed_assets"] > 0
    assert written["bank_lines"] > 0, "no statement line reached the queue"
    # The construction client's projects: one project per fixture project and
    # one tranche per bill the project names -- none skipped, because the
    # fixture builds a project only out of bills that are received.
    assert written["cwip_projects"] == s["cwip_projects"] > 0
    assert written["cwip_tranches"] == sum(
        len(p.bills) for c in firm.clients for p in c.cwip_projects) > 0
    assert written["cwip_tranches_skipped"] == 0
    # The practice's own work. The tasks go through the real door and the real transition machine (a task is made `todo` and
    # moved), so a status the machine does not allow would have been refused above; the leads are the firm's, written once.
    assert written["tasks"] == s["tasks"] > 0
    # The moves are counted from a table written HERE and not from the seeder's own (`_TASK_PATH`): a count taken from the same dict the
    # seeder reads can never disagree with it, and a seeder that stopped completing tasks would pass.
    moves_to = {"todo": 0, "in_progress": 1, "waiting_client": 1, "review_required": 2, "completed": 2}
    assert written["tasks_moved"] == sum(
        moves_to[t.status] for c in firm.clients for t in fixture.tasks_for(c, firm.financial_year)) > 0
    # The fee invoices are raised from the practice's own billing schedules, numbered, dated, issued, and receipted into the practice's
    # own bank for the part the fixture says; every invoice date is before today, so none is held back as not yet due (POST-B-193).
    assert written["practice_not_billed"] is None
    assert written["catalogue_practice"] == written["bank_accounts_practice"] == 1
    assert written["billing_schedules"] == sum(1 for c in firm.clients for e in c.engagements
                                               if any(f.service_type == e.service_type for f in fixture.fee_invoices_for(
                                                   c, firm.financial_year))) > 0
    assert written["fee_invoices"] == written["fee_invoices_issued"] == s["fee_invoices"] > 0
    assert written["fee_receipts"] == s["fee_receipts"] > 0
    assert written["fee_invoices_not_yet_due"] == written["fee_receipts_not_yet_due"] == 0
    assert written["leads"] == s["leads"] == 5
    # The income-tax stage: the losses, the individual's return worked from the books and filed, the proprietor's waiting for its audit.
    assert written["bf_losses"] == 2 and written["itr_waiting"] == 1 and written["itr_filed"] == 1
    assert written["returns_refused"] == [], written["returns_refused"]
    # The individual's salary worksheet is kept before the bridge is asked, through the real door and the domain's working (PRE-A-004).
    assert written["salary_worksheets"] == 1
    # The partnership's remuneration: each quarter's deduction through the TDS door, which asked the engine for the tax, and the journal
    # that carries it, through the real posting door (a refusal would be in `returns_refused`).
    assert written["partner_remuneration_credits"] == sum(
        len(fixture.partner_remuneration_credits(c, firm.financial_year)) for c in firm.clients) == 6


def test_the_payroll_year_the_returns_and_the_time_are_seeded_too(seeded):
    """The stages that could not run here before the tests had a database of their own."""
    from domain.demo import fixture
    firm, written, s = seeded.firm, seeded.written, fixture.summary(seeded.firm)
    assert written["employees"] == s["employees"] > 0
    assert written["payroll_runs"] == s["payroll_runs"] and written["payroll_disbursed"] == s["payroll_runs_paid"] > 0
    assert len(seeded.db.rows("payroll_slips")) == s["payslips"] > 0, "a payslip was not computed, or one was computed twice"
    assert written["msmed_classifications"] == s["vendors_classified_under_msmed"] > 0
    assert written["time_entries"] == s["time_entries"] > 0
    assert written["capital_introductions"] == written["bank_accounts"] > 0
    # Twelve months for each registration that files monthly: what is filed of one return is filed of the other.
    assert written["gstr1_filed"] == written["gstr3b_filed"] > 0 and written["returns_not_yet_due"] == 0
    assert written["tds_statements_filed"] > 0 and written["tds_challans"] > 0
    assert written["obligations_closed"] > 0 and written["obligations_left_open"] == []
    assert written["health_scored"] == len(firm.clients)


def test_the_books_the_seed_leaves_behind_balance(seeded):
    """Every entry on the books balances and belongs to one client, whichever door it came by, and so does every client's ledger."""
    from collections import defaultdict
    entries = {e["id"]: e for e in seeded.db.rows("journal_entries")}
    each, per_client = defaultdict(int), defaultdict(int)
    for line in seeded.db.rows("journal_lines"):
        difference = int(line.get("debit_paise") or 0) - int(line.get("credit_paise") or 0)
        each[line["journal_entry_id"]] += difference
        per_client[entries[line["journal_entry_id"]]["client_id"]] += difference
    assert len(each) == len(entries) > 1000, "an entry has no lines, or the seed posted far fewer than it says"
    assert not [entries[i]["reference_no"] for i, d in each.items() if d]
    assert len(per_client) == len(seeded.firm.clients) + 1 and not any(per_client.values()), "the practice's own books are the ninth"


def test_every_client_has_an_engagement_letter_and_the_promoters_are_in_the_relationship_hub(seeded, api):
    """PRE-A-004: the Engagement Letters screen and the Relationships hub opened empty on the demo firm. Both are written through their real
    doors and READ BACK through the screens' own list doors, so a letter the door accepted and then lost, or a role that names no client,
    would be found here and not by a CA."""
    from domain.demo import fixture

    def listed():
        got = api.get("/api/engagement-letters").get("data")
        return got.get("engagements", got) if isinstance(got, dict) else got

    firm, written = seeded.firm, seeded.written
    people = fixture.promoters()

    assert written["engagement_letters"] == len(firm.clients)
    letters = listed()
    assert len(letters) == len(firm.clients), "the letters the seeder wrote are not listed by the letters screen's own door"
    assert {l["status"] for l in letters} == {"Generated"}, "a seeded letter was sent or left a draft"
    by_client = {l["client_id"]: l for l in letters}
    assert len(by_client) == len(firm.clients), "a client has no letter, or two"
    for c in firm.clients:
        want = fixture.letter_for(c, firm.financial_year)
        got = next(l for l in letters if l["title"] == want.title and l.get("recipient_name") == want.recipient_name)
        assert got["fee_amount_paise"] == want.fee_paise > 0
        assert (got["start_date"], got["expiry_date"]) == (want.start_date, want.expiry_date)

    assert written["entities"] == len(people) == 2
    assert written["entity_roles"] == sum(len(p.roles) for p in people) == 4
    assert written["relationships"] == 1, "a couple is one edge, not two"
    assert written["cross_client_matches"] > 0, "nobody is found at two clients"
    names = {c.name for c in firm.clients}
    assert all(r.client_name in names for p in people for r in p.roles), "a role names a client the fixture does not hold"


def test_the_catalogue_is_written_before_any_document_needs_it(seeded):
    """The ORDER is the finding, so it is asserted as an order rather than as
    a pair of counts — counts pass on a seeder that writes the catalogue
    afterwards, which is the bug this module exists for."""
    seen = seeded.sent

    first_doc = next(i for i, p in enumerate(seen) if "sales-invoices" in p)
    first_cat = next(i for i, p in enumerate(seen) if "service-catalogue" in p)
    first_lib = next(i for i, p in enumerate(seen) if "firm-hsn-library" in p)
    assert first_lib < first_cat < first_doc, (
        "library → catalogue → document is a precondition chain, not a "
        f"preference. Got library@{first_lib} catalogue@{first_cat} "
        f"document@{first_doc}"
    )


def test_the_bank_account_exists_before_the_receipt_that_names_it(seeded):
    """ORDER again, and for the same reason the catalogue chain is asserted as
    an order. Every receipt, vendor payment and asset purchase carries
    `bank_account_id`, so the money lands in the client's own ledger instead
    of `resolve_payment_account`'s generic `%Bank%` fallback — and a seeder
    that created the account afterwards would write a whole year of postings
    each carrying the fallback disclosure, which is a real notice the CA is
    meant to read."""
    seen = seeded.sent

    first_bank = next(i for i, p in enumerate(seen) if p == "/api/banking/accounts")
    first_receipt = next(i for i, p in enumerate(seen) if p == "/api/receipts/")
    first_asset = next(i for i, p in enumerate(seen) if p == "/api/fixed-assets")
    assert first_bank < first_receipt, f"bank@{first_bank} receipt@{first_receipt}"
    assert first_bank < first_asset, f"bank@{first_bank} asset@{first_asset}"


def test_the_statement_is_imported_after_every_invoice_is_known(seeded):
    """The credits on it are open invoices' own totals, read off the create
    responses — so the import cannot precede the last invoice of that client.
    Asserted per client rather than globally: a check on the FIRST import
    against the LAST invoice anywhere passes on a seeder that imports client
    one's statement before client one's invoices are written."""
    seen = seeded.sent

    assert "/api/banking/statements/upload" in seen, "no statement was sent, so the walk below checks nothing"
    # Walk in order: between two imports there must be no invoice that belongs
    # to the client whose statement was just imported. The seeder writes one
    # client at a time, so "an import is never followed by an invoice before
    # the next client's bank account" is the same statement and needs no ids.
    for i, path in enumerate(seen):
        if path != "/api/banking/statements/upload":
            continue
        rest = seen[i + 1:]
        nxt = next((j for j, p in enumerate(rest) if p == "/api/banking/accounts"),
                   len(rest))
        assert "/api/sales-invoices/" not in rest[:nxt], (
            "a statement was imported before that client's last invoice, so "
            "its open-invoice credits cannot be the engine's own totals")


def test_every_seeded_client_has_obligations_in_the_compliance_calendar(seeded, api):
    """The ledger's own ask: the seeder calls the generator for each client
    and a test asserts each has obligations. They come from an engagement's
    service type, not from creating a client, and a client with no GSTIN gets
    none from the GST fallback -- so the seeded Priya Sharma had none at all
    before the seeder created engagements."""
    firm, written = seeded.firm, seeded.written
    assert written["engagements"] == sum(len(c.engagements) for c in firm.clients) > 0
    assert written["obligations"] > 0

    rows = api.get("/api/clients").get("data") or []
    rows = rows.get("clients") if isinstance(rows, dict) else rows
    by_name = {r["client_name"]: r["id"] for r in rows}
    for c in firm.clients:
        records = (api.get(f"/api/compliance/obligations?client_id={by_name[c.name]}").get("data") or {}).get("obligations") or []
        assert records, f"{c.name} has no compliance obligation after the seed"
        types = {r["obligation_type"] for r in records}
        if not c.gstin:
            assert not ({"GSTR1", "GSTR3B", "GSTR9"} & types), f"{c.name} has no GSTIN yet owes GST returns"


def test_a_firm_with_clients_is_refused_without_the_flag(api):
    """The one refusal that protects a real book. Asserted because it is the
    difference between a demo and an unrecoverable merge: a posted journal
    cannot be hard-deleted (migration 251)."""
    from scripts.seed_demo_firm import seed

    from domain.demo import fixture
    with pytest.raises(SystemExit) as caught:
        seed(api, fixture.build(), add_to_existing=False)
    assert "already has" in str(caught.value)


def test_the_money_is_written_and_the_book_is_not_all_one_thing(seeded):
    """A book where nothing is paid teaches a CA nothing, and one where
    everything is teaches them less. The assertion is on the SPREAD, because
    either extreme passes a count."""
    from domain.demo import fixture
    firm, written = seeded.firm, seeded.written
    s = fixture.summary(firm)

    assert written["receipts"] == s["receipts"] > 0
    assert written["payments"] == s["vendor_payments"] > 0
    # Both ends of the ageing have to exist or the screens a CA judges this on
    # say one thing: all current, or all collected.
    assert s["invoices_still_open"] > 0, "every invoice is settled — no ageing"
    assert s["receipts"] > s["invoices_still_open"], (
        "more invoices outstanding than collected reads as an insolvent client, "
        "not as a practice worth demonstrating"
    )
    # The case the matcher's own band and the settlement modal exist for.
    assert s["part_settled_invoices"] > 0, (
        "nothing is PART paid, so `outstanding_paise` equals the face value on "
        "every row and FindMatchModal's '· ₹X open' never renders"
    )
    assert s["receipts_with_tds_withheld"] > 0, (
        "no receipt carries withheld TDS, so TDS Receivable is structurally "
        "nil and SALES-07's settlement = amount + tds is never exercised"
    )


def test_the_settlement_never_exceeds_what_the_document_is_for():
    """`fraction_bps` is basis points of the document's own total, so a
    fraction over par would over-allocate — which the server refuses, and
    which would stop the run. Asserted on the DATA as well, because a fixture
    that can only be caught by a 422 is a fixture nobody can reason about."""
    from domain.demo import fixture

    for c in fixture.build().clients:
        for d in (*c.sales, *c.purchases):
            st = d.settlement
            if st is None:
                continue
            assert 0 < st.fraction_bps <= 10_000, f"{c.name} {d.doc_date}"
            assert 0 <= st.tds_bps < 10_000, f"{c.name} {d.doc_date}"
            if st.paid_after_days is not None:
                assert st.paid_after_days > 0


def test_adding_the_money_did_not_reshuffle_the_documents():
    """The settlement draws come from their OWN random stream, so that adding
    payments could not change which documents exist. It did on the first
    attempt — purchase bills went 200 to 236 — and every count in the tests
    and the plan silently became wrong for a change meant to be additive."""
    from domain.demo import fixture

    s = fixture.summary(fixture.build())
    assert s["sales_invoices"] == 315
    assert s["purchase_bills"] == 200
    assert s["customers"] == 31 and s["vendors"] == 30


def test_every_catalogue_item_says_goods_or_services():
    """`kind` is DERIVED from the code (Chapter 99 is a SAC), so this is really
    a check that the fixture's two lists have not been mixed up — which would
    put a UQC on a service and take one off a good."""
    from domain.demo import fixture

    for c in fixture.build().clients:
        for item in c.catalogue:
            expected = "service" if item.hsn_sac_code.startswith("99") else "good"
            assert item.kind == expected, f"{item.name} {item.hsn_sac_code}"
            assert item.hsn_type == ("services" if expected == "service" else "goods")
