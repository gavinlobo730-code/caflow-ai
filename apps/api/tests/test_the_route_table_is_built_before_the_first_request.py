"""The route table is built on the boot thread, so the first request after a deploy or a wake-up does not pay for it (POST-A-661).

FastAPI builds each route's matching context on the first match, which with this app's 1,300-odd routes took about four seconds of
the first request (measured 7-12-2026 IST: 3.9 to 4.2 s, then 0.01 s). These hold:
  * in a fresh process, after `core.route_warmup.warm_route_table`, the first request is fast (a fresh process, because this
    suite's app has long since been warmed by earlier tests and would prove nothing);
  * the warm-up walks the table and answers "not found" without reaching a handler;
  * the boot thread does it before anything else, and does not let a failure in it stop the boot.
"""
from __future__ import annotations

import ast
import pathlib
import subprocess
import sys
import textwrap

API = pathlib.Path(__file__).resolve().parents[1]

PROBE = textwrap.dedent("""
    import logging, time
    logging.disable(logging.CRITICAL)
    import main
    from core.route_warmup import warm_route_table
    from fastapi.testclient import TestClient
    status = warm_route_table(main.app)
    client = TestClient(main.app)
    started = time.perf_counter()
    answer = client.get("/health")
    print(status, answer.status_code, round(time.perf_counter() - started, 3))
""")


def test_after_the_warm_up_a_fresh_processs_first_request_is_fast():
    out = subprocess.run([sys.executable, "-c", PROBE], cwd=API, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    status, health, seconds = out.stdout.strip().splitlines()[-1].split()
    assert status == "404" and health == "200"
    assert float(seconds) < 1.0, f"the first request took {seconds} s after the warm-up; it took about 4 s before it"


def test_the_boot_thread_builds_the_table_first_and_survives_a_failure():
    tree = ast.parse((API / "main.py").read_text())
    boot = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_boot_background")
    first_try = next(n for n in boot.body if isinstance(n, ast.Try))
    calls = [c.func.id for c in ast.walk(first_try) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
    assert "warm_route_table" in calls, "the boot thread's first guarded step is the route table"
    assert first_try.handlers, "a failure to build it is logged, not raised"
