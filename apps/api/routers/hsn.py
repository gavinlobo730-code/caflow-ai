"""HSN/SAC smart lookup — search the FIRM'S OWN library (migration 179) merged
with the firm's own usage history (migration 101).

Architecture note (HSN/SAC redesign): this endpoint used to merge in
`public.hsn_master`, a Caflow-shipped global code list. It no longer does —
Caflow does not expose a shared HSN/SAC master to users. `_fetch_library_rows`
below reads only `firm_hsn_library`, so every result this endpoint returns is
a code the firm itself added to its own library. `hsn_master` is retained
elsewhere purely as an internal, non-exposed implementation detail and is not
read by this file.

THE GST RATE LIST IS NOT THAT MASTER COME BACK (POST-B-107, `/rate-list`). It offers no code: the firm still chooses every code from its own
library. It says what a rate notification gives a code the firm already has, each row citing its notification and ticked by a person, as a hint and a
question.

CGST Rule 46(g): HSN/SAC is a mandatory tax-invoice field. This endpoint only
reduces manual entry — the returned rate is a *pre-fill hint*, never used in any
GST or journal computation without the existing CA-review path. The CA can always
override the code, rate, description and unit.
"""
import asyncio
import os
import logging
from datetime import date
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Query
from models.common import api_response
from core.permissions import rbac
from core.authz import assert_client_access
from core.search_text import typed
from domain.gst import cess_in_force
from domain.gst.goods_or_services import kind_word
from services import gst_rate_list_service

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.hsn")

router = APIRouter(prefix="/api/hsn", tags=["hsn"])

def _pct_to_bps(pct) -> Optional[int]:
    """Convert a NUMERIC gst_rate_pct (e.g. 18.00) to integer basis points (1800).
    NULL (multiple/again-review rates) stays None. Integer bps mirrors the history
    table's gst_rate_bps so the frontend can treat every source identically."""
    if pct is None:
        return None
    try:
        return int(round(float(pct) * 100))
    except (TypeError, ValueError):
        # gst_rate_pct is NUMERIC or NULL; anything else is no rate (None), never 0%.
        return None


def _rank_library_rows(term: str, rows: list[dict]) -> list[dict]:
    """Relevance-rank a firm's own library rows for a search term.

    PostgREST can only order by a column, so a query like "audit" returns
    hits in bare hsn_code order — burying the obvious match. We re-rank in
    Python (the candidate set is already capped at limit*3) so the best match
    surfaces first, mirroring how a CA scans a code list:

      0 exact code           (typed "998212" → that code)
      1 code prefix          (typed "9982"  → codes starting 9982)
      2 code substring
      3 description prefix    (typed "audit" → "Auditing …")
      4 description substring (typed "audit" → "Financial auditING services")

    No keyword bucket: unlike the retired global master, a firm's own
    library is small and every row's description was written or chosen by
    the firm itself, so plain code/description matching is enough.

    Ties break by shorter code then code text, EXCEPT a row with a concrete
    GST rate always sorts before a same-bucket row with no rate. Pure +
    deterministic so it is unit-testable without a database.
    """
    t = (term or "").strip().lower()

    def rank(r: dict) -> tuple:
        code = (r.get("hsn_code") or "").lower()
        desc = (r.get("description") or "").lower()
        if code == t:
            bucket = 0
        elif t and code.startswith(t):
            bucket = 1
        elif t and t in code:
            bucket = 2
        elif t and desc.startswith(t):
            bucket = 3
        elif t and t in desc:
            bucket = 4
        else:
            bucket = 5
        has_no_rate = 0 if r.get("gst_rate_pct") is not None else 1
        return (bucket, has_no_rate, len(code), code)

    return sorted(rows, key=rank)


def _coded_rate(asked: str) -> tuple[str, Optional[int]]:
    """"3305:1800" as (code, basis points); a line with no rate yet is a code alone."""
    code, _, bps = asked.partition(":")
    return code, int(bps) if bps.isdigit() else None


@router.get("/rate-list")
def rate_list_says(
    on: Annotated[date, Query(description="The day the rate is asked for: the document's date, or today for an item")],
    line: Annotated[list[str], Query(max_length=200, description="Each line's HSN and, after a colon, its GST rate in basis points: 3305:1800")],
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What the GST rate list says of each code (POST-B-107): the rates the notification in force on the day gives it, each with the notification's
    words, and a sentence where the rate used is none of them. A hint and a question: nothing is changed or refused, and no calculation reads it.
    A code no person has checked the entries of has no rates and no sentence. The rule is `domain/gst/rate_list`."""
    if _USE_MOCK:
        return api_response(True, {"lines": []})
    from core.supabase_client import get_supabase
    said = gst_rate_list_service.asked(get_supabase(), on, [_coded_rate(x) for x in line])
    return api_response(True, {"lines": said})


@router.get("/cess-in-force")
def cess_in_force_notice(
    on: Annotated[date, Query(description="The document's date")],
    hsn: Annotated[list[str], Query(max_length=200, description="The HSN or SAC of each line that carries a cess; blank where it has none")],
    side: Annotated[Literal["sale", "purchase"], Query()] = "sale",
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Whether a document of this date can still carry the compensation cess typed on it (POST-A-764): `{notice}`, null when there is
    nothing to say. The invoice and bill editors ask it while a cess is being typed; the rule and its sentences are
    `domain/gst/cess_in_force`. It reads no row and refuses nothing."""
    return api_response(True, {"notice": cess_in_force.notice(on, hsn, side)})


@router.get("/search")
async def search_hsn(
    q: str = Query("", description="HSN/SAC code or description fragment"),
    type: Optional[str] = Query(None, description="Filter: 'goods' or 'services'"),
    client_id: Optional[str] = Query(None, description="Merge this client's usage history first"),
    limit: int = Query(15, ge=1, le=50),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Search HSN/SAC by code OR description. Results are the firm's own recently/
    frequently used codes first (rate-bearing, from history), then the rest of
    the firm's own library — de-duped by code. Each row carries a pre-fill
    hint: description, GST rate (bps) and unit (UQC)."""
    # hsn_sac_preferences is per-client usage history — when a client_id is
    # supplied this reads that client's book, so it needs the same check as any
    # other client-scoped read (mount-guard-covered; explicit so it is visible).
    # No client_id means a firm-level library search with nothing to check.
    #
    # OUTSIDE the try on purpose: the handler ends in a blanket
    # `except Exception -> api_response(False, ...)`, and HTTPException is an
    # Exception, so a check placed inside would be swallowed into a generic
    # "Unable to search" 200 — the denial silently downgraded to a soft error.
    # Same trap as einvoice.py's IRN routes.
    if client_id:
        assert_client_access(current_user, client_id)

    try:
        term = (q or "").strip()
        like = typed(term)
        if _USE_MOCK:
            return api_response(True, [])

        # Empty query with a client scope = "recent codes" affordance: show the
        # firm's most recently used codes for this client so the picker is useful
        # before the CA types anything. Without a client scope there is nothing to
        # recommend, so stay empty (never full-load the library).
        if not term and not client_id:
            return api_response(True, [])

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id", "")

        def _fetch_history_rows() -> list[dict]:
            if not client_id:
                return []
            hq = (
                db.table("hsn_sac_preferences")
                .select("hsn_sac,sample_description,gst_rate_bps,use_count,last_used_at")
                .eq("firm_id", firm_id)
                .eq("client_id", client_id)
                .order("last_used_at", desc=True)
                .order("use_count", desc=True)
                .limit(limit * 2)
            )
            if term:
                hq = hq.or_(f"hsn_sac.ilike.{like}*,description_key.ilike.*{like}*")
            return hq.execute().data or []

        def _fetch_library_rows() -> list[dict]:
            if not term:
                return []
            lq = (
                db.table("firm_hsn_library")
                .select("hsn_code,description,gst_rate_pct,hsn_type,uqc")
                .eq("firm_id", firm_id)
                .eq("is_active", True)
                .or_(f"hsn_code.ilike.{like}*,description.ilike.*{like}*")
                .order("hsn_code")
                .limit(limit * 3)
            )
            if kind_word(type):
                lq = lq.eq("hsn_type", kind_word(type))
            return lq.execute().data or []

        # The history and library reads are independent — profiling this endpoint
        # showed they ran back-to-back (sequential round trips) even though
        # nothing depends on either's result, which was the dominant cost on the
        # common path: a client with little/no history yet (or any first-time
        # search term) always fell through past the history query to the library
        # query, paying BOTH round trips one after another. Firing them
        # concurrently (each Supabase call is blocking, so each runs in its own
        # thread) roughly halves that latency for the description-typeahead's
        # most frequent case. Trade-off: the library query now always runs even
        # when history alone would have satisfied `limit` — acceptable for a
        # keystroke-driven typeahead, where most requests get superseded by a
        # newer one before their result is even used.
        history_rows, library_rows = await asyncio.gather(
            asyncio.to_thread(_fetch_history_rows),
            asyncio.to_thread(_fetch_library_rows),
        )

        out: list[dict] = []
        seen: set[str] = set()

        # 1) Firm history first — codes the CA actually picked (with the rate
        #    they used), ranked recency-then-frequency. On an empty query this
        #    is the whole result (recent list); with a term it is the matching
        #    history.
        for r in history_rows:
            code = (r.get("hsn_sac") or "").strip()
            if not code or code in seen:
                continue
            seen.add(code)
            n = r.get("use_count") or 1
            out.append({
                "hsn_code":    code,
                "description": r.get("sample_description") or "",
                "gst_rate_bps": r.get("gst_rate_bps"),
                "uqc":         None,
                "hsn_type":    None,
                "source":      "history",
                "reason":      ("Recently used" if not term
                                else f"Used {n} time" + ("s" if n != 1 else "")),
            })
            if len(out) >= limit:
                return api_response(True, out)

        # An empty query never reads the library — recent history is the whole set.
        if not term:
            return api_response(True, out)

        # 2) The firm's own library — code prefix OR description substring, then
        #    relevance-ranked (exact code > prefix > description) since PostgREST
        #    can only pre-sort by hsn_code.
        for r in _rank_library_rows(term, library_rows):
            code = (r.get("hsn_code") or "").strip()
            if not code or code in seen:
                continue
            seen.add(code)
            out.append({
                "hsn_code":    code,
                "description": r.get("description") or "",
                "gst_rate_bps": _pct_to_bps(r.get("gst_rate_pct")),
                "uqc":         r.get("uqc"),
                "hsn_type":    r.get("hsn_type"),
                "source":      "library",
                "reason":      None,
            })
            if len(out) >= limit:
                break

        return api_response(True, out)
    except Exception as e:
        _logger.error("search_hsn: %s", e)
        return api_response(False, None, "Unable to search HSN/SAC. Please try again.")
