"""A client's GST returns, one module per part of the work. `routers/gst_workspace.py` reads the request, asks who may, calls one of these and wraps the answer.

    return_desk           what every return shares: who may see it, who writes it, its window and its due day
    gstr1_desk            GSTR-1 kept, built, approved and recorded as filed
    gstr3b_desk           GSTR-3B the same, and worked again from the books
    return_state          a saved return against the books as they stand, and one deleted
    portal_credit         GSTR-2B: read, reconciled with the bills, and the IMS worksheet
    small_returns         the IFF, CMP-08, GSTR-8 and GSTR-4
    annual_desk           GSTR-9 and GSTR-9C
    credit_reversals      credit that must be given back, reclaimed or has lapsed
"""
