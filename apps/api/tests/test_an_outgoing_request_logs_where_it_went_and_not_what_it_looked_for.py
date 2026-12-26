"""The HTTP library's line about a request names the table and the answer, and never a value that was looked for (POST-A-901).

A database filter's value is in the request's address, so the library's own line put a GSTIN, a PAN, an email address or a searched name in the
server's log, beside a request line of ours that is held to name no path a caller typed. Found in the live log on 26-12-2026.
"""
from __future__ import annotations

import logging

import httpx
import pytest
from postgrest import SyncPostgrestClient

import core.request_context as rc

DB = "https://project.supabase.co"
VALUES = ("27ABCDE1234F1Z5", "ABCDE1234F", "asha", "Asha", "example", "sharma", "8f14e45f", "secret-token", "payslip")


@pytest.fixture()
def lines():
    """What every handler on the root would write, with the product's own logging set up."""
    seen: list[str] = []

    class Keep(logging.Handler):
        def emit(self, record):
            seen.append(self.format(record))

    rc.configure_logging(logging.INFO)
    root, handler = logging.getLogger(), Keep(level=logging.DEBUG)
    before = root.level, logging.root.manager.disable
    logging.disable(logging.NOTSET)
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    yield seen
    root.removeHandler(handler)
    root.setLevel(before[0])
    logging.disable(before[1])


def _client() -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=[])))


@pytest.mark.parametrize("address, place", [
    ("/rest/v1/clients?select=id&gstin=eq.27ABCDE1234F1Z5&limit=1", "/rest/v1/clients"),
    ("/rest/v1/vendors?or=(vendor_name.ilike.*Asha Sharma*,pan.eq.ABCDE1234F)", "/rest/v1/vendors"),
    ("/rest/v1/rpc/search_everything?term=Asha", "/rest/v1/rpc/search_everything"),
    ("/auth/v1/admin/users/8f14e45f?email=asha@example.com", "/auth/v1/admin"),
    ("/storage/v1/object/sign/documents/8f14e45f/Asha%20payslip.pdf?token=secret-token", "/storage/v1"),
])
def test_the_line_names_the_place_and_the_answer_and_no_value(lines, address, place):
    _client().get(DB + address)
    (line,) = [x for x in lines if "HTTP Request" in x]
    assert f"GET {place} " in line and "200 OK" in line, line
    assert not [v for v in VALUES if v in line], line


def test_another_service_is_named_by_its_host_alone(lines):
    _client().post("https://api.example-mail.com/emails/8f14e45f?to=asha@home.in")
    (line,) = [x for x in lines if "HTTP Request" in x]
    assert 'POST api.example-mail.com "HTTP/1.1 200 OK"' in line, line


def test_a_filtered_read_through_the_database_library_itself_is_covered(lines):
    client = SyncPostgrestClient(DB + "/rest/v1", headers={})
    client.session = httpx.Client(base_url=DB + "/rest/v1", transport=httpx.MockTransport(lambda request: httpx.Response(200, json=[])))
    client.from_("customers").select("id").eq("pan", "ABCDE1234F").ilike("customer_name", "%Asha%").execute()
    said = [x for x in lines if "HTTP Request" in x]
    assert said and all("/rest/v1/customers" in x for x in said), said
    assert not [v for v in VALUES for x in said if v in x], said


def test_an_address_with_no_known_place_or_a_login_in_it_gives_nothing_away():
    assert rc.without_values("https://user:secret-token@db.example.com/x?y=1") == "db.example.com"
    assert rc.without_values(DB + "/rest/v1/27ABCDE1234F1Z5") == "project.supabase.co", "not a table's name, so not repeated"


def test_setting_logging_up_twice_adds_one_filter():
    rc.configure_logging()
    rc.configure_logging()
    assert len([f for f in logging.getLogger("httpx").filters if isinstance(f, rc.OutgoingAddressFilter)]) == 1
