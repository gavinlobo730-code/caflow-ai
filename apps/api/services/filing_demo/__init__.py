"""Registry of filing-demo flows. See common.py for the rules every flow obeys.

One key per statutory filing that has a route by which software could file it (docs/compliance/09): the GST returns, the
return of income, and since 17-12-2026 the e-invoice (IRN) and the e-way bill (POST-A-739). The TDS statement, the PF return, the ESI payment and the MCA forms had walk-throughs until 17-12-2026, when
the owner retired them (POST-A-476): no software can file those, so no simulation of filing them is shown. A flow module exposes
build(db, firm_id, client_id, ref) -> envelope dict; a module that is not yet
built raises ValueError so the endpoint answers honestly instead of 500ing.
"""
from __future__ import annotations

from services.filing_demo import (
    common,  # noqa: F401 — imported so `services.filing_demo.common` is an attribute of the package
    einvoice,
    eway,
    gstr1,
    gstr3b,
    gstr9,
    itr,
)

# flow key → (builder, rbac resource whose `read` the caller must hold).
# The resource keeps a person blocked from GST out of a GST demo, and the
# same for income tax: the demo shows the module's real figures, so it is
# gated like the module.
FLOWS: dict = {
    "gstr1": (gstr1.build, "gst"),
    "gstr3b": (gstr3b.build, "gst"),
    "gstr9": (gstr9.build, "gst"),
    "itr": (itr.build, "income_tax"),
    # The e-invoice (IRN) and the e-way bill: the two outputs software can complete end to end (POST-A-739). Gated like GST.
    "einvoice": (einvoice.build, "gst"),
    "eway": (eway.build, "gst"),
}
