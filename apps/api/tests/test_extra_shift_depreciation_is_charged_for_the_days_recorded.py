"""Extra shift depreciation (Schedule II Part C Note 6, POST-A-597): 50% more for a day on double shift, 100% more for a day on triple shift, on the
classes the Schedule does not mark NESD, for the days somebody recorded.

WHAT WAS MISSING. A machine worked two shifts was charged as if it worked one. Nothing said which class of Schedule II an asset is, and the product's
own category holds classes that are marked NESD, so the class is asked and never assumed.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.fixed_asset_shift_days as door
import routers.fixed_assets as fa
import services.phase2_journal_service as pjs
from domain.fixed_assets import extra_shift as xs
from models.accounting import DisposalIn, FixedAssetUpdateIn
from tests.e2e_harness import FakeDB, wire_e2e, seed_standard_coa

SCHEDULE_II = Path(__file__).resolve().parents[3] / "docs/compliance/sources/companies-act/companies-act-2013-schedule-ii.txt"
FIRM, CLIENT = "FIRM-A", "CLI"
CALLER = {"firm_id": FIRM, "id": "u-int", "auth_user_id": "auth", "email": "ca@f.test", "role": "Partner"}
LAKH = 1_00_000_00
MONTH = 10_000_00          # Rs 12,00,000 over ten years on the straight line


# ── the classes are the Schedule's own ───────────────────────────────────────

def _plant_and_machinery() -> str:
    """Item IV of Part C as printed, on one line, without the page's own marks."""
    text = SCHEDULE_II.read_text(encoding="utf-8")
    start = text.index("General rate applicable to plant and machinery")
    return re.sub(r"\s+", " ", text[start:text.index("V.    Furniture and fittings", start)])


@pytest.mark.parametrize("said, nesd", [
    ("Plant and Machinery other than continuous process plant not", False), ("Cinematograph films", False),
    ("Projecting equipment for exhibition of films", False), ("Sinter Plant", False), ("Blast Furnace", False), ("Coke ovens", False),
    ("Rolling mill in steel plant", False), ("Basic oxygen Furnace Converter", False), ("Roll Grinder", False), ("Soaking Pit", False),
    ("Annealing Furnace", False), ("Rolling Mills", False), ("Surface Miner, Ripper Dozer", False), ("Concreting, Crushing, Piling Equipments", False),
    ("Heavy Lift Equipments", False), ("Earth-moving equipments", False),
    ("Metal pot line", True), ("Digester Section", True), ("Copper refining plant", True), ("Transmission line, Tunneling Equipments", True),
    ("Float Glass Melting Furnaces", True), ("Plant and Machinery used in salt works", True)])
def test_a_class_is_listed_where_the_schedule_does_not_mark_it_nesd(said, nesd):
    text = _plant_and_machinery()
    after = text[text.index(said):]
    own = re.split(r"(?<!NESD\])\s(?:\d+\.|\[?\([a-l]\))\s", after, maxsplit=1)[0]
    assert ("[NESD]" in own) is nesd, own


def test_no_class_the_schedule_marks_nesd_is_offered():
    labels = " ".join(c.label.lower() for c in xs.CLASSES)
    for never in ("telecommunication", "refiner", "power", "medical", "pharmaceutical", "salt", "float glass", "mould", "continuous process plant for"):
        assert never not in labels
    assert len({c.key for c in xs.CLASSES}) == len(xs.CLASSES) == 17
    assert all(re.fullmatch(r"[a-z_]{3,40}", c.key) for c in xs.CLASSES), "the key the database's check allows"


# ── the arithmetic ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("double, triple, added", [(0, 0, 0), (30, 0, MONTH // 2), (0, 30, MONTH), (10, 5, MONTH * (50 * 10 + 100 * 5) // (100 * 30))])
def test_a_double_shift_day_adds_half_and_a_triple_shift_day_the_whole(double, triple, added):
    assert xs.uplift(MONTH, 30, xs.ShiftDays(double, triple)) == added


def test_the_words_name_each_shift():
    assert xs.ShiftDays(1, 0).words() == "1 day on double shift"
    assert xs.ShiftDays(8, 2).words() == "8 days on double shift and 2 days on triple shift"


# ── what is posted ───────────────────────────────────────────────────────────

@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [fa, pjs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2025-04-01"})
    seed_standard_coa(d, FIRM, CLIENT)
    for name in ("Plant & Machinery", "Accumulated Depreciation", "Depreciation Expense", "Profit on Asset Disposal", "Loss on Asset Disposal"):
        d.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "system_account_key": None, "account_name": name, "is_active": True})
    monkeypatch.setattr(fa, "_db", lambda: d)
    monkeypatch.setattr(door, "_db", lambda: d)
    monkeypatch.setattr(fa.timeline_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(fa.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(fa.period_lock_service, "assert_open", lambda *a, **k: None)
    return d


def _press(db, **kw):
    row = {"firm_id": FIRM, "client_id": CLIENT, "asset_name": "Press", "asset_code": "PR-1", "asset_category": "Plant & Machinery",
           "is_disposed": False, "purchase_date": "2025-04-01", "purchase_cost_paise": 12 * LAKH, "salvage_value_paise": 0, "useful_life_years": 10,
           "depreciation_method": "SL", "accumulated_depreciation_paise": 0, "depreciation_posted_through": None, "extra_shift_class": "general",
           "disposal_day_counted": None, "deleted_at": None, "notes": None}
    row.update(kw)
    return db.seed("fixed_assets", row)


def _worked(db, asset, month, double=0, triple=0):
    db.seed("fixed_asset_shift_days", {"firm_id": FIRM, "client_id": CLIENT, "asset_id": asset["id"], "month_start": f"{month}-01",
                                       "double_days": double, "triple_days": triple})


def test_a_month_is_posted_with_its_shift_days_and_says_so(db):
    asset = _press(db)
    _worked(db, asset, "2025-04", double=15)
    out = fa._post_one_month(db, asset, "2025-04", FIRM)
    assert out["depreciation_paise"] == MONTH + MONTH // 4 and out["extra_shift"] == "15 days on double shift"
    entry = next(e for e in db.rows("journal_entries") if e["id"] == out["journal_entry_id"])
    assert entry["narration"] == "Depreciation on Press for 2025-04, including extra shift depreciation for 15 days on double shift"
    plain = fa._post_one_month(db, asset, "2025-05", FIRM)
    assert plain["depreciation_paise"] == MONTH and plain["extra_shift"] is None


def test_days_recorded_on_an_asset_with_no_class_charge_nothing(db):
    asset = _press(db, extra_shift_class=None)
    _worked(db, asset, "2025-04", double=15)
    assert fa._post_one_month(db, asset, "2025-04", FIRM)["depreciation_paise"] == MONTH


def test_a_shift_never_takes_an_asset_below_its_residual_and_the_months_after_are_passed(db):
    left = 8_000_00                                    # of a year whose figure is Rs 75,000, so October alone is Rs 6,250 and Rs 12,500 on triple shift
    asset = _press(db, purchase_date="2016-04-01", accumulated_depreciation_paise=12 * LAKH - left, depreciation_posted_through="2025-09-30",
                   depreciation_fy="2025-26", depreciation_fy_start_accum_paise=12 * LAKH - 75_000_00)
    _worked(db, asset, "2025-10", triple=31)
    assert fa._post_one_month(db, asset, "2025-10", FIRM)["depreciation_paise"] == left
    after = fa._post_one_month(db, asset, "2025-11", FIRM)
    assert after["passed"] is True and after["depreciation_paise"] == 0
    fa.reverse_depreciation(asset["id"], "2025-11", current_user=CALLER)
    fa.reverse_depreciation(asset["id"], "2025-10", current_user=CALLER)
    row = next(a for a in db.rows("fixed_assets") if a["id"] == asset["id"])
    assert row["accumulated_depreciation_paise"] == 12 * LAKH - left


def test_the_projection_charges_the_recorded_months_as_the_posting_will(db):
    asset = _press(db, purchase_date="2025-05-10")
    days = {"2025-05": xs.ShiftDays(double=10), "2025-06": xs.ShiftDays(triple=30)}
    for month, d in days.items():
        _worked(db, asset, month, d.double, d.triple)
    got = fa.project_remaining_life(dict(asset), "2025-05", shift_days=days)
    assert got == fa.project_remaining_life(dict(asset), "2025-05", shift_days=days, _every_month=True)
    first = got["years"][0]
    posted = sum(fa._post_one_month(db, asset, m, FIRM)["depreciation_paise"]
                 for m in [f"2025-{m:02d}" for m in range(5, 13)] + ["2026-01", "2026-02", "2026-03"])
    assert posted == first["charge_paise"] == MONTH * 22 // 31 + MONTH * 500 // 3100 + 2 * MONTH + 9 * MONTH


def test_the_month_of_a_sale_charges_its_shift_days(db):
    asset = _press(db, accumulated_depreciation_paise=MONTH, depreciation_posted_through="2025-04-30")
    _worked(db, asset, "2025-05", double=6)
    out = fa.dispose_asset(asset["id"], DisposalIn(disposal_date="2025-05-20", sale_proceeds_paise=LAKH, disposal_day_counted=True), CALLER)["data"]
    assert out["depreciation_to_the_sale"]["depreciation_paise"] == MONTH * 20 // 31 + MONTH * 50 * 6 // (100 * 31)
    late = _press(db, asset_code="PR-2", accumulated_depreciation_paise=MONTH, depreciation_posted_through="2025-04-30")
    _worked(db, late, "2025-05", double=21)
    with pytest.raises(HTTPException, match="the asset was held for 20 days of it"):
        fa.dispose_asset(late["id"], DisposalIn(disposal_date="2025-05-20", disposal_day_counted=True), CALLER)


# ── saying which class it is ─────────────────────────────────────────────────

def _correct(asset, **changes):
    return fa.correct_asset(asset["id"], FixedAssetUpdateIn(**changes), CALLER)


def test_a_class_is_one_of_the_list_and_only_plant_and_machinery_has_one(db):
    asset = _press(db, extra_shift_class=None)
    _correct(asset, extra_shift_class="steel_blast_furnace")
    assert next(a for a in db.rows("fixed_assets") if a["id"] == asset["id"])["extra_shift_class"] == "steel_blast_furnace"
    with pytest.raises(HTTPException, match="Choose the class from the list"):
        _correct(asset, extra_shift_class="telecom_towers")
    van = _press(db, asset_code="V-1", asset_category="Vehicles", extra_shift_class=None)
    with pytest.raises(HTTPException, match="is for plant and machinery alone"):
        _correct(van, extra_shift_class="general")
    with pytest.raises(HTTPException, match="is for plant and machinery alone"):
        _correct(asset, asset_category="Vehicles")


def test_a_class_is_not_taken_away_from_under_days_still_to_be_charged(db):
    asset = _press(db, depreciation_posted_through="2025-04-30", accumulated_depreciation_paise=MONTH)
    _worked(db, asset, "2025-04", double=3)
    _worked(db, asset, "2025-05", double=3)
    with pytest.raises(HTTPException, match="recorded for May 2025, not charged yet"):
        _correct(asset, extra_shift_class=None)
    db.rows("fixed_asset_shift_days").pop()
    _correct(asset, extra_shift_class=None)


# ── the screen's own answer ──────────────────────────────────────────────────

def test_the_answer_lists_the_open_months_the_classes_and_what_is_recorded(db, monkeypatch):
    monkeypatch.setattr(door, "ist_today", lambda: __import__("datetime").date(2025, 7, 4))
    asset = _press(db, depreciation_posted_through="2025-04-30", accumulated_depreciation_paise=MONTH)
    _worked(db, asset, "2025-04", double=3)
    _worked(db, asset, "2025-06", triple=2)
    got = door.asset_shift_days(asset["id"], CALLER)["data"]
    assert got["months_open"] == ["2025-07", "2025-06", "2025-05"] and got["bears_it"] is True and len(got["classes"]) == 17
    assert got["recorded"] == [
        {"month": "2025-06", "double_days": 0, "triple_days": 2, "charged": False, "days_in_month": 30},
        {"month": "2025-04", "double_days": 3, "triple_days": 0, "charged": True, "days_in_month": 30}]
    assert door.asset_shift_days(_press(db, asset_code="S", is_disposed=True)["id"], CALLER)["data"]["months_open"] == []


@pytest.mark.parametrize("asked", [door.asset_shift_days, lambda i, u: door.record_shift_days(i, door.ShiftDaysIn(month="2025-05", double_days=1), u)])
def test_an_asset_of_a_client_the_caller_does_not_hold_is_not_found(db, monkeypatch, asked):
    asset = _press(db)
    monkeypatch.setattr(door, "can_access_client", lambda user, client_id: False)
    for asset_id in (asset["id"], "no-such-asset"):
        with pytest.raises(HTTPException) as refused:
            asked(asset_id, {**CALLER, "role": "Manager"})
        assert (refused.value.status_code, refused.value.detail) == (404, "Asset not found")


def test_the_days_are_read_with_the_servers_own_client(db, monkeypatch):
    """Migration 866 gives a signed-in session nothing on the table, so a read on the caller's own client would be refused in production."""
    asset = _press(db)
    db.seed("fixed_asset_shift_days", {
        "firm_id": FIRM, "client_id": CLIENT, "asset_id": asset["id"], "month_start": "2025-05-01", "double_days": 3, "triple_days": 0})

    class Caller:
        def table(self, name):
            raise AssertionError(f"{name} read as the caller")
    monkeypatch.setattr(door.shift_days, "privileged_for", lambda d: db)
    assert door.shift_days.of_month(Caller(), asset, "2025-05").double == 3
    assert list(door.shift_days.of_asset(Caller(), asset)) == ["2025-05"]
    assert list(door.shift_days.of_client(Caller(), FIRM, CLIENT)) == [asset["id"]]


def test_recording_goes_through_the_one_function_and_leaves_an_audit_row(db, monkeypatch):
    asset, calls, logged = _press(db), [], []

    class _Rpc:
        def __init__(self, name, args):
            calls.append((name, args))

        def execute(self):
            return None
    monkeypatch.setattr(door.shift_days, "privileged_for", lambda d: type("P", (), {"rpc": staticmethod(_Rpc), "table": staticmethod(d.table)}))
    monkeypatch.setattr(door, "log_event", lambda *a, **k: logged.append((a, k)))
    door.record_shift_days(asset["id"], door.ShiftDaysIn(month="2025-05", double_days=4, triple_days=1), CALLER)
    assert calls == [("record_fixed_asset_shift_days", {
        "p_firm_id": FIRM, "p_client_id": CLIENT, "p_asset_id": asset["id"], "p_month_start": "2025-05-01", "p_double_days": 4, "p_triple_days": 1,
        "p_created_by": "u-int"})]
    assert logged[0][1]["actor_id"] == "auth" and logged[0][1]["new_data"] == {"month": "2025-05", "double_days": 4, "triple_days": 1}


@pytest.mark.parametrize("code, status, detail", [("P0002", 404, "Asset not found"), ("55000", 409, "said"), ("23514", 422, "said")])
def test_a_refusal_of_the_function_is_its_own_sentence(db, monkeypatch, code, status, detail):
    class Refused(Exception):
        def __init__(self):
            super().__init__({"code": code, "message": "said"})
            self.code, self.message = code, "said"

    class _Rpc:
        def __init__(self, *a):
            pass

        def execute(self):
            raise Refused()
    monkeypatch.setattr(door.shift_days, "privileged_for", lambda d: type("P", (), {"rpc": staticmethod(_Rpc)}))
    with pytest.raises(HTTPException) as refused:
        door.shift_days.record(db, FIRM, CLIENT, "a", "2025-05", xs.ShiftDays(1), None)
    assert (refused.value.status_code, refused.value.detail) == (status, detail)
