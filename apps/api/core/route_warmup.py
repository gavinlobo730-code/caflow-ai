"""The route table is built on the boot thread, before the first request needs it (POST-A-661).

WHAT WAS WRONG
    FastAPI builds each route's matching context lazily, the first time a request is matched against the table, and with about
    1,330 routes that took about four seconds of one request: measured on 7-12-2026 (IST) with the app's own test client, the
    first request took 3.9 to 4.2 seconds and the next ones 0.01. In production the first request after a deploy or a free-tier
    wake-up is Render's /health check, so a person rarely met it, but on a slow instance it added to the wake time that the robots
    and the keep-awake pings already wait out, and a CA's first click after a wake could be the one that paid it.

WHAT THIS DOES
    One synthetic request for a path no route matches is handed straight to the app's ROUTER (not through the middleware, so
    nothing is logged, counted or rate limited for it), which walks the whole table and builds every context, then answers "not
    found". `main._boot_background` does this first, on the thread uvicorn does not wait for, so binding the port and answering
    /health are not delayed (`tests/test_health_answers_before_the_slow_boot.py` holds that). FastAPI builds the table under its
    own lock, so a real request that arrives meanwhile waits for the same build rather than starting a second one, and a request
    after it finds the table ready. It reads nothing, writes nothing and reaches no database.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional

_logger = logging.getLogger("caflow.route_warmup")

#: A path no route answers, so the walk visits every route and touches no handler.
WARM_UP_PATH = "/__route-table-warm-up__"


def _scope(app: Any) -> dict:
    return {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
            "path": WARM_UP_PATH, "raw_path": WARM_UP_PATH.encode(), "root_path": "", "query_string": b"", "headers": [],
            "client": ("127.0.0.1", 0), "server": ("127.0.0.1", 80), "app": app}


def warm_route_table(app: Any) -> Optional[int]:
    """Match one synthetic request against the whole table, so every route's context is built now. Returns the status the router
    answered (404 when it walked the table and found nothing, which is the point), or None if it answered nothing at all."""
    from starlette.exceptions import HTTPException as StarletteHTTPException

    answered: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        answered.append(message)

    async def walk() -> Optional[int]:
        try:
            await app.router(_scope(app), receive, send)
        except StarletteHTTPException as exc:      # the router's own "not found", raised where the scope names the app
            return exc.status_code
        return answered[0].get("status") if answered else None

    started = time.perf_counter()
    status = asyncio.run(walk())
    _logger.info("route table built before the first request: %d routes in %.2f s", len(app.routes), time.perf_counter() - started)
    return status
