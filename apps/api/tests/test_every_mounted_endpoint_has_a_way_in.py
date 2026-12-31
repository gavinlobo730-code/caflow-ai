"""An endpoint the product never calls is an endpoint nobody can use.

WHY THIS IS TREE-WIDE AND NOT ANOTHER PER-MODULE CHECK

`test_a_finished_payroll_endpoint_is_reachable.py` has enforced this for
`/api/payroll` since PAY-11, and it works: that module's own guard names its
one deliberate exception, the ECR retract, and had nothing else to report. The
other 46 prefixes, which have never had such a check, account for the rest —
239 of the 1,036 routes this app mounts, on the measurement of 16-09-2026.

READ `WHAT COUNTS AS "THE PRODUCT CALLS THIS"` BELOW BEFORE ANY NUMBER HERE.
Until 16-09-2026 the answer was "the URL appears somewhere in either frontend",
which the api client alone made true of almost everything; the count was 129
under that rule and is 239 under this one, and the product did not change.

That is the finding, and it is the argument for the file: the defect is not any
particular unreachable endpoint. It is that an endpoint can be written,
reviewed, tested and merged without one line of the product calling it, and
every test in the suite still passes — because every test in the suite calls it
directly.

WHY A BUDGET RATHER THAN A LIST OF EXEMPTIONS

The honest alternative was 137 entries each saying "deliberate". That is not a
policy, it is paperwork — the same conclusion Track F6's rule 3 reached after
its first shape failed on 23 files. Several of the 137 are also FALSE
POSITIVES of the matcher and cannot be cleared by writing prose about them: a
screen that builds a path suffix from a variable

    fetch(`${API}/api/public/engagement-letters/${token}${path}`)   // /sign

is genuinely calling the endpoint, and no static scan of this shape can see it.

So this is a RATCHET, like `MAX_UNREADABLE` in
test_backend_columns_exist_pg.py. The number may fall and may never rise. A new
endpoint with no caller pushes a module over its budget and fails here, naming
it; wiring one up lets the budget be lowered in the same commit. Nothing has to
be explained up front, and the situation cannot quietly get worse.

WHAT THIS CHECKS IS WEAKER THAN IT LOOKS, AND THE DIFFERENCE MATTERS

It matches PATHS, not (method, path) pairs — inherited from the payroll guard,
and a real limit rather than an oversight. One `fetch` to
`/api/dsc/${id}/renew` satisfies the pattern for `PATCH /api/dsc/{dsc_id}` and
`DELETE /api/dsc/{dsc_id}` as well, because all three are `/api/dsc/` followed
by something. This was found by writing the file: budgeting `/api/dsc` at 2 on
the assumption that only renew had been wired produced an actual count of 0
before the edit path existed.

So a green run means "some screen names a URL of this shape", NOT "every verb on
it is used". Tightening it would mean reading the `method:` out of each call
site's options object and pairing it with the URL — fragile against a verb held
in a variable, which is the same blind spot one level down. The looser check is
kept and its looseness written here, because a guard a reader trusts for more
than it proves is worse than one whose limits are on the label.
"""
from __future__ import annotations

import functools
import pathlib
import re

import pytest

from main import app

_REPO = pathlib.Path(__file__).resolve().parents[3]
WEB = _REPO / "apps" / "web"
#: The MARKETING site is a caller too, and until 16-09-2026 this scanner could
#: not see it. apps/marketing is a second frontend on its own origin, and it
#: reaches exactly one endpoint — POST /api/public/demo-request, the "Book a
#: demo" form, plus the GET that serves its firm-size options. Scanning only
#: apps/web reported both as unreachable, which is the opposite of true: they
#: are the most-used public endpoints on the site. An endpoint is reachable if
#: SOME frontend in this repository calls it.
MARKETING = _REPO / "apps" / "marketing"
#: The PLATFORM ADMINISTRATION site (POST-B-351) is the third: a separate site, on its own address, that is the only
#: caller of the platform routes once the product's own platform page is retired. It is plain JavaScript in `src/`.
PLATFORM_ADMIN = _REPO / "apps" / "platform-admin"

#: Per-prefix ceilings: how many routes under a prefix may reach no screen. EMPTY since POST-A-162, when the last of them was either given a
#: screen or deleted. A new route that no screen calls therefore fails the day it is added: give it one, or do not mount it. The ledger of how
#: 239 became none is this file's git history.
BUDGET: dict[str, int] = {}

# ---------------------------------------------------------------------------
# THE ONE THING A BUDGET CANNOT EXPRESS: AN ENDPOINT NO SCREEN SHOULD CALL
# ---------------------------------------------------------------------------
#
# A budget says "this many are not wired up YET" and is meant to fall to nil.
# `POST /api/payments/webhook/{provider}` can never fall out of it, because its
# caller is a PAYMENT GATEWAY: the router's own header says it is "PUBLIC by
# design (gateways cannot authenticate as a staff user)", protected instead by
# provider signature verification, replay protection and idempotency. A screen
# calling it would be the defect.
#
# Leaving it inside a budget makes that budget permanently un-closable and
# teaches the next reader that 1 is the floor for this prefix. Naming it here
# says which it is. Entries need a REASON, not merely a path — the alternative
# is a second budget wearing a different word, which is what Track F6's rule 3
# found does not work.
NOT_REACHED_BY_A_SCREEN: dict[tuple[str, str], str] = {
    ("POST", "/api/payments/webhook/{provider}"):
        "the caller is the payment gateway, not a person. Public by design, "
        "signature-verified and idempotent inside payment_service; a screen "
        "calling it would be the defect rather than the fix.",
    ("POST", "/api/email/webhook/resend"):
        "the caller is the email provider (Resend), which reports a permanent bounce or "
        "a complaint (ops-21). Public by design, verified by its signature, writes nothing "
        "for an unsigned request; a screen calling it would be the defect.",
    ("POST", "/api/internal/scheduler/run-pending"):
        "the caller is an external scheduler (a Render cron job) holding a shared "
        "token (ops-15). A screen calling it would put that token in a browser; "
        "people use POST /api/scheduler/run, which asks for a login.",
}

#: What a PERSON asks for who runs the deployment and is not at a screen (POST-A-162): each names the document that tells them to. A CA has no use
#: for any of the three, and the panel that showed the last was taken off Settings on the owner's word (POST-A-642).
ASKED_BY_THE_OPERATOR: dict[tuple[str, str], tuple[str, str]] = {
    ("GET", "/api/scheduler/status"): ("docs/operations/incident-runbook.md", "whether the daily jobs ran, when reminders did not appear"),
    ("POST", "/api/scheduler/run"): ("docs/operations/incident-runbook.md", "start the day's jobs for the firm now, when they were slept through"),
    ("GET", "/api/security/posture"): ("docs/operations/incident-runbook.md", "which safety switches the deployment resolved, after its environment was edited"),
}

TOTAL_BUDGET = 0


# ---------------------------------------------------------------------------
# WHAT COUNTS AS "THE PRODUCT CALLS THIS", AND WHY IT IS NOT A CONCATENATION
# ---------------------------------------------------------------------------
#
# Until 16-09-2026 `_sources()` read every .ts/.tsx in both frontends into ONE
# string and asked whether the endpoint's shape appeared anywhere in it. That
# is 7 MB of text in which `apps/web/lib/api/index.ts` — 5,025 lines, 519
# members, 371 distinct URL literals — kept an endpoint "reached" whether or
# not a single screen ever called the method holding it.
#
# So the guard was answering a question nobody asked. It said "some file in
# this repository writes this URL down", and was read as "a CA can get at
# this". Measured against the tree of 16-09-2026: 907 endpoints looked
# reached and 110 of them were named by nothing but an api-client method with
# no caller, `api.notifications.count` among them. The api client itself
# already carried the argument, beside a wrapper that had been deleted rather
# than repointed:
#
#     an unused helper that still builds the URL is the thing someone wires a
#     button to next
#                                       -- lib/api/index.ts, `copilot.clientChat`
#
# THE RULE
#
#     A URL literal counts only where a SCREEN can reach it.
#
# A screen is any file under `app/` or `components/` in either frontend, and
# counts whole. Everything under `lib/` is cut into UNITS — each top-level
# declaration, plus, for `export const api`, each `namespace.method` member —
# and a unit counts only once live code NAMES it. That is a fixed point: a
# screen names `getGstr1Return`, which names `buildPeriod`, which holds the
# URL, and all three are live; nothing names `api.notifications.count`, so its
# body never joins the text and `GET /api/notifications/count` reports itself.
#
# IT MATCHES ON NAMES, NOT ON IMPORTS, AND THAT IS THE DECISION
#
# The import graph is the obvious alternative and it is three things rather
# than one: a module resolver for `@/`, an import parser, and a chaser for
# re-exports — and `lib/api/index.ts` is imported by nearly every screen, so
# it would have needed this member-level cut anyway. Matching the NAME is one
# rule. Its failure mode is also the right way round: two units sharing a name
# make the check GENEROUS, so a collision can leave an endpoint looking
# reached that is not, and can never invent a loss that is not there. A rename
# breaks the link and the endpoint drops out — which is the report wanted, not
# a false alarm.
#
# WHAT IT STILL CANNOT SEE
#
# The second data path. Roughly 320 `.from("…").select(…)` calls read ~83
# tables straight from the browser over PostgREST and name no `/api/` URL at
# all, so a screen built entirely on that path is invisible here in both
# directions — it cannot lose an endpoint and it cannot protect one. That is
# not fixable in this file; it is the frontend's own architecture, recorded in
# CLAUDE.md, and `test_frontend_columns_exist_pg.py` is the guard that covers
# it instead.
#
# AND THE RESIDUAL, MEASURED RATHER THAN ASSERTED
#
# Deleting a route page outright and asking whether this guard notices:
# 133 of 159 pages were silently deletable under the concatenation, 77 under
# this rule. The 77 are pages whose every endpoint is ALSO called by another
# screen — a shared editor component, a second tab on the same module.
# Deleting one of those orphans nothing, and the guard is right to be quiet.
# What it means is that this file is a floor, never a ceiling: it is the
# Playwright walk that checks a screen still renders.

_COMMENT_OR_STRING_START = re.compile(r"//|/\*|[\"'`]")


def _mask(text: str, strings: bool = True) -> str:
    """Comments and string bodies blanked to spaces, newlines kept. With `strings=False` only the comments are blanked and every
    string is kept as written: that is the text an api-client member's URL is searched in, because a URL written in a COMMENT is
    not a call (POST-A-665: a comment naming `/api/security/posture` beside a member a screen calls made the route read as reached).

    Brace counting has to ignore a `{` inside a comment or a string, and a
    naive two-pass (strip comments, then strip strings) gets it backwards: a
    URL in a string loses its `//` first and the unbalanced quote left behind
    then swallows the rest of the file. One left-to-right scan is the only
    order that is right.
    """
    out, i, n = [], 0, len(text)
    while i < n:
        m = _COMMENT_OR_STRING_START.search(text, i)
        if m is None:
            out.append(text[i:])
            break
        out.append(text[i:m.start()])
        i, tok = m.start(), m.group(0)
        if tok == "//":
            j = text.find("\n", i)
            j = n if j < 0 else j
        elif tok == "/*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
        elif tok == "`":
            # A template literal ends at the backtick that is not inside a
            # `${ … }` substitution.
            j, inner = i + 1, 0
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "`" and not inner:
                    j += 1
                    break
                if text[j:j + 2] == "${":
                    inner += 1
                    j += 2
                    continue
                if text[j] == "}" and inner:
                    inner -= 1
                j += 1
        else:
            j = i + 1
            while j < n and text[j] != tok:
                if text[j] == "\\":
                    j += 1
                if text[j:j + 1] == "\n":
                    break
                j += 1
            j = min(j + 1, n)
        if tok in ("//", "/*") or strings:
            out.append("".join(c if c == "\n" else " " for c in text[i:j]))
        else:
            out.append(text[i:j])
        i = j
    return "".join(out)


#: A top-level declaration, matched at column 0 and at brace depth 0.
_DECL = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
    r"(?:function\*?|const|let|var|class|type|interface|enum)\s+([A-Za-z_$][\w$]*)")

_API_OPEN = "export const api = {"


def _depth_delta(line: str) -> int:
    return (line.count("{") + line.count("(") + line.count("[")
            - line.count("}") - line.count(")") - line.count("]"))


def _top_level_symbols(masked: list[str], lines: list[str]):
    """[(name, body)] per column-0 declaration; the body runs to the next one.

    Everything between two declarations belongs to the first, which is what
    makes this safe without a parser: a comment, a blank line or a stray
    statement is attributed somewhere rather than dropped.
    """
    depth, starts = 0, []
    for i, line in enumerate(masked):
        if depth == 0 and line[:1] not in (" ", "\t", ""):
            m = _DECL.match(line)
            if m:
                starts.append((i, m.group(1)))
        depth = max(0, depth + _depth_delta(line))
    out = []
    for n, (i, name) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        out.append((name, "\n".join(lines[i:end])))
    head = "\n".join(lines[: starts[0][0]]) if starts else "\n".join(lines)
    return out, head


def _api_members(masked: list[str], lines: list[str]):
    """[(namespace|None, name, body)] for `export const api`'s own members.

    The api client is one 3,000-line object literal, so a top-level cut leaves
    it whole and the concatenation problem survives inside it. Namespaces open
    at two spaces of indent, members at four.
    """
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith(_API_OPEN))
    except StopIteration:
        return []
    out, depth, ns, cur = [], 0, None, None

    def close(at: int) -> None:
        nonlocal cur
        if cur is not None:
            out.append((cur[0], cur[1], "\n".join(lines[cur[2]:at + 1])))
            cur = None

    for i in range(start, len(lines)):
        line = masked[i]
        if depth == 1:
            m = re.match(r"^  ([A-Za-z_$][\w$]*)\s*:", line)
            if m:
                close(i - 1)
                if line.rstrip().endswith("{"):
                    ns = m.group(1)          # a namespace: api.gst, api.tds …
                else:
                    ns, cur = None, (None, m.group(1), i)   # api.search
        elif depth == 2 and ns:
            m = re.match(r"^    ([A-Za-z_$][\w$]*)\s*:", line)
            if m:
                close(i - 1)
                cur = (ns, m.group(1), i)
        depth += _depth_delta(line)
        if depth < 1:
            ns = None
        if depth <= 0 and i > start:
            close(i)
            return out
    close(len(lines) - 1)
    return out


def _frontend_files(roots):
    for root in roots:
        for folder in ("app", "lib", "components", "src"):
            directory = root / folder
            if not directory.exists():
                continue
            for path in sorted(directory.rglob("*")):
                if path.suffix in (".ts", ".tsx", ".js") and ".test." not in path.name:
                    yield folder, path


def _screens_and_units(roots):
    """(screen texts, [(file, unit name or None, body)]).

    A unit named `None` is the module head — its imports and anything above
    the first declaration. It joins only when some other unit of the same file
    does, so a file nothing reaches contributes nothing at all.
    """
    screens, units = [], []
    for folder, path in _frontend_files(roots):
        text = path.read_text(errors="ignore")
        if folder in ("app", "components"):
            screens.append(text)
            continue
        lines = text.split("\n")
        masked = _mask(text).split("\n")
        rel = str(path)
        # A member's body is read without its comments (POST-A-665): its strings stay, since its URL is one.
        members = _api_members(masked, _mask(text, strings=False).split("\n"))
        for namespace, name, body in members:
            units.append((rel, f"{namespace}.{name}" if namespace else name, body))
        symbols, head = _top_level_symbols(masked, lines)
        for name, body in symbols:
            if name == "api" and members:
                continue                      # already cut, member by member
            units.append((rel, name, body))
        units.append((rel, None, head))
    return screens, units


_WORD = re.compile(r"[A-Za-z_$][\w$]*")
#: Overlapping on purpose: `api.tds.sections` has to yield BOTH `api.tds` and
#: `tds.sections`, and a consuming match gives only the first.
_ATTR = re.compile(r"([A-Za-z_$][\w$]*)\s*\.\s*(?=([A-Za-z_$][\w$]*))")


@functools.lru_cache(maxsize=None)
def _sources(roots: tuple = ()) -> str:
    """The code a SCREEN can actually reach, in both frontends.

    Tests are excluded so a test that merely NAMES an endpoint cannot make it
    look reachable — the exact mistake this guards against, one level up.
    """
    screens, units = _screens_and_units(roots or (WEB, MARKETING, PLATFORM_ADMIN))
    seed = "\n".join(screens)
    live = [seed]
    words = set(_WORD.findall(seed))
    pairs = {f"{a}.{b}" for a, b in _ATTR.findall(seed)}
    live_files: set[str] = set()
    pending = [u for u in units if u[1] is not None]
    changed = True
    while changed:
        changed, still, added = False, [], []
        for rel, name, body in pending:
            if (name in pairs) if "." in name else (name in words):
                live.append(body)
                live_files.add(rel)
                added.append(body)
                changed = True
            else:
                still.append((rel, name, body))
        pending = still
        if added:
            chunk = "\n".join(added)
            words |= set(_WORD.findall(chunk))
            pairs |= {f"{a}.{b}" for a, b in _ATTR.findall(chunk)}
    live.extend(body for rel, name, body in units
                if name is None and rel in live_files)
    return "\n".join(live)


def _pattern(path: str, literal_siblings: tuple[str, ...] = ()) -> re.Pattern:
    """The path's static chunks in order, with anything between them. `literal_siblings` are the last segments of the static routes that
    sit beside a path ending in a parameter (`unlinked` beside `/challans/{challan_id}`): a URL that names one of them reaches THAT route
    and not the parameterised one, and without this a new static sibling made the old parameterised route read as reached (POST-A-272: the
    worklist `GET /challans/unlinked` satisfied `GET /challans/{challan_id}`, which nothing calls).

    Matching only the last segment would be far too loose — "settlement" and
    "loans" occur in screens that have nothing to do with the endpoint.
    """
    chunks = re.split(r"\{[^}]+\}", path)
    lazy = r"[^\s\"'`]*?"
    if path.endswith("}") and chunks[-1] == "":
        # A path that ENDS in a parameter ends in one path segment, and joining the chunks with the lazy run above left a lazy run at
        # the end as well, so `GET /challans/{challan_id}` was satisfied by any URL beneath it (`/challans/${id}/retract`): a route
        # nothing calls read as reached, and up to seventeen did (POST-A-365). The last parameter is a template expression or a run
        # with no slash, then the end of the string; or an id concatenated on after a closing quote (`"/api/x/" + id`).
        head = lazy.join(re.escape(c) for c in chunks[:-1])
        segment = r"(?:\$\{[^}]*\}|[^\s\"'`/?$])+(?=[\s\"'`?)]|$)"
        if literal_siblings:
            named = "|".join(re.escape(x) for x in literal_siblings)
            segment = r"(?!(?:" + named + r")(?=[\s\"'`?)]|$))" + segment
        concatenated = r"[\"'`]\s*\+"
        return re.compile(head + "(?:" + segment + "|" + concatenated + ")")
    return re.compile(lazy.join(re.escape(c) for c in chunks))


@functools.lru_cache(maxsize=None)
def _routes() -> frozenset[tuple[str, str]]:
    """Every (method, path) the app mounts under /api/. Read ONCE: reading `app.routes` rebuilds each route's models, and this was
    called again for every route by `_literal_siblings`, about 1.7 million rebuilds, which made the module fixture below take 24 of
    the mock job's 60 minutes in CI (measured 5-12-2026). The answer is the same every time within a run, so a cached frozenset
    gives the identical result."""
    out = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/"):
            continue
        for method in (getattr(route, "methods", set()) or set()):
            if method not in ("HEAD", "OPTIONS"):
                out.add((method, path))
    return frozenset(out)


def _literal_siblings(path: str, method: str) -> tuple[str, ...]:
    """For a path that ends in a parameter, the final segments of the mounted static routes under the same parent, of ANY method.

    It asked for the same method until 21-11-2026, and that was a blind spot the day it was met: the blob is searched for a URL and a URL
    carries no method, so when `POST /api/approvals/access-requests` was added, its literal satisfied `GET /api/approvals/{request_id}`,
    which no screen calls, and the budget for the prefix read one lower than the tree owes. A URL that names a static sibling reaches that
    static route whatever verb it is sent with. `method` stays in the signature for the callers that pass it."""
    if not path.endswith("}"):
        return ()
    parent = path.rsplit("/", 1)[0]
    return tuple(sorted({other.rsplit("/", 1)[1] for _m, other in _routes()
                         if other.rsplit("/", 1)[0] == parent and not other.endswith("}")}))


@pytest.fixture(scope="module")
def unreached() -> dict[str, list[str]]:
    blob = _sources()
    by_prefix: dict[str, list[str]] = {}
    for method, path in sorted(_routes()):
        if (method, path) in NOT_REACHED_BY_A_SCREEN or (method, path) in ASKED_BY_THE_OPERATOR:
            continue
        if not _pattern(path, _literal_siblings(path, method)).search(blob):
            by_prefix.setdefault("/".join(path.split("/")[:3]), []).append(
                f"{method} {path}")
    return by_prefix


def test_a_route_ending_in_a_parameter_is_not_reached_by_a_longer_url():
    """POST-A-365. The pattern for `GET /challans/{challan_id}` matched `/challans/${id}/retract`, so a route nothing calls read as
    reached. The last parameter is one path segment: a template expression, a run with no slash, or an id concatenated on."""
    route = _pattern("/api/tds-workspace/challans/{challan_id}")
    assert not route.search("`/api/tds-workspace/challans/${encodeURIComponent(id)}/retract`"), "a longer URL satisfied the route"
    for url in ("`/api/tds-workspace/challans/${id}`", "`/api/tds-workspace/challans/${encodeURIComponent(id)}`",
                '"/api/tds-workspace/challans/" + id', "'/api/tds-workspace/challans/' + id", '"/api/tds-workspace/challans/abc"'):
        assert route.search(url), f"a URL that does reach the route was not matched: {url}"
    middle = _pattern("/api/x/{a}/lines")                  # a parameter that is NOT last keeps the old, looser reading
    assert middle.search("`/api/x/${id}/lines`")


def test_a_static_route_beside_a_parameterised_one_does_not_make_it_look_reached():
    """POST-A-272. `GET /challans/unlinked` (the worklist) is a URL that also fits `GET /challans/{challan_id}`, so the route nothing calls read
    as reached the day the worklist was wired to a screen and its budget went stale. A URL naming a static sibling reaches the sibling."""
    param = "/api/tds-workspace/challans/{challan_id}"
    sib = _literal_siblings(param, "GET")
    assert "unlinked" in sib, f"the static sibling was not found among {sib}"
    pat = _pattern(param, sib)
    assert not pat.search("`/api/tds-workspace/challans/unlinked?limit=${n}`"), "a static sibling's URL reached the parameterised route"
    assert not pat.search('"/api/tds-workspace/challans/unlinked"')
    for url in ("`/api/tds-workspace/challans/${id}`", '"/api/tds-workspace/challans/" + id', '"/api/tds-workspace/challans/abc"',
                '"/api/tds-workspace/challans/unlinked-1"'):
        assert pat.search(url), f"a URL that does reach the parameterised route was not matched: {url}"
    assert _literal_siblings("/api/tds-workspace/challans", "GET") == (), "only a path ending in a parameter has literal siblings"


def test_the_route_scan_still_sees_the_app(unreached):
    """A scan that stops matching keeps passing while checking nothing."""
    assert len(_routes()) > 500, (
        "the app mounts far fewer routes than expected — the scan is probably "
        "reading a half-imported app, not a shrunken product")


def test_no_module_exceeds_its_unreachable_budget(unreached):
    over = {
        prefix: (len(items), BUDGET.get(prefix, 0), items)
        for prefix, items in unreached.items()
        if len(items) > BUDGET.get(prefix, 0)
    }
    assert not over, "\n".join(
        f"{prefix}: {found} unreachable, budget {allowed} — {items}"
        for prefix, (found, allowed, items) in sorted(over.items())
    ) + (
        "\n\nAn endpoint no screen calls cannot be used by a CA, however well "
        "it is tested. Wire it up, or raise the budget in the same commit and "
        "say why."
    )


def test_the_total_is_what_the_per_prefix_budgets_add_up_to():
    """A total above the sum is slack the ratchet cannot see (it stood 21 above from 24-09-2026 until 07-11-2026), and one below it is a budget no prefix can meet."""
    assert TOTAL_BUDGET == sum(BUDGET.values()), (
        f"TOTAL_BUDGET is {TOTAL_BUDGET} and the per-prefix budgets add up to {sum(BUDGET.values())}: lower (or raise, with a reason) one in the same commit as the other")


def test_the_total_only_goes_down(unreached):
    """The per-module budgets can hide a shuffle; the total cannot."""
    found = sum(len(v) for v in unreached.values())
    assert found <= TOTAL_BUDGET, (
        f"{found} endpoints reach no screen, budget {TOTAL_BUDGET}. Lower the "
        f"budget when you wire one up; raising it needs a reason.")


def test_nothing_hides_in_the_not_reached_list():
    """It is an exemption, so it has to stay small, real and reasoned.

    Every entry must name a route the app actually mounts — otherwise a
    renamed endpoint silently leaves the count AND the exemption behind — and
    must say WHY no screen calls it. The size cap is the point: this is not a
    second budget, and the moment it grows it is one.
    """
    routes = _routes()
    for key, reason in NOT_REACHED_BY_A_SCREEN.items():
        assert key in routes, (
            f"{key} is exempted here and the app does not mount it — either it "
            f"moved, in which case update the key, or it is gone, in which case "
            f"delete the entry")
        assert len(reason) > 40, (
            f"{key} needs a reason saying why NO SCREEN should call it, not a "
            f"note that none does")
    assert len(NOT_REACHED_BY_A_SCREEN) <= 3, (
        "this list is for endpoints whose caller is not a person at all. More "
        "than a handful means it has become a second budget under another "
        "name — put them back in BUDGET, where the ratchet can see them.")


def test_what_the_operator_asks_for_is_in_the_document_that_says_to_ask():
    """An exemption for a person has to name where that person is told to use it, or it is a route nobody knows of."""
    routes = _routes()
    for (method, path), (document, why) in ASKED_BY_THE_OPERATOR.items():
        assert (method, path) in routes, f"{method} {path} is not mounted: delete its line"
        assert f"{method} {path}" in (_REPO / document).read_text(encoding="utf-8"), f"{document} does not tell anybody to use {method} {path} ({why})"
    assert len(ASKED_BY_THE_OPERATOR) <= 3, "this is for running the deployment; a route a CA would use needs a screen"


def test_no_budget_entry_is_stale(unreached):
    """A budget that outlives its debt is how a ratchet stops ratcheting."""
    slack = {
        prefix: (allowed, len(unreached.get(prefix, [])))
        for prefix, allowed in BUDGET.items()
        if allowed > len(unreached.get(prefix, []))
    }
    assert not slack, (
        f"these budgets are above what the tree actually owes — lower them: "
        f"{ {p: f'budget {a}, actual {n}' for p, (a, n) in sorted(slack.items())} }"
    )
