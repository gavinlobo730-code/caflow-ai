"""The reporting engine for one caller, with the caller's scope built into its source (ACC-17).

It lived in `routers/accounting._reporting_service`, and a caller outside the routers (the books brief the client AI is given,
POST-A-677) would have had to import a router to reach it. It is here now, below the routers; `routers/accounting` asks this
function, so the one rule (a Partner reads every client, everyone else the clients they may read, and an EMPTY set means none)
has one implementation.
"""
from __future__ import annotations

import os
from typing import Optional

from core.authz import effective_client_ids
from domain.reporting import ReportingService, SupabaseLedgerSource, mock_ledger_source


def scoped_reporting_service(current_user: Optional[dict] = None) -> ReportingService:
    """Trial balance, profit and loss and balance sheet over the production ledger when Supabase is configured, else the
    in-memory seed. `current_user` is optional only so a job can build an unscoped engine on purpose; a request passes it."""
    allowed = effective_client_ids(current_user) if current_user else None
    if os.environ.get("SUPABASE_URL"):
        from core.supabase_client import get_supabase
        return ReportingService(SupabaseLedgerSource(get_supabase(), allowed))
    return ReportingService(mock_ledger_source(allowed))
