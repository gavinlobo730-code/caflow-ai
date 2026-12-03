"""/health and /ready answer a HEAD request with the status a GET gets (3-12-2026, POST-B-050).

The owner's uptime monitor (UptimeRobot, free plan) checks with HEAD and the plan does not let the method be changed. A FastAPI
route declared with `@app.get` refuses HEAD with 405 Method Not Allowed, so the monitor would have reported a healthy server as
down every five minutes. Both probes are declared for GET and HEAD now. What is pinned:
  * HEAD gets the same status as GET on each probe, so a 503 from /ready (the database unreachable) is still a 503 to the
    monitor, and a 200 is a 200;
  * a HEAD answer carries no body;
  * nothing else changed method: every other GET route still answers HEAD with 405, so this is a decision about two probes and
    not a quiet change to the whole API.
"""
from __future__ import annotations

import logging

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import main

PROBES = ("/health", "/ready")


@pytest.fixture(scope="module")
def client():
    logging.disable(logging.CRITICAL)
    try:
        yield TestClient(main.app)
    finally:
        logging.disable(logging.NOTSET)


@pytest.mark.parametrize("path", PROBES)
def test_a_head_request_gets_the_status_a_get_gets(client, path):
    got, head = client.get(path), client.head(path)
    assert head.status_code != 405, f"{path} refuses HEAD, which the uptime monitor reads as down"
    assert head.status_code == got.status_code
    assert head.content == b""


def test_only_the_two_probes_were_given_head():
    with_head = sorted(r.path for r in main.app.routes
                       if isinstance(r, APIRoute) and "HEAD" in r.methods)
    assert with_head == sorted(PROBES)
