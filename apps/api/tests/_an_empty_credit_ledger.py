"""A GSTR-3B worked out for a client whose electronic credit ledger opened EMPTY, and said so.

`compute_gstr3b` with no opening balance works out no set-off at all (POST-A-998): the balance is not known, and nothing is taken in its place. Most
tests of the engine are about something else, and their client's ledger is empty as a fact of the test. This is that fact, stated once.
"""
from domain.gst import gstr3b_computer
from domain.gst.credit_ledger import CreditBalance

EMPTY = CreditBalance()


def compute_gstr3b(*args, opening_credit=EMPTY, **kwargs):
    return gstr3b_computer.compute_gstr3b(*args, opening_credit=opening_credit, **kwargs)


def record_an_empty_ledger(db, *, firm_id, client_id, gstin, window_start):
    """The row a CA writes by recording that the portal showed nothing when this window opened."""
    db.table("gst_credit_ledger_openings").insert({
        "id": f"opening-{client_id}-{gstin}-{window_start}", "firm_id": firm_id, "client_id": client_id, "gstin": gstin, "window_start": window_start,
        "igst_paise": 0, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0, "note": "Nothing in it"}).execute()


def the_statement(window_end, *, source="previous_return", closing=EMPTY):
    """The `credit_ledger` block a build serves and a save carries back, for a return that opened with nothing in the ledger."""
    return {"opening": {"source": source, "known": True, "balance": EMPTY.as_dict(), "sentences": []},
            "closing": closing.as_dict(), "closing_as_of": window_end}
