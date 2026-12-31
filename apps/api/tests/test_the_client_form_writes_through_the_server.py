"""THE CLIENT FORM AND THE CLIENT IMPORT WRITE THROUGH THE SERVER, AND ITS EDIT CHANGES WHAT WAS SENT (POST-A-619).

WHAT WAS WRONG (found 4-12-2026, built 12-12-2026, IST). The client form created and edited `clients` over PostgREST,
and the client import inserted each row the same way, so rbac() and the person's own permission grid never ran, the
server never checked the PAN or the GSTIN's check digit, and an edit that switched the GST filing frequency left the
compliance calendar on the old one (the server's edit reconciles it). The server's door could not take the form as it
stood: its edit ignored the PAN, GSTIN, state code and address the form sends (silently, so a correction would have
been "saved" and lost), dropped every null (so a box emptied over a recorded date could not take it away), and its
create had no address or advance-tax switch. This file holds the door as the form now uses it.

`apps/web/scripts/the-client-form-writes-through-the-server.test.ts` holds that the browser sends the form and the
import here and writes `clients` itself nowhere.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import routers.clients as clients_router
from models.client import ClientCreate, ClientUpdate

FIRM = "firm-1"
CLIENT_ID = "client-1"
ITS_CLIENTS = {FIRM: [CLIENT_ID]}
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "u1", "email": "ca@f.test", "role": "Partner"}
PAN = "AABCU9603R"
GSTIN = "27AAPFU0939F1ZV"          # checksum-valid (tests/fixtures/gstin.json)


def _row(**over):
    row = {"id": CLIENT_ID, "firm_id": FIRM, "client_name": "Acme Traders", "entity_type": "Private Limited",
           "status": "active", "pan": PAN, "gstin": GSTIN, "state_code": "27", "gst_filing_frequency": "monthly",
           "gst_registration_date": "2024-04-01", "mobile": "9800000000", "is_internal": False}
    row.update(over)
    return row


def _edit(body: dict, existing: dict | None = None):
    with patch("routers.clients.client_repo") as repo, patch("routers.clients.log_event"):
        repo.find_by_id.return_value = existing or _row()
        repo.update.side_effect = lambda cid, updates, firm_id=None: {**(existing or _row()), **updates}
        resp = clients_router.update_client(client_id=CLIENT_ID, body=ClientUpdate(**body), current_user=USER)
        sent = repo.update.call_args.args[1] if repo.update.called else None
    return resp, sent


def test_an_edit_writes_only_the_fields_it_sent():
    _, sent = _edit({"mobile": "9811111111"})
    assert sent == {"mobile": "9811111111"}, "a field not sent is not touched"


def test_a_box_emptied_over_a_recorded_value_takes_it_away():
    _, sent = _edit({"gst_registration_date": None, "gstin": ""})
    assert sent["gst_registration_date"] is None, "a recorded date is taken away, not kept"
    assert sent["gstin"] is None, "an emptied GSTIN is cleared, never stored as \"\""


def test_a_field_that_may_not_be_empty_keeps_its_value_when_sent_null():
    _, sent = _edit({"client_name": None, "gst_filing_frequency": None, "notes": "x"})
    assert "client_name" not in sent and "gst_filing_frequency" not in sent and sent["notes"] == "x"


def test_a_pan_or_gstin_is_corrected_here_and_checked_as_on_a_create():
    _, sent = _edit({"pan": "aabcu9603r", "gstin": GSTIN.lower(), "state_code": "27"})
    assert sent["pan"] == PAN and sent["gstin"] == GSTIN and sent["state_code"] == "27"
    with pytest.raises(ValidationError):
        ClientUpdate(pan="")                      # a client's PAN is required (IT Act s.139A)
    with pytest.raises(ValidationError):
        ClientUpdate(pan="AABCU96O3R")            # not a PAN
    with pytest.raises(ValidationError):
        ClientUpdate(gstin=GSTIN[:-1] + ("X" if GSTIN[-1] != "X" else "Y"))   # a wrong check digit (CGST s.25)
    with pytest.raises(ValidationError):
        ClientUpdate(state_code="00")


def test_the_firms_own_practice_keeps_its_tax_identity_on_its_own_door():
    with pytest.raises(HTTPException) as e:
        _edit({"pan": "AAAPL1234C"}, existing=_row(is_internal=True))
    assert e.value.status_code == 409 and "practice's identity settings" in e.value.detail
    # Sending the identity it already holds, as the form does with every field, is not a change and is not refused.
    _, sent = _edit({"pan": PAN, "mobile": "9822222222"}, existing=_row(is_internal=True))
    assert sent["mobile"] == "9822222222"


def test_a_create_takes_the_forms_address_and_advance_switch_and_leaves_an_unstated_switch_to_the_column():
    body = ClientCreate(client_name="Acme", entity_type="Proprietorship", pan=PAN, state_code="27",
                        address_line1="12 MG Road", gst_advance_tax_applicable=True)
    row = clients_router._new_client_row(body, FIRM)
    assert row["address_line1"] == "12 MG Road" and row["gst_advance_tax_applicable"] is True
    unstated = clients_router._new_client_row(
        ClientCreate(client_name="Acme", entity_type="Proprietorship", pan=PAN), FIRM)
    assert "gst_advance_tax_applicable" not in unstated, "NOT NULL DEFAULT false: an unstated switch is the column's"
    with pytest.raises(ValidationError):
        ClientCreate(client_name="Acme", entity_type="Proprietorship", pan=PAN, state_code="99x")


def test_a_privileged_write_of_a_client_row_must_name_its_firm():
    """The repository's writes moved to the privileged client (POST-A-619, the grants step), where row security no longer scopes
    them, so each is confined to its firm and refused without one; the routes pass the caller's firm."""
    import inspect

    from repositories import client_repository as repo
    with pytest.raises(ValueError):
        repo._firm_required(None)
    assert repo._firm_required("firm-1") == "firm-1"
    src = inspect.getsource(repo.ClientRepository)
    assert src.count('.eq("firm_id", _firm_required(firm_id))') == 2, "update and soft delete each name the firm"
    assert "_get_db().table(\"clients\").insert" not in src and "_get_db().table(\"clients\").update" not in src
