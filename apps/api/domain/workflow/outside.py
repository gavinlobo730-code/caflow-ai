"""What the engine asks the rest of the product to do for a run: a step that writes to the client, and a check that reads a live fact (POST-A-204).

The engine is domain code and may not import a service (`tests/test_the_layers_import_downward_only.py`), so the service that can do these registers them here
when it is imported (`services/workflow_actions`), and each place that runs workflows imports it. A step whose function was never registered FAILS, by name: it
is not passed over, which is how the old engine reported work nobody had done."""
from __future__ import annotations

from typing import Callable

#: action type -> (firm_id, client_id, params, run) -> what the step's log records. `run` is the engine's own view: instance, context, due_day.
ACTIONS: dict[str, Callable[[str, str, dict, dict], dict]] = {}
#: check -> (firm_id, client_id or None, run) -> whether it is true now.
CHECKS: dict[str, Callable[[str, str | None, dict], bool]] = {}
#: action type -> (firm_id, client_id, params, run) -> what a person is shown before anything is done with it (POST-A-051). The run then waits for their answer.
PREPARES: dict[str, Callable[[str, str, dict, dict], dict]] = {}
#: action type -> (firm_id, client_id, params, run, what was approved) -> what the approval did, recorded on the step.
CARRIES: dict[str, Callable[[str, str, dict, dict, dict], dict]] = {}


class NotYet(Exception):
    """A step the AI cannot take this minute (too many requests at once): the run waits and asks again."""
