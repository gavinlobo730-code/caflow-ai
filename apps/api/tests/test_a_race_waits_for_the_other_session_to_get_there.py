"""A real-Postgres race asks the database whether the first session has reached its pause (`tests/pg_race.py`), and guesses in neither of the two old ways.

29-12-2026: a required check failed on a change that only split web screens, because one race waited for the TEXT of the other session's statement, which is there from
the moment it arrives. The same mistake had been corrected in one file on 20-11-2026 and left in two others, and five more slept for a fixed time instead.
"""
import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent
PAUSES = {p.name: p.read_text(encoding="utf-8") for p in sorted(TESTS.glob("test_*_pg.py")) if "pg_sleep(" in p.read_text(encoding="utf-8")}

#: Both sides start together and either may win, so nobody has to have got anywhere first.
STARTED_TOGETHER = {"test_471_a_scheduled_job_is_claimed_before_it_runs_pg.py", "test_472_the_practices_mail_waits_in_an_outbox_pg.py",
                    "test_863_a_voucher_takes_its_number_when_it_is_posted_pg.py"}


def _knows(text: str) -> bool:
    # `wait_event = 'PgSleep'`, the shared helper, or a lock of the holder's own read out of pg_locks.
    return "PgSleep" in text or "wait_until_a_session_sleeps(" in text or "pg_locks" in text


def test_every_race_that_holds_a_transaction_open_knows_when_it_is_open():
    assert len(PAUSES) > 15, "the scan found almost nothing, so it proves nothing"
    assert {n for n, text in PAUSES.items() if not _knows(text)} == STARTED_TOGETHER


def test_no_race_takes_the_text_of_a_statement_for_the_pause_itself():
    said = [n for n, text in PAUSES.items() for m in re.finditer(r"pg_stat_activity(?:(?!\n\n).){0,400}?LIKE '%pg_sleep", text, re.S)
            if "PgSleep" not in text[m.start():m.end() + 200]]
    assert said == []


def test_no_race_sleeps_for_a_fixed_time_after_starting_the_other_session():
    guessed = [f"{n}: {m.group(1)}" for n, text in PAUSES.items() for m in re.finditer(r"\n    time\.sleep\(([0-9.]+)\)\n", text)]
    assert guessed == []
