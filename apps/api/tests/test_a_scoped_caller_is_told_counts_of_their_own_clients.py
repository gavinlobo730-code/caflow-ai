"""A read narrowed to the clients a caller may see says the same thing wherever it is asked (POST-A-054).

`core.authz.within_client_scope` is the one function that narrows rows already read: a client set keeps those clients' rows and the rows that
have no client (the firm's own); an EMPTY set is "no clients" and not "no filter"; `None` is unrestricted. It was written for the firm's task,
compliance and risk counts in the first copilot, which answered for the whole firm whoever asked. Those counts and the routes behind them
were deleted with POST-A-162; the function serves the notices, loans, tax audits and scheduled reports.
"""
from core.authz import within_client_scope

ROWS = [{"id": 1, "client_id": "c1"}, {"id": 2, "client_id": "c2"}, {"id": 3, "client_id": None}, {"id": 4}]


def test_none_is_no_restriction():
    assert within_client_scope(ROWS, None) == ROWS


def test_a_set_keeps_its_clients_and_the_rows_that_have_none():
    assert [r["id"] for r in within_client_scope(ROWS, {"c1"})] == [1, 3, 4]


def test_an_empty_set_is_no_clients_and_not_no_filter():
    assert [r["id"] for r in within_client_scope(ROWS, set())] == [3, 4]


def test_the_key_can_be_named():
    clients = [{"id": "c1"}, {"id": "c2"}]
    assert within_client_scope(clients, {"c2"}, "id") == [{"id": "c2"}]
