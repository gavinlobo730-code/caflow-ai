"""
A firm's monthly AI allowance, and what the month's usage rows add up to. (ai-17)

THE RULE, WITH NO DATABASE. Which month a call belongs to, whether a call may go
ahead, what is said when it may not, and how a month's grouped usage rows fold into
the figures a Partner reads. `domain/ai/budget_gate` is the stateful half that reads
the allowance and the running total and asks this module; `services/ai_usage_service`
is the half that reads the table for the screen.

THE MONTH IS THE INDIAN ONE. A firm's day, and so its month, is IST (CLAUDE.md,
"Reporting times"): a call at 23:30 UTC on 30 September is 05:00 on 1 October for the
people who made it, and counting it against September would let October start already
spent. `ist_month_bounds` returns the half-open window as UTC instants for the query.

NO LIMIT IS NOT ZERO. A limit that is `None` is not set, which is every firm's position
until a Partner sets one. Zero is refused where a limit is written, and `check` treats
a non-positive limit as not set rather than as "refuse everything", so a bad row can
never switch the AI off for a firm by accident.

TOKENS CAN ONLY BE COUNTED AFTER THE CALL, so the call that CROSSES a token limit is
allowed to finish and the next one is refused: the overshoot is at most one call. PAGES
ARE KNOWN BEFORE THE CALL, so a document that would take the firm past its page limit is
refused before anything is sent, never read in part (a reading that stops partway drops
the line items after it and says nothing).

THE OUTCOME VOCABULARY IS NOT HERE. Which outcomes are answers and which are failures is
`domain/ai/gateway`'s; `fold` asks it, so a word added there is classified in one place.
"""
from __future__ import annotations
from core.brand import AI_NAME

import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional, TypeGuard

from core.ist_clock import IST, ist_date_of
from domain.ai import gateway
from domain.money_text import group_indian

#: How far back the screen will read. A usage row is small, but the answer is a month
#: and a Partner asking about 2019 is asking about something nobody recorded.
MONTHS_BACK = 12

#: A Partner may not set a limit above these: they are not a policy, they stop a typo
#: from reading as "unlimited" the other way round and overflowing the column.
MAX_TOKEN_LIMIT = 10**12
MAX_PAGE_LIMIT = 10**7

#: Features that are never refused for want of an allowance. The probe is how a Partner
#: finds out WHY the AI is not answering, and it costs a few tokens.
EXEMPT_FEATURES = frozenset({"probe"})

_MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July",
                "August", "September", "October", "November", "December")


class BudgetError(ValueError):
    """A limit or a month that cannot be accepted. The message is for the person."""


# ── the month ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Month:
    key: str                 # "2026-10"
    label: str               # "October 2026"
    start: _dt.datetime      # IST midnight on day 1, aware
    end: _dt.datetime        # IST midnight on day 1 of the next month, aware

    @property
    def start_utc(self) -> str:
        return self.start.astimezone(_dt.timezone.utc).isoformat()

    @property
    def end_utc(self) -> str:
        return self.end.astimezone(_dt.timezone.utc).isoformat()

    def as_dict(self) -> dict:
        return {"key": self.key, "label": self.label,
                "starts_on": self.start.date().isoformat(),
                "ends_before": self.end.date().isoformat()}


def month_of(today: _dt.date) -> Month:
    first = _dt.datetime(today.year, today.month, 1, tzinfo=IST)
    nxt_year, nxt_month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return Month(key=f"{today.year:04d}-{today.month:02d}",
                 label=f"{_MONTH_NAMES[today.month - 1]} {today.year}",
                 start=first, end=_dt.datetime(nxt_year, nxt_month, 1, tzinfo=IST))


def month_for(instant: _dt.datetime) -> Month:
    """The IST month an instant falls in. A naive instant is read as UTC."""
    day = ist_date_of(instant)
    if day is None:
        raise ValueError(f"{instant!r} has no Indian calendar day")
    return month_of(day)


def parse_month(raw: Optional[str], today: _dt.date) -> Month:
    """`YYYY-MM`, or the current IST month when absent. Refuses a month in the future
    or further back than `MONTHS_BACK`, in words."""
    current = month_of(today)
    if raw is None or raw == "":
        return current
    m = _MONTH_RE.match(raw.strip())
    if not m:
        raise BudgetError("A month is written year-month, like 2026-10.")
    asked = month_of(_dt.date(int(m.group(1)), int(m.group(2)), 1))
    if asked.start > current.start:
        raise BudgetError("That month has not started yet.")
    earliest = current.start.year * 12 + current.start.month - 1 - MONTHS_BACK
    if asked.start.year * 12 + asked.start.month - 1 < earliest:
        raise BudgetError(f"Usage is kept for the last {MONTHS_BACK} months.")
    return asked


# ── the limits ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Limits:
    monthly_tokens: Optional[int] = None
    monthly_pages: Optional[int] = None

    @property
    def any_set(self) -> bool:
        return _is_set(self.monthly_tokens) or _is_set(self.monthly_pages)

    def as_dict(self) -> dict:
        return {"monthly_tokens": self.monthly_tokens, "monthly_pages": self.monthly_pages}


@dataclass(frozen=True)
class Used:
    tokens: int = 0
    pages: int = 0


def _is_set(limit: Any) -> TypeGuard[int]:
    return isinstance(limit, int) and not isinstance(limit, bool) and limit > 0


def validate_limit(value: Any, *, name: str, maximum: int) -> Optional[int]:
    """A limit as a Partner sends it: a whole number from 1, or `None` for none.
    Zero, a negative, a fraction, a bool and a string are all refused."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise BudgetError(f"{name} must be a whole number, or left empty for no limit.")
    if value < 1:
        raise BudgetError(f"{name} must be at least 1, or left empty for no limit "
                          "(zero is not accepted: it would read as both).")
    if value > maximum:
        raise BudgetError(f"{name} cannot be more than {group_indian(str(maximum))}.")
    return value


# ── the decision ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Verdict:
    allowed: bool
    #: "tokens" or "pages" when refused.
    reason: Optional[str] = None
    sentence: Optional[str] = None


ALLOWED = Verdict(True)

_WHERE = "A Partner can raise or remove the limit under Settings, AI status."
_NOTHING_SENT = "Nothing was sent to the AI provider."


def check(limits: Limits, used: Used, *, month: Month, feature: str,
          pages_wanted: int = 0) -> Verdict:
    """May this call go ahead? The caller has already skipped a call with no firm."""
    if feature in EXEMPT_FEATURES or not limits.any_set:
        return ALLOWED
    if _is_set(limits.monthly_pages) and pages_wanted > 0 \
            and used.pages + pages_wanted > limits.monthly_pages:
        return Verdict(False, "pages", (
            f"This {pages_wanted}-page document would take your firm past its AI page "
            f"allowance for {month.label} ({group_indian(str(used.pages))} of "
            f"{group_indian(str(limits.monthly_pages))} pages used). {_WHERE} {_NOTHING_SENT}"))
    if _is_set(limits.monthly_tokens) and used.tokens >= limits.monthly_tokens:
        return Verdict(False, "tokens", (
            f"Your firm has used its AI allowance for {month.label} "
            f"({group_indian(str(used.tokens))} of {group_indian(str(limits.monthly_tokens))} "
            f"tokens, counted from 1 {_MONTH_NAMES[month.start.month - 1]} IST). "
            f"{_WHERE} {_NOTHING_SENT}"))
    return ALLOWED


# ── one person, one feature, and being told before it is spent (POST-B-086) ──

@dataclass(frozen=True)
class Finer:
    """The limits below the firm's own, what each has used this month, and the level at which the firm asked to be told. A person or a feature with no
    entry has no limit of its own; nothing here is a default."""
    people: Mapping[str, Limits] = field(default_factory=dict)
    features: Mapping[str, Limits] = field(default_factory=dict)
    people_used: Mapping[str, Used] = field(default_factory=dict)
    features_used: Mapping[str, Used] = field(default_factory=dict)
    alert_percent: Optional[int] = None
    #: The notice for this month has already been raised.
    told: bool = False


def feature_name(feature: str) -> str:
    """What a feature is called in a sentence: its name on the screen, or its key where it has none."""
    return FEATURE_LABELS.get(feature, feature)


def validate_percent(value: Any) -> Optional[int]:
    """The level at which the firm is told: a whole number from 1 to 99, or `None` for no notice. No level is assumed."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 99:
        raise BudgetError("The notice level must be a whole number from 1 to 99, or left empty for no notice.")
    return value


def _check_one(limits: Limits, used: Used, *, month: Month, pages_wanted: int, past: str, reached: str) -> Verdict:
    if _is_set(limits.monthly_pages) and pages_wanted > 0 and used.pages + pages_wanted > limits.monthly_pages:
        return Verdict(False, "pages", (
            f"This {pages_wanted}-page document would take {past} for {month.label} ({group_indian(str(used.pages))} of "
            f"{group_indian(str(limits.monthly_pages))} pages used). {_WHERE} {_NOTHING_SENT}"))
    if _is_set(limits.monthly_tokens) and used.tokens >= limits.monthly_tokens:
        return Verdict(False, "tokens", (
            f"{reached} for {month.label} ({group_indian(str(used.tokens))} of {group_indian(str(limits.monthly_tokens))} tokens, counted "
            f"from 1 {_MONTH_NAMES[month.start.month - 1]} IST). {_WHERE} {_NOTHING_SENT}"))
    return ALLOWED


def check_finer(finer: Finer, *, month: Month, user_id: Optional[str], feature: str, pages_wanted: int = 0) -> Verdict:
    """May this person use this feature now? Asked after the firm's own limit: each limit is asked and the first one spent refuses, so a person's or a
    feature's limit can only ever be the tighter one. A call no person made (a nightly job) is held to no person's limit."""
    if feature in EXEMPT_FEATURES:
        return ALLOWED
    mine = finer.people.get(user_id) if user_id else None
    if user_id and mine is not None:
        verdict = _check_one(mine, finer.people_used.get(user_id, Used()), month=month, pages_wanted=pages_wanted,
                             past="you past the AI page allowance a Partner set for you",
                             reached="You have reached the AI allowance a Partner set for you")
        if not verdict.allowed:
            return verdict
    of_feature = finer.features.get(feature)
    if of_feature is None:
        return ALLOWED
    return _check_one(of_feature, finer.features_used.get(feature, Used()), month=month, pages_wanted=pages_wanted,
                      past=f"{feature_name(feature)} past the page allowance your firm set for it",
                      reached=f"{feature_name(feature)} has reached the allowance your firm set for it")


def used_by(rows: Iterable[Mapping[str, Any]]) -> tuple[dict[str, Used], dict[str, Used]]:
    """`ai_usage_by_person_and_feature`'s rows as each person's month and each feature's. A row no person made counts for its feature alone."""
    people: dict[str, Used] = {}
    features: dict[str, Used] = {}
    for r in rows:
        spent = Used(_int(r.get("tokens")), _int(r.get("pages")))
        if r.get("user_id"):
            add_used(people, str(r["user_id"]), spent)
        add_used(features, str(r.get("feature")), spent)
    return people, features


def add_used(totals: dict[str, Used], key: str, spent: Used) -> None:
    was = totals.get(key, Used())
    totals[key] = Used(was.tokens + spent.tokens, was.pages + spent.pages)


#: What reaching each allowance stops. A spent page allowance stops only the reading of pictures and scans.
_WHEN_REACHED = {"token": "When it is reached the AI stops for the firm until the month turns or a Partner raises it.",
                 "page": "When it is reached no more pictures or scans are read until the month turns or a Partner raises it."}
_REACHED = {"token": "The AI has stopped for the firm until the month turns or a Partner raises it.",
            "page": "No more pictures or scans are read until the month turns or a Partner raises it."}


def near(limits: Limits, used: Used, *, month: Month, alert_percent: Optional[int]) -> Optional[str]:
    """The sentence the Partners are told once the firm's use of either limit reaches the level it asked to be told at, and a single call that takes it
    from below that level past the whole limit is told as that. `None` below the level and with no level set."""
    if not _is_set(alert_percent):
        return None
    parts = [(unit, spent, limit) for unit, spent, limit in (("token", used.tokens, limits.monthly_tokens), ("page", used.pages, limits.monthly_pages))
             if _is_set(limit)]
    for unit, spent, limit in parts:
        if spent >= limit:
            return (f"Your firm has used all of its AI {unit} allowance for {month.label} ({group_indian(str(spent))} of {group_indian(str(limit))}). "
                    f"{_REACHED[unit]}")
    for unit, spent, limit in parts:
        if spent * 100 >= limit * alert_percent:
            return (f"Your firm has used {spent * 100 // limit}% of its AI {unit} allowance for {month.label} ({group_indian(str(spent))} of "
                    f"{group_indian(str(limit))}). You asked to be told at {alert_percent}%. {_WHEN_REACHED[unit]}")
    return None


def standing(limits: Limits, used: Used, *, month: Month, alert_percent: Optional[int] = None) -> dict:
    """What the Partner's screen says about the allowance, whatever any call is doing.
    `sentence` is only ever set when an allowance has been reached; `near` when the level the firm asked to be told at has been."""
    def part(limit: Optional[int], spent: int) -> dict:
        if not _is_set(limit):
            return {"limit": None, "used": spent, "remaining": None, "reached": False}
        return {"limit": limit, "used": spent, "remaining": max(0, limit - spent),
                "reached": spent >= limit}

    tokens, pages = part(limits.monthly_tokens, used.tokens), part(limits.monthly_pages, used.pages)
    sentence: Optional[str] = None
    if tokens["reached"]:
        # The refusal a call would get, word for word: one sentence for one fact.
        sentence = check(limits, used, month=month, feature="usage").sentence
    elif pages["reached"]:
        sentence = (f"Your firm has used its AI page allowance for {month.label} "
                    f"({group_indian(str(used.pages))} of {group_indian(str(limits.monthly_pages))} "
                    f"pages). {_WHERE}")
    return {"tokens": tokens, "pages": pages,
            "reached": bool(tokens["reached"] or pages["reached"]), "sentence": sentence,
            "near": None if sentence else near(limits, used, month=month, alert_percent=alert_percent)}


# ── what the month's rows add up to ──────────────────────────────────────────

def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        # Token and page counts are integer columns of ai_usage_events; NULL or absent is none used.
        return 0


#: PostgREST caps a response at about a thousand rows and says nothing when it does
#: (`db-max-rows`). A grouped answer that REACHES it may have been cut, and is reported
#: as such rather than presented as complete.
ROW_CAP = 1000

_ZERO = {"calls": 0, "attempts": 0, "answered": 0, "failed": 0, "refused": 0,
         "tokens": 0, "reasoning_tokens": 0, "pages": 0}


def _delta(r: dict) -> dict:
    """One grouped row as the figures it adds. A CALL is a first attempt
    (`first_attempts`): a retry or a fallback is a further attempt of the same call, not a
    second call. An ANSWER is an outcome the gateway names as one; a REFUSAL is a call
    turned away for want of the allowance; everything else is a FAILED attempt, except the
    gateway's own retry-without-the-hint, which is housekeeping and counts nowhere as a
    failure. The vocabulary is the gateway's, asked here, never restated."""
    outcome = str(r.get("outcome") or "")
    attempts = _int(r.get("attempts"))
    d = {"calls": _int(r.get("first_attempts")), "attempts": attempts,
         "tokens": _int(r.get("tokens")), "reasoning_tokens": _int(r.get("reasoning_tokens")),
         "pages": _int(r.get("pages")), "answered": 0, "failed": 0, "refused": 0}
    if outcome in gateway.ANSWERED:
        d["answered"] = attempts
    elif outcome == gateway.BUDGET:
        d["refused"] = attempts
    elif outcome != gateway.PARAM_REJECTED:
        d["failed"] = attempts
    return d


def _add(into: dict, d: dict) -> None:
    for k, v in d.items():
        into[k] += v


#: What each feature is called on a screen (POST-A-448): the everyday features carry the product's name, and the key is
#: the `feature` the gateway records with each call. A feature not listed here is shown by its key, as a code, and never
#: given a guessed name.
FEATURE_LABELS: dict[str, str] = {
    "assistant": f"{AI_NAME} inside a client",
    "copilot_chat": f"{AI_NAME} Copilot",
    "executive_summary": f"{AI_NAME} dashboard summary",
    "invoice_extraction": f"{AI_NAME} invoice reader",
    "notice_extraction": f"{AI_NAME} notice reader",
    "statement_scan": f"{AI_NAME} bank statement scan",
    "statement_analysis": f"{AI_NAME} statement analysis",
    "practice_digest": f"{AI_NAME} practice digest",
    "guide": f"{AI_NAME} \"Where is…?\" guide",
    "workflow_step": f"{AI_NAME} steps in workflows",
}

#: The company each call went to, by the name the status page shows. The provider is never hidden behind the product's
#: name: it is the company that receives a CA's content.
PROVIDER_LABELS: dict[str, str] = {"groq": gateway.GROQ.name, "gemini": gateway.GEMINI.name}


def fold(by_day: Iterable[dict], by_feature: Iterable[dict]) -> dict:
    """The two grouped answers (`ai_usage_by_day`, `ai_usage_by_feature`) as the three views
    a Partner reads: month totals, by feature, by day. The totals are summed from the DAY
    rows; the by-feature rows are summed on their own, so the two agree whenever neither
    answer was cut (`truncated` says when one may have been)."""
    day_rows, feature_rows = list(by_day), list(by_feature)
    totals = dict(_ZERO)
    days: dict[str, dict] = {}
    for r in day_rows:
        d = _delta(r)
        _add(totals, d)
        on = str(r.get("day") or "")[:10]
        _add(days.setdefault(on, {"day": on, **_ZERO}), d)

    features: dict[tuple, dict] = {}
    models: dict[tuple, set] = {}
    for r in feature_rows:
        key = (r.get("feature"), r.get("provider"))
        _add(features.setdefault(key, {"feature": r.get("feature"), "provider": r.get("provider"),
                                       **_ZERO}), _delta(r))
        models.setdefault(key, set()).add(r.get("model"))
    by_feature_list = [{**e, "models": sorted(m for m in models[k] if m),
                        "label": FEATURE_LABELS.get(str(e["feature"])),
                        "provider_label": PROVIDER_LABELS.get(str(e["provider"]))}
                       for k, e in features.items()]
    by_feature_list.sort(key=lambda e: (-e["tokens"], -e["pages"], str(e["feature"])))

    return {"totals": totals, "by_feature": by_feature_list,
            "by_day": sorted(days.values(), key=lambda e: e["day"]),
            "truncated": len(day_rows) >= ROW_CAP or len(feature_rows) >= ROW_CAP}
