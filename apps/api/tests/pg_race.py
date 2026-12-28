"""One session holds a transaction open while another arrives: how a real-Postgres test knows the first one has got there.

NOT BY GUESSING, AND NOT BY THE TEXT OF THE STATEMENT. The first session is one `psql -c "BEGIN; <take the lock>; SELECT pg_sleep(2); COMMIT;"`, and
`pg_stat_activity.query` shows the WHOLE string from the moment it arrives, so "active, with pg_sleep in its text" is true before the lock has been taken. On a loaded
runner the second session then gets in first and "the second is refused" fails (20-11-2026, and 29-12-2026 on a change that touched no server code). A fixed
`time.sleep(0.4)` is the same guess in another spelling. `wait_event = 'PgSleep'` is the session inside its pause, which it reaches only after the statements before it.
"""
from __future__ import annotations

import subprocess
import time

_ASLEEP = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event = 'PgSleep' AND pid <> pg_backend_pid();"


def wait_until_a_session_sleeps(dsn: str, timeout: float = 30.0) -> None:
    stop = time.monotonic() + timeout
    while time.monotonic() < stop:
        asked = subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-c", _ASLEEP], capture_output=True, text=True)
        if asked.returncode == 0 and asked.stdout.strip() not in ("", "0"):
            return
        time.sleep(0.05)
    raise AssertionError("the first session never reached its pause")
