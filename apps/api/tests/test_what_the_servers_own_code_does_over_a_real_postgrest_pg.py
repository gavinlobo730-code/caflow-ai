"""The server's own functions, over a real PostgREST and a real Postgres built from the migrations (POST-A-040; `tests/_real_rest.py`).

Four things the in-memory double cannot show, each through the code that production runs: a read of more rows than one answer holds, a table embedded in
another and filtered on, what row security lets a signed-in person read and write, and the retry that completes a document's stock.
"""
from __future__ import annotations

import os
import shutil
import uuid

import pytest

import domain.inventory_service as inv
from core.db_paging import fetch_all, fetch_all_in
from domain.inventory import stock_effect as se
from domain.reporting.sources import SupabaseLedgerSource
from tests._real_rest import MAX_ROWS, rest  # noqa: F401 - the fixture

pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
MINE, NOT_MINE, THEIRS = ("aaaaaaaa-0000-0000-0000-00000000000" + n for n in "123")
PARTNER, EXECUTIVE, STRANGER = ("bbbbbbbb-0000-0000-0000-00000000000" + n for n in "123")
AUTH = {who: "cccccccc-0000-0000-0000-00000000000" + who[-1] for who in (PARTNER, EXECUTIVE, STRANGER)}
CASH, SALES, INVENTORY, COGS = ("dddddddd-0000-0000-0000-00000000000" + n for n in "1234")
ENTRIES = 1_300                                                  # two lines each: 2,600 lines, three answers' worth


@pytest.fixture(scope="module")
def world(rest):  # noqa: F811 - pytest's own way to ask for one
    """Two firms; a Partner and an Executive given one of the firm's two clients; and more entries than one answer holds."""
    rest.sql(f"""
INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Mehta & Co', 'a@example.test'), ('{OTHER_FIRM}', 'Other & Co', 'b@example.test');
INSERT INTO auth.users (id) VALUES ('{AUTH[PARTNER]}'), ('{AUTH[EXECUTIVE]}'), ('{AUTH[STRANGER]}');
INSERT INTO users (id, firm_id, auth_user_id, full_name, email, role, status) VALUES
  ('{PARTNER}', '{FIRM}', '{AUTH[PARTNER]}', 'P', 'p@example.test', 'Partner', 'active'),
  ('{EXECUTIVE}', '{FIRM}', '{AUTH[EXECUTIVE]}', 'E', 'e@example.test', 'Executive', 'active'),
  ('{STRANGER}', '{OTHER_FIRM}', '{AUTH[STRANGER]}', 'S', 's@example.test', 'Partner', 'active');
INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES
  ('{MINE}', '{FIRM}', 'Asha Traders', 'Proprietorship'), ('{NOT_MINE}', '{FIRM}', 'Bharat Traders', 'Proprietorship'), ('{THEIRS}', '{OTHER_FIRM}', 'Chetan Traders', 'Proprietorship');
INSERT INTO user_client_assignments (user_id, client_id, firm_id) VALUES ('{EXECUTIVE}', '{MINE}', '{FIRM}');
INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES
  ('{CASH}', '{FIRM}', '{MINE}', 'T1', 'Cash in hand', 'Asset'), ('{SALES}', '{FIRM}', '{MINE}', 'T2', 'Sales', 'Revenue');
WITH e AS (INSERT INTO journal_entries (firm_id, client_id, entry_date, narration, entry_type, status, reference_no)
           SELECT '{FIRM}', '{MINE}', DATE '2026-04-01' + (n % 300), 'sale ' || n, 'Journal', 'draft', 'R-' || n FROM generate_series(1, {ENTRIES}) n RETURNING id),
     l AS (INSERT INTO journal_lines (journal_entry_id, account_id, debit_paise, credit_paise)
           SELECT id, '{CASH}'::uuid, 10000, 0 FROM e UNION ALL SELECT id, '{SALES}'::uuid, 0, 10000 FROM e RETURNING 1) SELECT count(*) FROM l;
UPDATE journal_entries SET status = 'posted', is_posted = true WHERE firm_id = '{FIRM}';
INSERT INTO customers (firm_id, client_id, name) VALUES ('{FIRM}', '{MINE}', 'Mine'), ('{FIRM}', '{NOT_MINE}', 'Not mine'), ('{OTHER_FIRM}', '{THEIRS}', 'Theirs');
""")
    return rest


# ── A thousand rows ───────────────────────────────────────────────────

def test_an_answer_stops_at_a_thousand_rows_and_says_nothing_and_the_pager_reads_them_all(world):
    db = world.service()
    asked = lambda: db.table("journal_entries").select("id").eq("firm_id", FIRM).eq("client_id", MINE)  # noqa: E731
    assert len(asked().execute().data) == MAX_ROWS < ENTRIES, "the plain read is short, and nothing in it says so"
    assert len(asked().limit(5_000).execute().data) == MAX_ROWS, "asking for more does not get more"
    read = fetch_all(asked, label="harness.entries")
    assert len(read) == ENTRIES == len({r["id"] for r in read}), "every row, and none of them twice"


def test_a_read_by_many_ids_gets_the_rows_of_all_of_them(world):
    db = world.service()
    ids = [r["id"] for r in fetch_all(lambda: db.table("journal_entries").select("id").eq("firm_id", FIRM), label="harness.ids")]
    lines = fetch_all_in(lambda: db.table("journal_lines").select("*"), "journal_entry_id", ids, label="harness.lines")
    assert len(lines) == 2 * ENTRIES and sum(r["debit_paise"] for r in lines) == sum(r["credit_paise"] for r in lines) == 10000 * ENTRIES


# ── A table embedded in another ───────────────────────────────────────

def test_the_reports_read_every_line_of_a_client_with_its_entry_embedded(world):
    books = SupabaseLedgerSource(world.service()).snapshot(FIRM, MINE, "2026-04-01", "2027-03-31")
    assert len(books.entries_in_range) == ENTRIES
    assert sum(len(e.lines) for e in books.entries_in_range) == 2 * ENTRIES
    assert sum(ln.debit_paise for e in books.entries_in_range for ln in e.lines) == 10000 * ENTRIES


def test_a_line_is_found_by_a_filter_on_the_entry_it_is_embedded_in(world):
    db = world.service()
    of = lambda number: db.table("journal_lines").select("debit_paise, journal_entries!inner(client_id, reference_no)").eq("journal_entries.reference_no", number).execute().data  # noqa: E731
    assert [r["journal_entries"] for r in of("R-7")] == [{"client_id": MINE, "reference_no": "R-7"}] * 2
    assert of("R-0") == []


# ── A signed-in person ────────────────────────────────────────────────

def test_a_person_reads_the_clients_they_are_given_and_nobody_elses(world):
    names = lambda who: {r["name"] for r in world.signed_in(AUTH[who]).table("customers").select("name").execute().data}  # noqa: E731
    assert names(PARTNER) == {"Mine", "Not mine"}
    assert names(EXECUTIVE) == {"Mine"}
    assert names(STRANGER) == {"Theirs"}
    nobody = world.signed_in(str(uuid.uuid4()))
    assert nobody.table("customers").select("name").execute().data == [], "a sign-in that is nobody's reads nothing, and is not refused"


def test_a_signed_in_person_cannot_write_a_table_only_the_server_writes(world):
    with pytest.raises(Exception, match="permission denied|row-level security"):
        world.signed_in(AUTH[PARTNER]).table("journal_lines").insert({"journal_entry_id": str(uuid.uuid4()), "account_id": CASH, "debit_paise": 1, "credit_paise": 0}).execute()


# ── The retry that completes a document's stock ───────────────────────

def _sale(rest, *items: str) -> dict:  # noqa: F811
    invoice, customer = str(uuid.uuid4()), rest.sql(f"SELECT id FROM customers WHERE client_id = '{MINE}' LIMIT 1")
    number = f"INV-{invoice[:6]}"
    lines = ", ".join(f"('{invoice}', 'goods', 2, '{item}')" for item in items)
    rest.sql(f"""INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date) VALUES ('{invoice}', '{FIRM}', '{MINE}', '{customer}', '{number}', '2026-04-20');
                 INSERT INTO client_sales_invoice_lines (sales_invoice_id, description, quantity, service_catalogue_id) VALUES {lines};""")
    return {"id": invoice, "invoice_no": number, "invoice_date": "2026-04-20", "client_id": MINE}


def _goods(rest, *names: str) -> list[str]:  # noqa: F811
    made = []
    for name in names:
        item = str(uuid.uuid4())
        rest.sql(f"INSERT INTO service_catalogue (id, firm_id, client_id, name, kind) VALUES ('{item}', '{FIRM}', '{MINE}', '{name} {item[:6]}', 'good');")
        inv.record_stock_in(rest.service(), firm_id=FIRM, client_id=MINE, service_catalogue_id=item, movement_date="2026-04-01", quantity=100, total_cost_paise=1_000_000, movement_type="opening")
        made.append(item)
    return made


def _moved(rest, invoice: dict) -> str:  # noqa: F811
    return rest.sql(f"SELECT count(*) || ' ' || count(journal_entry_id) || ' ' || coalesce(sum(-value_delta_paise), 0) FROM inventory_stock_ledger WHERE source_type = 'sales_invoice' AND source_id = '{invoice['id']}'")


def test_a_retry_moves_the_line_that_was_refused_and_puts_both_in_one_entry(world, monkeypatch):
    import services.phase2_journal_service as journals
    monkeypatch.setattr(journals, "_USE_MOCK", False)
    monkeypatch.setattr("core.supabase_client.get_supabase", world.service)
    monkeypatch.setattr("core.supabase_client.get_service_supabase", world.service)
    db = world.service()
    world.sql(f"""INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type, system_account_key) VALUES
                    ('{INVENTORY}', '{FIRM}', '{MINE}', 'T3', 'Inventory', 'Asset', 'inventory'), ('{COGS}', '{FIRM}', '{MINE}', 'T4', 'Cost of Goods Sold', 'Expense', 'cogs');""")
    first, second = _goods(world, "Bolt", "Nut")
    invoice = _sale(world, first, second)
    sell = lambda **kw: inv.apply_sale_to_inventory(db, firm_id=FIRM, client_id=MINE, invoice=invoice, **kw)  # noqa: E731

    real, calls = inv.record_stock_out, []

    def refused_the_second_time(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("a refused ledger row")
        return real(*args, **kwargs)

    monkeypatch.setattr(inv, "record_stock_out", refused_the_second_time)
    stopped = sell()
    assert (stopped.moved_lines, stopped.goods_lines, stopped.recorded) == (1, 2, False)
    assert _moved(world, invoice) == "1 0 20000", "one row out of stock, with no journal behind it"

    monkeypatch.setattr(inv, "record_stock_out", real)
    done = sell(resume=True)
    assert (done.moved_lines, done.goods_lines, done.recorded, done.journal) == (2, 2, True, se.JOURNAL_POSTED)
    assert _moved(world, invoice) == "2 2 40000", "the first line is not taken out a second time, and both rows name the entry"
    entry = world.sql(f"""SELECT string_agg(a.account_name || ' ' || l.debit_paise || ' ' || l.credit_paise, ', ' ORDER BY a.account_name) FROM journal_lines l
                          JOIN journal_entries e ON e.id = l.journal_entry_id JOIN chart_of_accounts a ON a.id = l.account_id
                          WHERE e.client_id = '{MINE}' AND e.reference_no LIKE '%{invoice['invoice_no']}%'""")
    assert entry == "Cost of Goods Sold 40000 0, Inventory 0 40000"

    again = sell(resume=True)
    assert again.recorded and _moved(world, invoice) == "2 2 40000", "a document that is whole is left as it is"
