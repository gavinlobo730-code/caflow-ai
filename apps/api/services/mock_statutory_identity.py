"""The client's statutory registrations (`client_statutory_identity`) in mock mode, which has no database: one dict, keyed by
(firm id, client id). It sits here so the payroll router that writes it and the services that read a TAN out of it hold the same object."""
from __future__ import annotations

MOCK_IDENTITY: dict[tuple, dict] = {}
