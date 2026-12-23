"""
The gate in front of every model call: has this firm spent its month? (ai-17)

`domain/ai/budget` is the rule and has no memory. This is the memory it needs to be asked
on the hot path of every model call without a database round trip each time:

  * per firm, the allowance and the month-to-date total are read ONCE a minute (the
    table and one aggregate function, `ai_usage_totals`), and a firm with NO allowance
    set costs one tiny read a minute and nothing else;
  * every attempt the gateway records is ADDED to the cached total at once (`note`), so a
    burst inside one process is counted immediately and not a minute late — the cached
    figure is then replaced by the database's at the next refresh;
  * a Partner changing the allowance drops that firm's entry (`invalidate`), so it takes
    effect on this process at the next call.

IT FAILS OPEN, AND SAYS SO. The AI is an optional helper and the allowance is a cost
guard, not a security control. If the allowance or the total cannot be read — the table
is missing, the database is down, a function is not there — the call goes ahead, a warning
is logged, and the failure is remembered for thirty seconds so a database that is down is
not asked again on every call. The opposite choice would turn an outage of the usage
database into an outage of the assistant for every firm, which is the larger harm.

IT IS PER PROCESS. With one worker (what Render runs today) the count is exact up to the
refresh interval. With several, each counts what it saw until its next refresh, so the
overshoot is bounded by the interval and the number of workers; the database total is
always the authority. `middleware/rate_limit` has the same stated limit.

NOTHING HERE IS A DEFAULT. A firm with no row has no limit; this module never supplies one.

ONE PERSON AND ONE FEATURE MAY HAVE A LIMIT OF THEIR OWN (POST-B-086, migration 878), asked after the firm's and held in the
same entry, and a firm may ask to be told when its use reaches a share of its own limit it names. The notice is raised by
whichever call crosses that level, off the thread that is answering it, and once a month.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Callable, Optional

from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from domain.ai import budget, gateway

_logger = logging.getLogger("caflow.ai.budget")

#: How long a firm's allowance and running total are trusted before they are read again.
TTL_S = 60.0
#: How long a FAILED read is remembered, so a database that is down is not asked again on
#: every call.
UNREADABLE_TTL_S = 30.0

Fetcher = Callable[[str, "budget.Month"], "tuple[budget.Limits, budget.Used]"]
FinerFetcher = Callable[[str, "budget.Month", "budget.Limits"], "budget.Finer"]
Teller = Callable[[str, "budget.Month", str], None]


@dataclass
class _Entry:
    month_key: str
    limits: budget.Limits
    used: budget.Used
    at: float
    readable: bool = True
    finer: "budget.Finer" = budget.Finer()
    finer_readable: bool = True


_lock = threading.Lock()
_cache: dict[str, _Entry] = {}
_fetcher: Optional[Fetcher] = None
_finer_fetcher: Optional[FinerFetcher] = None
_teller: Optional[Teller] = None
#: Raising the notice reads and writes the database, so it is never done on the thread that is answering a person.
_background = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-allowance-notice")


def _clock() -> float:
    return time.monotonic()


def set_fetcher(fn: Optional[Fetcher]) -> None:
    """Replace how the allowance and total are read (tests); None restores the default."""
    global _fetcher
    _fetcher = fn


def set_finer_fetcher(fn: Optional[FinerFetcher]) -> None:
    """Replace how the limits below the firm's own are read (tests); None restores the default."""
    global _finer_fetcher
    _finer_fetcher = fn


def set_teller(fn: Optional[Teller]) -> None:
    """Replace what is done when the firm's use reaches the level it asked to be told at (tests, on the calling thread); None restores the default."""
    global _teller
    _teller = fn


def reset() -> None:
    """Forget every firm. For tests: the cache is process-wide."""
    with _lock:
        _cache.clear()


def invalidate(firm_id: str) -> None:
    """Drop one firm's entry, so the next call reads its allowance afresh."""
    with _lock:
        _cache.pop(firm_id, None)


def default_fetch(firm_id: str, month: "budget.Month") -> "tuple[budget.Limits, budget.Used]":
    """The allowance row, and — only when there is an allowance to measure against — the
    month-to-date totals. Both reads carry the firm; the second is an aggregate, so what
    crosses the wire is two numbers however many calls the month holds."""
    from core.supabase_client import get_service_supabase
    db = get_service_supabase()
    rows = (db.table("ai_firm_budgets")
            .select("monthly_token_limit, monthly_page_limit")
            .eq("firm_id", firm_id).limit(1).execute().data or [])
    limits = (budget.Limits(rows[0].get("monthly_token_limit"), rows[0].get("monthly_page_limit"))
              if rows else budget.Limits())
    if not limits.any_set:
        return limits, budget.Used()
    totals = (db.rpc("ai_usage_totals", {"p_firm": firm_id, "p_from": month.start_utc,
                                         "p_to": month.end_utc}).execute().data or [])
    row = totals[0] if totals else {}
    return limits, budget.Used(int(row.get("tokens") or 0), int(row.get("pages") or 0))


def default_finer_fetch(firm_id: str, month: "budget.Month", limits: "budget.Limits") -> "budget.Finer":
    """The limits on one person or one feature, what each has used (read only when there is one to measure against), and the notice level (read only
    when the firm has a limit to be near). Every read carries the firm."""
    from core.supabase_client import get_service_supabase
    db = get_service_supabase()
    rows = (db.table("ai_usage_limits").select("user_id, feature, monthly_token_limit, monthly_page_limit")
            .eq("firm_id", firm_id).limit(1000).execute().data or [])
    people = {str(r["user_id"]): budget.Limits(r.get("monthly_token_limit"), r.get("monthly_page_limit")) for r in rows if r.get("user_id")}
    features = {str(r["feature"]): budget.Limits(r.get("monthly_token_limit"), r.get("monthly_page_limit")) for r in rows if r.get("feature")}
    people_used: dict[str, budget.Used] = {}
    features_used: dict[str, budget.Used] = {}
    if people or features:
        people_used, features_used = budget.used_by(db.rpc("ai_usage_by_person_and_feature", {
            "p_firm": firm_id, "p_from": month.start_utc, "p_to": month.end_utc}).execute().data or [])
    level, told = None, False
    if limits.any_set:
        own = (db.table("ai_firm_budgets").select("alert_percent, alerted_month").eq("firm_id", firm_id).limit(1).execute().data or [])
        if own:
            level, told = own[0].get("alert_percent"), own[0].get("alerted_month") == month.key
    return budget.Finer(people, features, people_used, features_used, level, told)


def default_tell(firm_id: str, month: "budget.Month", sentence: str) -> None:
    """Tell each Partner in the product, once a month whichever server crosses the line first: the month is claimed on the firm's own row before
    anything is written, so a second server's claim finds it taken and says nothing. Never raises: a notice is not a reason to stop the AI."""
    from core.supabase_client import get_service_supabase
    try:
        db = get_service_supabase()
        claimed = (db.table("ai_firm_budgets").update({"alerted_month": month.key}).eq("firm_id", firm_id)
                   .or_(f"alerted_month.is.null,alerted_month.neq.{month.key}").execute().data or [])
        if not claimed:
            return
        partners = (db.table("users").select("id").eq("firm_id", firm_id).eq("role", "Partner").eq("is_active", True)
                    .is_("deleted_at", None).execute().data or [])
        for p in partners:
            db.table("notifications").insert({
                "firm_id": firm_id, "user_id": p["id"], "type": "ai_allowance", "severity": "medium",
                "title": "Your firm's AI use is near its monthly allowance", "body": sentence, "action_url": "/settings/ai",
                "is_read": False, "is_archived": False}).execute()
    except Exception as exc:                                     # noqa: BLE001
        capture_soft_failure(exc, operation="ai_allowance.notice", firm_id=firm_id)


def _fetch_function() -> Optional[Fetcher]:
    if _fetcher is not None:
        return _fetcher
    # No database on this deployment (mock or local development): no allowance can exist.
    return default_fetch if os.environ.get("SUPABASE_URL") else None


def _finer_function() -> Optional[FinerFetcher]:
    if _finer_fetcher is not None:
        return _finer_fetcher
    # A replaced reader of the firm's own allowance (a test) is not joined to the real database for the rest.
    return default_finer_fetch if _fetcher is None and os.environ.get("SUPABASE_URL") else None


def _read_with_the_finer(firm_id: str, month: "budget.Month", limits: "budget.Limits", used: "budget.Used", now: float) -> _Entry:
    """The firm's own allowance with the limits below it. When only those cannot be read, the firm's own still holds and they are asked for again soon."""
    finer = _finer_function()
    try:
        return _Entry(month.key, limits, used, now, finer=finer(firm_id, month, limits) if finer else budget.Finer())
    except Exception:                                            # noqa: BLE001
        _logger.warning("ai budget: could not read the limits by person and feature; the firm's own limit still holds", exc_info=True)
        return _Entry(month.key, limits, used, now, finer_readable=False)


def _entry(firm_id: str, month: "budget.Month", fetch: Fetcher) -> _Entry:
    now = _clock()
    with _lock:
        entry = _cache.get(firm_id)
    if entry is not None and entry.month_key == month.key:
        ttl = TTL_S if entry.readable and entry.finer_readable else UNREADABLE_TTL_S
        if now - entry.at < ttl:
            return entry
    try:
        limits, used = fetch(firm_id, month)
        entry = _read_with_the_finer(firm_id, month, limits, used, now)
    except Exception:                                            # noqa: BLE001
        _logger.warning("ai budget: could not read the allowance for a firm; calls go ahead "
                        "until it can be read", exc_info=True)
        entry = _Entry(month.key, budget.Limits(), budget.Used(), now, readable=False)
    with _lock:
        _cache[firm_id] = entry
    return entry


def enforce(firm_id: Optional[str], feature: str, pages_wanted: int = 0, *, user_id: Optional[str] = None) -> None:
    """Raise `ProviderFailed(kind=budget_exhausted, 429)` when this firm has spent its
    month, or this person or this feature the limit set for them; return otherwise. No firm, an
    exempt feature, no database and an unreadable allowance all return."""
    if not firm_id or feature in budget.EXEMPT_FEATURES:
        return
    fetch = _fetch_function()
    if fetch is None:
        return
    month = budget.month_of(ist_today())
    entry = _entry(firm_id, month, fetch)
    if not entry.readable:
        return
    verdict = budget.check(entry.limits, entry.used, month=month, feature=feature,
                           pages_wanted=pages_wanted)
    if verdict.allowed:
        verdict = budget.check_finer(entry.finer, month=month, user_id=user_id, feature=feature, pages_wanted=pages_wanted)
    if not verdict.allowed:
        raise gateway.ProviderFailed(verdict.sentence or "The AI allowance is used up.",
                                     http_status=429, kind=gateway.BUDGET)


def note(ev: "gateway.UsageEvent") -> None:
    """Add one recorded attempt to the cached running totals, if this firm is cached and
    the attempt falls in the cached month. Never reads the database on this thread. When the
    firm's total reaches the level it asked to be told at, its Partners are told, once."""
    if not ev.firm_id or ev.outcome == gateway.BUDGET:
        return
    month = budget.month_of(ist_today())
    key = month.key
    with _lock:
        entry = _cache.get(ev.firm_id)
        if entry is None or not entry.readable or entry.month_key != key:
            return
        spent = budget.Used(int(ev.total_tokens or 0), int(ev.input_units or 0))
        entry.used = budget.Used(entry.used.tokens + spent.tokens, entry.used.pages + spent.pages)
        people_used, features_used = dict(entry.finer.people_used), dict(entry.finer.features_used)
        if ev.user_id:
            budget.add_used(people_used, str(ev.user_id), spent)
        budget.add_used(features_used, ev.feature, spent)
        sentence = None if entry.finer.told else budget.near(entry.limits, entry.used, month=month, alert_percent=entry.finer.alert_percent)
        entry.finer = replace(entry.finer, people_used=people_used, features_used=features_used, told=entry.finer.told or bool(sentence))
    if not sentence:
        return
    if _teller is not None:
        _teller(ev.firm_id, month, sentence)
    else:
        _background.submit(default_tell, ev.firm_id, month, sentence)
