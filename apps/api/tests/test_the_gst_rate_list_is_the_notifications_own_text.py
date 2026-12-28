"""The GST rate list is Notification 9/2025-Central Tax (Rate), read off its stored text (POST-B-107, migration 976).

No rate in it was typed. These tests read the text again and hold: no word of the seven schedules was lost or put in the wrong entry, the serial
numbers run without a gap, and the migration carries exactly what the reader reads. The whole rate is twice the central tax the Schedule's heading states.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from domain.gst import rate_list as rule
from scripts import read_gst_rate_schedules as reader

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "976_a_list_of_gst_rates_that_only_a_checked_row_speaks_from.sql"

#: The central tax each Schedule states in the notification's first paragraph, and how many entries it has.
SCHEDULES = {"I": ("2.5", 516), "II": ("9", 640), "III": ("20", 13), "IV": ("1.5", 15), "V": ("0.125", 3), "VI": ("0.75", 2), "VII": ("14", 6)}


@pytest.fixture(scope="module")
def rows():
    return reader.rows()


def _seeded() -> list[tuple]:
    """The rows of the migration's INSERT, read back from its SQL."""
    sql = MIGRATION.read_text(encoding="utf-8")
    body = sql[sql.index("INSERT INTO _rate_rows"):]
    q = r"'((?:[^']|'')*)'"
    found = re.findall(rf"^\({q},{q},(\d+),{q},{q},{q},(true|false),{q}\)[,;]$", body, re.M)
    return [tuple(v.replace("''", "'") for v in f) for f in found]


def test_every_entry_of_every_schedule_is_read_and_none_twice(rows):
    for schedule, (cgst, count) in SCHEDULES.items():
        mine = [r for r in rows if r["schedule"] == schedule]
        assert [r["serial_no"] for r in mine] == [str(n) for n in range(1, count + 1)], schedule
        assert {r["cgst_percent"] for r in mine} == {cgst}
    assert len(rows) == 1195


def test_the_first_paragraph_states_the_same_seven_rates():
    text = " ".join(reader.TEXT.read_text(encoding="utf-8").split())
    for schedule, (cgst, _) in SCHEDULES.items():
        assert f"{cgst} per cent. in respect of goods specified in Schedule {schedule}" in text


def test_no_word_of_an_entry_is_lost_or_moved_to_another(rows):
    for (schedule, _, lines), row in zip(reader.raw_entries(), rows, strict=True):
        printed = Counter(re.sub(r"^\s*\d+\.", "", " ".join(lines), count=1).split())
        assert printed == Counter(f"{row['codes']} {row['description']}".split()), (schedule, row["serial_no"])


def test_the_migration_holds_what_the_reader_reads(rows):
    want = []
    for r in rows:
        read = rule.codes_read(r["codes"])
        want.append((r["schedule"], r["serial_no"], str(round(float(r["cgst_percent"]) * 200)), r["codes"], "{" + ",".join(read.prefixes) + "}",
                     "{" + ",".join(read.exceptions) + "}", str(read.any_chapter).lower(), r["description"]))
    assert _seeded() == want


def test_every_code_is_a_code_and_every_entry_reaches_one(rows):
    for r in rows:
        read = rule.codes_read(r["codes"])
        assert read.any_chapter or read.prefixes, r
        assert all(len(c) in (2, 4, 6, 8) for c in read.prefixes + read.exceptions), r


@pytest.mark.parametrize("column, prefixes, exceptions, anywhere", [
    ("0101 21 00, 0101 29", ("01012100", "010129"), (), False),
    ("5004 to 5006", ("5004", "5005", "5006"), (), False),
    ("2515 [Except 2515 12 20, 2515 12 90] or 6802", ("2515", "6802"), ("25151220", "25151290"), False),
    ("9603 [other than 9603 10 00 and 9603 21 00]", ("9603",), ("96031000", "96032100"), False),
    ("2711 12 00 2711 13 00, 2711 19 10", ("27111200", "27111300", "27111910"), (), False),
    ("1701 or1702", ("1701", "1702"), (), False),
    ("30 or any Chapter", ("30",), (), True),
    ("Any Chapter", (), (), True),
    ("goods of every kind", (), (), False),
])
def test_a_column_of_codes_is_read_as_the_notification_prints_it(column, prefixes, exceptions, anywhere):
    assert rule.codes_read(column) == rule.Codes(prefixes, exceptions, anywhere)


def test_a_code_the_entry_leaves_out_is_not_reached_by_it():
    codes = rule.Codes(("8703",), ("87031010",), False)
    assert [rule.reach(codes, c) for c in ("87032291", "8703", "87031010", "8704")] == ["is", "is", None, None]
