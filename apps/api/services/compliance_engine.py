"""The compliance date engine lives in `domain/compliance_engine.py` (POST-A-032, 29-11-2026), and this name is the SAME module.

It moved because five domain modules (the data-protection retention rule, the GST correction window, the credit-note window, the
GSTR-3B computer and the income-tax regime election) needed a due date and had to reach UP into `services` for it, against the
layers contract (`tests/test_the_layers_import_downward_only.py`). The engine is date arithmetic that reads nothing but
`domain.compliance_words` and `core.ist_clock`, so it belongs below the services.

About forty modules and two dozen test files import it by this name, and one test patches a function on it. A copy, or a shim that
re-exported the names, would be a SECOND module: a patch on this name would not reach the code that runs, and a function defined in
one would not be the function in the other. So this file replaces itself in `sys.modules` with the domain module, and
`services.compliance_engine` and `domain.compliance_engine` are one object (a test holds that). New code imports the domain name.
"""
import sys
from typing import TYPE_CHECKING

from domain import compliance_engine as _engine

if TYPE_CHECKING:                                       # the type checker reads the file and not `sys.modules`: it is told what the name holds
    from domain.compliance_engine import *  # noqa: F403

sys.modules[__name__] = _engine
