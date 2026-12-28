"""The GST rate list is a hint and a question (POST-B-107): what it says of a code, when it is silent, and who may tick a row.

Asserted through the routes a screen calls, on a list seeded from the notification's own entries. The rates are Notification 9/2025-Central Tax
(Rate)'s, read off its text: jewellery (7113) in Schedule IV, hair preparations (3305) in Schedules I and II, and the residual S. No. 639 of Schedule II.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import routers.firm_hsn_library as library
import routers.hsn as hsn
import routers.platform_rate_list as platform
import routers.service_catalogue as catalogue
from domain.gst import rate_list as rule
from scripts import read_gst_rate_schedules as reader
from services import gst_rate_list_service as svc
from tests.e2e_harness import FakeDB

FIRM, CLIENT = "firm-1", "client-1"
PARTNER = {"id": "u1", "auth_user_id": "a1", "firm_id": FIRM, "role": "Partner"}
ADMIN = {"auth_user_id": "p1", "email": "owner@platform.test"}
ON = date(2026, 1, 15)
_WANTED = {("I", "76"), ("II", "639"), ("IV", "10"), ("III", "13")}


def _row(r: dict, checked: bool) -> dict:
    read = rule.codes_read(r["codes"])
    return {"id": f"{r['schedule']}-{r['serial_no']}", "notification_no": "9/2025-Central Tax (Rate)", "notification_date": "2025-09-17", "schedule": r["schedule"],
            "serial_no": r["serial_no"], "codes_as_printed": r["codes"], "code_prefixes": list(read.prefixes), "code_exceptions": list(read.exceptions),
            "any_chapter": read.any_chapter, "lookup_keys": rule.keys_of(read), "description": r["description"], "rate_bps": round(float(r["cgst_percent"]) * 200),
            "effective_from": "2025-09-22", "effective_to": None, "open_point": None, "place": int(r["serial_no"]), "added_by_email": None,
            "checked_at": "2027-01-05T06:00:00+00:00" if checked else None, "checked_by_email": "owner@platform.test" if checked else None}


@pytest.fixture()
def world(monkeypatch):
    svc.forget()
    db = FakeDB()
    for r in reader.rows():
        if "33" in {c[:2] for c in rule.codes_read(r["codes"]).prefixes} or rule.codes_read(r["codes"]).any_chapter or (r["schedule"], r["serial_no"]) in _WANTED:
            db.seed("gst_rate_list", _row(r, True))
    import core.supabase_client as sc
    monkeypatch.setattr(sc, "get_supabase", lambda: db)
    monkeypatch.setattr(sc, "get_service_supabase", lambda: db)
    monkeypatch.setattr(platform, "get_service_supabase", lambda: db)
    for module in (hsn, library, catalogue):
        monkeypatch.setattr(module, "_USE_MOCK", False)
    monkeypatch.setattr(catalogue, "assert_client_access", lambda user, client: None)
    yield db
    svc.forget()


def _said(*lines: str, on: date = ON) -> list[dict]:
    return hsn.rate_list_says(on=on, line=list(lines), current_user=PARTNER)["data"]["lines"]


# ── what it says ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_rate_that_ended_is_questioned_with_the_rates_the_notification_gives(world):
    (said,) = _said("3305:1200")
    assert said["warning"].startswith("HSN 3305: 12% is not among the rates of Notification 9/2025-Central Tax (Rate), in force from 22 September 2025. It gives 5% for")
    assert "18% for" in said["warning"] and "checked on 5 January 2027" in said["warning"] and "sections 12 and 14" in said["warning"]
    assert [r["rate_bps"] for r in said["rates"]] == [500, 1800]


def test_a_rate_of_the_codes_own_entries_is_not_questioned(world):
    five, eighteen = _said("3305:500", "33059011:1800")
    assert (five["warning"], five["note"], eighteen["warning"], eighteen["note"]) == (None, None, None, None)


def test_a_rate_right_only_for_goods_the_code_does_not_name_is_noted_and_not_warned(world):
    (said,) = _said("7113:1800")
    assert said["warning"] is None
    assert said["note"].startswith('HSN 7113: Notification 9/2025-Central Tax (Rate) gives 3% for "Articles of jewellery') and "18% is right only for goods that are none of these" in said["note"]


def test_a_code_no_entry_names_takes_the_residual_rate(world):
    """Schedule II S. No. 639: goods which are not specified in Schedule I, III, IV, V, VI or VII."""
    service, goods = _said("9999999:2800", "8471:2800")
    assert service == {"hsn": "9999999", "rate_bps": 2800, "rates": [], "warning": None, "note": None}, "Chapter 99 is services and is never asked"
    assert "28% is not among the rates" in goods["warning"] and [r["rate_bps"] for r in goods["rates"] if r["reach"] == "is"] == [1800]


def test_a_document_of_the_day_before_is_not_questioned(world):
    (said,) = _said("3305:1200", on=date(2025, 9, 21))
    assert said["rates"] == [] and said["warning"] is None


def test_a_line_at_nil_and_a_line_with_no_rate_are_told_the_rates_and_never_questioned(world):
    """The exempt goods are another notification's and are not held, so nil is never called wrong."""
    nil, bare = _said("3305:0", "3305")
    assert nil["warning"] is None and bare["warning"] is None and [r["rate_bps"] for r in bare["rates"]] == [500, 1800]


# ── when it is silent ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_one_unchecked_entry_that_could_reach_the_code_silences_it(world):
    """With one entry of a code unread the list cannot say that a rate is NOT in it."""
    row = next(r for r in world.rows("gst_rate_list") if r["schedule"] == "II" and "3305" in r["code_prefixes"])
    row["checked_at"] = None
    assert _said("3305:1200")[0]["warning"] is None and _said("7113:1200")[0]["warning"]
    next(r for r in world.rows("gst_rate_list") if r["serial_no"] == "639")["checked_at"] = None
    assert _said("7113:1200")[0]["warning"] is None, "the residual entry reaches every code"


def test_a_list_with_nothing_checked_reads_no_entries(world, monkeypatch):
    for r in world.rows("gst_rate_list"):
        r["checked_at"] = None
    assert _said("3305:1200")[0]["rates"] == []
    monkeypatch.setattr(svc, "fetch_all", lambda *a, **k: pytest.fail("the entries were read though nothing is checked"))
    _said("3305:1200")


# ── the catalogue and the library ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_clients_products_at_an_ended_rate_are_listed_and_not_changed(world):
    for i, (code, bps, active, client) in enumerate([("3305", 1200, True, CLIENT), ("3305", 500, True, CLIENT), ("3305", 1200, False, CLIENT), ("3305", 1200, True, "client-2"),
                                                     ("998212", 1200, True, CLIENT), (None, 1200, True, CLIENT)]):
        world.seed("service_catalogue", {"id": f"p{i}", "firm_id": FIRM, "client_id": client, "hsn_sac": code, "gst_rate_bps": bps, "is_active": active})
    got = catalogue.rates_out_of_date(client_id=CLIENT, current_user=PARTNER)["data"]["rows"]
    assert [r["id"] for r in got] == ["p0"] and "12% is not among the rates" in got[0]["warning"]
    assert world.rows("service_catalogue")[0]["gst_rate_bps"] == 1200


def test_the_firms_code_library_is_asked_the_same_and_only_its_own(world):
    for i, (firm, pct) in enumerate([(FIRM, 28.0), (FIRM, 18.0), ("firm-2", 28.0), (FIRM, None)]):
        world.seed("firm_hsn_library", {"id": f"c{i}", "firm_id": firm, "hsn_code": "3305", "gst_rate_pct": pct, "is_active": True})
    assert [r["id"] for r in library.library_rates_out_of_date(current_user=PARTNER)["data"]["rows"]] == ["c0"]


# ── the person who checks it ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _entry(world, schedule="IV", serial="10") -> dict:
    return next(r for r in world.rows("gst_rate_list") if (r["schedule"], r["serial_no"]) == (schedule, serial))


def test_a_tick_names_who_and_when_and_can_be_taken_off(world):
    platform.mark_entries(platform.MarkIn(ids=["IV-10"], checked=False), admin=ADMIN)
    assert (_entry(world)["checked_at"], _entry(world)["checked_by_email"]) == (None, None)
    platform.mark_entries(platform.MarkIn(ids=["IV-10"], checked=True), admin=ADMIN)
    assert _entry(world)["checked_at"] and _entry(world)["checked_by_email"] == ADMIN["email"]
    assert [a["action"] for a in world.rows("platform_audit")] == ["platform_gst_rates_unchecked", "platform_gst_rates_checked"]


def test_an_entry_with_an_open_point_is_not_ticked_until_it_is_settled(world):
    row = _entry(world)
    row.update(open_point="A later notification has not been read.", checked_at=None, checked_by_email=None)
    with pytest.raises(HTTPException) as e:
        platform.mark_entries(platform.MarkIn(ids=["IV-10", "II-639"], checked=True), admin=ADMIN)
    assert e.value.status_code == 422 and "Schedule IV S. No. 10 still has an open point" in e.value.detail
    platform.settle_entry("IV-10", admin=ADMIN)
    assert row["open_point"] is None and row["checked_at"] is None, "settling is not checking"


def test_a_rate_that_ends_gets_its_last_day_and_stops_there(world):
    platform.end_entry("IV-10", platform.EndIn(last_day=date(2026, 1, 31)), admin=ADMIN)
    assert _said("7113:300", on=date(2026, 1, 31))[0]["note"] is None
    assert [r["rate_bps"] for r in _said("7113:300", on=date(2026, 2, 1))[0]["rates"]] == [1800], "the residual rate is what is left"
    with pytest.raises(HTTPException) as e:
        platform.end_entry("IV-10", platform.EndIn(last_day=date(2025, 9, 21)), admin=ADMIN)
    assert e.value.status_code == 422


_NEW = {"notification_no": "19/2025-Central Tax (Rate)", "notification_date": date(2025, 12, 31), "schedule": "III", "serial_no": "14", "codes": "2106 90 20",
        "description": "Pan masala", "rate_bps": 4000, "effective_from": date(2026, 2, 1)}


def test_an_added_entry_names_its_notification_and_waits_for_its_tick(world):
    platform.add_entry(platform.EntryIn(**_NEW), admin=ADMIN)
    row = next(r for r in world.rows("gst_rate_list") if r["notification_no"].startswith("19/"))
    assert (row["code_prefixes"], row["lookup_keys"], row.get("checked_at"), row["added_by_email"]) == (["21069020"], ["21"], None, ADMIN["email"])
    with pytest.raises(HTTPException) as e:
        platform.add_entry(platform.EntryIn(**_NEW), admin=ADMIN)
    assert e.value.status_code == 409


@pytest.mark.parametrize("change, says", [
    ({"notification_no": "a circular I read"}, "Name the notification"), ({"codes": "pan masala"}, "Give the codes"),
    ({"effective_from": date(2025, 12, 30)}, "before the notification"),
])
def test_an_entry_with_no_notification_or_no_code_is_refused(world, change, says):
    with pytest.raises(HTTPException) as e:
        platform.add_entry(platform.EntryIn(**{**_NEW, **change}), admin=ADMIN)
    assert e.value.status_code == 422 and says in e.value.detail


def test_only_an_entry_a_person_typed_and_nobody_checked_can_be_removed(world):
    platform.add_entry(platform.EntryIn(**_NEW), admin=ADMIN)
    added = next(r for r in world.rows("gst_rate_list") if r["notification_no"].startswith("19/"))
    platform.remove_entry(added["id"], admin=ADMIN)
    with pytest.raises(HTTPException) as e:
        platform.remove_entry("IV-10", admin=ADMIN)
    assert e.value.status_code == 409 and _entry(world)


def test_the_page_puts_what_reaches_every_code_first_and_counts_the_whole_list(world):
    got = platform.list_entries(state=None, schedule=None, code=None, page=1, _admin=ADMIN)["data"]
    assert got["rows"][0]["any_chapter"] and len(got["rows"]) == 25 and got["total"] == sum(got["counts"].values()) > 25
    assert [n["notification_no"] for n in got["unread_later"]] == ["19/2025-Central Tax (Rate)", "1/2026-Central Tax (Rate)", "2/2026-Central Tax (Rate)"]
    assert {r["serial_no"] for r in platform.list_entries(state=None, schedule="IV", code="7113", page=1, _admin=ADMIN)["data"]["rows"]} == {"10"}


def test_every_platform_route_is_behind_the_platform_locks():
    from core.platform_auth import require_platform_admin
    for route in platform.router.routes:
        assert require_platform_admin in {d.call for d in route.dependant.dependencies}, route.path


def test_no_tax_is_worked_from_the_list():
    """Who may read it: the two screens' routes, the catalogue's and library's check, and the administration page. A calculation is on no such list."""
    from pathlib import Path
    api = Path(__file__).resolve().parents[1]
    readers = {p.relative_to(api).as_posix() for d in ("routers", "services", "domain") for p in (api / d).rglob("*.py")
               if "gst_rate_list_service" in p.read_text(encoding="utf-8") or "import rate_list" in p.read_text(encoding="utf-8")}
    assert readers == {"routers/hsn.py", "routers/firm_hsn_library.py", "routers/service_catalogue.py", "routers/platform_rate_list.py", "services/gst_rate_list_service.py"}
