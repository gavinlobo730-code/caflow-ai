"""The payment and delivery records are WRITTEN with the privileged client, and the source says so at the write (POST-A-008, the
payment-and-delivery-records tranche, part 1 of 2).

THE PREMISE
    `customer_payment_links` (a hosted payment link for an invoice), `customer_payments` (a payment a gateway reported, sealed to its
    receipt), `customer_payment_events` (each gateway callback), `invoice_deliveries` (that an invoice, a reminder or a payment link was
    mailed, to whom, and whether it bounced) and `customer_statement_deliveries` (the same for a statement of account) are granted to the
    signed-in role with INSERT, UPDATE and DELETE (read from production on 25-12-2026). The policies on the links and on the two delivery
    tables ask the firm and the client assignment and no role tier at all, and none asks the per-person permission a Partner sets: a
    Reviewer assigned to a client could record that an invoice was mailed, mark a delivery as bounced, or write a payment link row with
    an address of their choosing, with their own sign-in. The browser writes none of the five: every writer is the API's. Found by
    POST-A-008's list of the tables a signed-in session reaches outside the access matrix.

    A later migration takes the signed-in write away. THIS is the half that ships first: every write to the five is made with the
    privileged client now, which carries no row security, so what the policies did is the route's to assert, and it does: the staff
    routes ask the person's permission (`rbac`) and the client of the invoice or the statement; the portal proves the invoice is its own
    client's; the two public webhooks act only on a signed delivery and name the firm and the client read off the row they matched.
    Every update names the firm and the client. Twelve updates named only a row id, or the mail service's message id, before this.

The rules are `tests/_privileged_write_sites.py`'s, shared with the other tranches; this file names the group and its census.
"""
from __future__ import annotations

from tests import _privileged_write_sites as pw

TABLES = frozenset({"customer_payment_links", "customer_payments", "customer_payment_events", "invoice_deliveries",
                    "customer_statement_deliveries"})

#: How many write sites each table has today. A change that adds or removes one updates this.
WRITE_SITES = {"customer_payment_links": 3, "customer_payments": 5, "customer_payment_events": 1, "invoice_deliveries": 7,
               "customer_statement_deliveries": 3}


def test_every_write_to_the_payment_and_delivery_records_starts_at_the_privileged_client():
    bad = pw.unprivileged_writes(TABLES)
    assert not bad, ("A write to a payment or delivery record is made with the caller's own client: the migration that follows takes that "
                     "client's write grant away. Make it with `privileged_for(db)`, naming the firm and the client:\n  " + "\n  ".join(bad))


def test_every_update_and_delete_names_the_firm_and_the_client():
    bad = pw.unscoped(TABLES)
    assert not bad, "an update or a delete of a payment or delivery record does not name both the firm and the client:\n  " + "\n  ".join(bad)


def test_the_census_finds_the_writes_there_are():
    found = pw.census(TABLES)
    assert found == WRITE_SITES, f"the writers changed: {found} (expected {WRITE_SITES}); update WRITE_SITES and read the new writer against the rule"


def test_no_table_of_the_group_is_named_through_a_constant():
    hidden = pw.reached_through_a_constant(TABLES)
    assert hidden == [], f"a table of the group is reached through a constant the census cannot read: {hidden}"


def test_the_rules_can_fail():
    t = frozenset({"invoice_deliveries"})
    src = ('def f(db):\n'
           '    db.table("invoice_deliveries").update({"status": "sent"}).eq("id", 1).execute()\n'
           '    privileged_for(db).table("invoice_deliveries").update({"status": "sent"}).eq("id", 1).eq("firm_id", 2).eq("client_id", 3).execute()\n')
    sites = pw.write_sites(src, t)
    assert [ok for *_x, ok, _r in sites] == [False, True]
    assert pw.unscoped_updates_and_deletes(src, t) == ["invoice_deliveries at line 2"]
