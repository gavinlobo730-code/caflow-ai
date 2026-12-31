"""The secret an outside scheduler calls with: whether this deployment has one, and what it is."""
from __future__ import annotations

import os

#: `openssl rand -hex 32` is 64 characters; anything under half of that is refused.
MIN_TOKEN_LENGTH = 32


def _configured_token() -> str:
    # The name is a literal HERE and not TOKEN_ENV: tests/test_render_manifest_matches_code
    # finds a variable by the literal in an os.environ.get call, and a read it cannot see is a
    # declaration it reports as dead.
    return os.environ.get("SCHEDULER_TRIGGER_TOKEN", "").strip()


def token_configured() -> bool:
    """Whether this deployment can accept the external trigger at all. A boolean and
    nothing about the value: `GET /api/scheduler/status` serves it, so a Partner can
    see that the human step was done without ever being shown the secret."""
    return len(_configured_token()) >= MIN_TOKEN_LENGTH
