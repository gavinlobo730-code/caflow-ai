"""GST returns built from posted documents and never from figures a person types. `routers/gst.py` reads the request, asks who may, calls one of these and wraps the
answer; `services/gst_workspace/` asks the same functions when it keeps what they build.

    books_registration    which registration a request is for
    books_returns         GSTR-1 and GSTR-3B built from the books, and the documents behind one figure
    books_checks          a transaction's GSTN category, and the period's e-invoice records against the return
"""
