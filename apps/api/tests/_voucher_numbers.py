"""The voucher number migration 863's trigger gives each entry of a seeded list, worked out here so a parity test can put it on the Python side.

It counts, in the order the rows are inserted, one series per client, financial year and kind; `test_863_*_pg.py` is where the rule itself is
proven. Every entry these seeds hold is of type "Journal"."""
from __future__ import annotations

import dataclasses
from collections import Counter
from datetime import date

from core.ist_clock import ist_fy_label
from domain.accounting import journal_source as JS

_OWN_NUMBER = {JS.SALES_INVOICE, JS.CREDIT_NOTE, JS.SALES_DEBIT_NOTE, JS.PURCHASE_BILL, JS.DEBIT_NOTE, JS.PURCHASE_CREDIT_NOTE}


def numbered(entries: list, drafts: set = frozenset()) -> list:
    """`entries` with `voucher_no` set, `drafts` being the ids of those not posted."""
    last: Counter = Counter()
    out = []
    for e in entries:
        voucher = None
        if e.id not in drafts and e.source_type not in _OWN_NUMBER:
            series = f"JV/{ist_fy_label(date.fromisoformat(e.entry_date))[2:]}"
            last[(e.client_id, series)] += 1
            voucher = f"{series}/{last[(e.client_id, series)]:04d}"
        out.append(dataclasses.replace(e, voucher_no=voucher))
    return out
