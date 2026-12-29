"""
Groups and sub-groups of accounts, to any depth, and their totals on the statements (POST-B-189).

A GROUP IS HOW A CA THINKS OF THE CHART AND NOT WHAT THE LAW PRINTS. The Schedule III lines come from each account's own mapping
(`schedule_iii.py`) and no group changes one. A group only adds up the accounts put in it, and those of every group under it.

A GROUP HOLDS ONE KIND OF ACCOUNT: assets, liabilities, capital, income or expenses. A statement shows each kind in its own part, so a group
of two kinds would have two totals and neither would be the group's. A sub-group is of its parent's kind.

AN ACCOUNT IN NO GROUP IS SHOWN AS ONE, after the groups of its kind. It is never put in a group by itself.

Pure: no I/O.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Mapping, Optional, Sequence

#: The kinds in the order a chart is read, spelt as `chart_of_accounts` spells them.
KINDS = ("Asset", "Liability", "Equity", "Revenue", "Expense")
KIND_WORDS = {"Asset": "Assets", "Liability": "Liabilities", "Equity": "Capital and reserves", "Revenue": "Income", "Expense": "Expenses"}

#: A limit on a mistake and not on a chart: Tally's own standard groups go four deep.
DEEPEST = 12
NAME_MAX = 120


def kind_of(account_type: Any) -> str:
    """The kind an account is of. 'Income' is the word an older row may hold for Revenue."""
    said = str(account_type or "").strip().capitalize()
    return "Revenue" if said == "Income" else said if said in KINDS else "Asset"


@dataclass(frozen=True)
class ChartGroup:
    id: str
    name: str
    kind: str
    parent_id: Optional[str] = None


def _folded(name: str) -> str:
    return " ".join(name.split()).casefold()


def above(group_id: str, groups: Mapping[str, ChartGroup]) -> list[str]:
    """Every group above this one, nearest first. A loop ends where it closes."""
    out: list[str] = []
    at = groups[group_id].parent_id if group_id in groups else None
    while at and at in groups and at not in out and at != group_id:
        out.append(at)
        at = groups[at].parent_id
    return out


def under(group_id: str, groups: Mapping[str, ChartGroup]) -> set[str]:
    """Every group under this one, however far."""
    return {g for g in groups if group_id in above(g, groups)}


def problem_with(name: str, kind: str, parent_id: Optional[str], groups: Mapping[str, ChartGroup], group_id: Optional[str] = None) -> Optional[str]:
    """Why a group cannot be called this and be put there, or None. `group_id` is the group being changed, None for a new one."""
    if not name.strip():
        return "Give the group a name."
    if len(name.strip()) > NAME_MAX:
        return f"A group's name is at most {NAME_MAX} letters."
    if parent_id is not None and parent_id not in groups:
        return "Choose the group above it from this client's own list."
    if parent_id is not None and groups[parent_id].kind != kind:
        return f"{groups[parent_id].name} holds {KIND_WORDS[groups[parent_id].kind].lower()}, so a group of {KIND_WORDS[kind].lower()} cannot go under it."
    if group_id is not None and parent_id is not None and (parent_id == group_id or parent_id in under(group_id, groups)):
        return f"{groups[parent_id].name} is this group or is under it, so it cannot also be above it."
    height = 1 + (max((len(above(g, groups)) - len(above(group_id, groups)) for g in under(group_id, groups)), default=0) if group_id else 0)
    if (1 + len(above(parent_id, groups)) if parent_id else 0) + height > DEEPEST:
        return f"Groups go {DEEPEST} deep at most."
    if any(g.id != group_id and g.kind == kind and g.parent_id == parent_id and _folded(g.name) == _folded(name) for g in groups.values()):
        return f"There is already a group called {name.strip()} there."
    return None


def _with_no_circle(groups: Mapping[str, ChartGroup]) -> dict[str, ChartGroup]:
    """The groups, any whose groups above it close on themselves put at the top. Two people moving groups at once could store one, and an account inside it must still be on the statement."""
    out = {}
    for g in groups.values():
        seen, at = {g.id}, g.parent_id
        while at in groups and at not in seen:
            seen.add(str(at))
            at = groups[str(at)].parent_id
        out[g.id] = replace(g, parent_id=None) if at in seen or g.parent_id not in groups else g
    return out


def in_order(groups: Mapping[str, ChartGroup]) -> list[tuple[ChartGroup, int]]:
    """Every group with how deep it is, each followed by those under it, kind by kind and by name among its neighbours."""
    groups = _with_no_circle(groups)
    children: dict[Optional[str], list[ChartGroup]] = {}
    for g in groups.values():
        children.setdefault(g.parent_id, []).append(g)
    out: list[tuple[ChartGroup, int]] = []

    def walk(at: Optional[str], depth: int) -> None:
        for g in sorted(children.get(at, []), key=lambda g: (KINDS.index(kind_of(g.kind)), _folded(g.name), g.id)):
            out.append((g, depth))
            walk(g.id, depth + 1)
    walk(None, 0)
    return out


# ── A statement by group ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class StatementLine:
    """One account on a statement, with the statement's own figures for it."""
    account_id: str
    code: str
    name: str
    kind: str
    figures: Mapping[str, int]


@dataclass
class _Sum:
    figures: dict[str, int] = field(default_factory=dict)
    accounts: int = 0

    def add(self, figures: Mapping[str, int]) -> None:
        self.accounts += 1
        for name, paise in figures.items():
            self.figures[name] = self.figures.get(name, 0) + paise


def by_group(lines: Iterable[StatementLine], groups: Mapping[str, ChartGroup], group_of: Mapping[str, str]) -> list[dict[str, Any]]:
    """The statement as rows from the top down: a group with the total of everything in it, what is under it, then its own accounts; the accounts in no group come after the groups of their kind.
    A group with nothing in it on this statement is left out."""
    lines, groups = list(lines), _with_no_circle(groups)
    sums: dict[str, _Sum] = {}
    inside: dict[Optional[str], list[StatementLine]] = {}
    for line in lines:
        home = group_of.get(line.account_id)
        # An account whose group is of another kind is shown as one in no group: adding it there would make a total that is of neither.
        home = home if home in groups and kind_of(groups[home].kind) == line.kind else None
        inside.setdefault(home, []).append(line)
        for group_id in [home, *above(home, groups)] if home else []:
            sums.setdefault(group_id, _Sum()).add(line.figures)
    rows: list[dict[str, Any]] = []

    def accounts(home: Optional[str], depth: int, kind: Optional[str] = None) -> None:
        for ln in sorted((ln for ln in inside.get(home, []) if kind is None or ln.kind == kind), key=lambda ln: (ln.code, _folded(ln.name), ln.account_id)):
            rows.append({"row": "account", "id": ln.account_id, "code": ln.code, "name": ln.name, "kind": ln.kind, "depth": depth, "under": home, "figures": dict(ln.figures)})

    walked = in_order(groups)
    for kind in KINDS:
        rows_of_kind = [(g, d) for g, d in walked if kind_of(g.kind) == kind]
        for at, (g, depth) in enumerate(rows_of_kind):
            if g.id in sums:
                rows.append({"row": "group", "id": g.id, "code": "", "name": g.name, "kind": kind, "depth": depth, "under": g.parent_id,
                             "figures": sums[g.id].figures, "accounts": sums[g.id].accounts})
            # The group's own accounts follow the last group under it, so they are written when the walk comes back up past it.
            following = rows_of_kind[at + 1][1] if at + 1 < len(rows_of_kind) else 0
            path = [g.id, *above(g.id, groups)]
            for back, home in enumerate(path):
                if depth - back < following:
                    break
                accounts(home, depth - back + 1)
        accounts(None, 0, kind)
    return rows


# ── The chart's own headings as a first set of groups ────────────────────────

def from_headings(accounts: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """{account: the names of the groups it would go under, from the top}, from what the chart already says of it: the group and sub-group an import brought, or else the account's own subtype.
    An account that says nothing is left out."""
    out: dict[str, list[str]] = {}
    for a in accounts:
        said = [str(a.get("parent_group") or "").strip(), str(a.get("sub_group") or "").strip()]
        path = [s for s in said if s] or ([str(a.get("account_subtype")).strip()] if str(a.get("account_subtype") or "").strip() else [])
        if len(path) == 2 and _folded(path[0]) == _folded(path[1]):
            path = path[:1]
        if path:
            out[str(a["id"])] = [p[:NAME_MAX] for p in path]
    return out


def missing_groups(paths: Mapping[tuple[str, tuple[str, ...]], Any], groups: Mapping[str, ChartGroup]) -> list[tuple[str, tuple[str, ...]]]:
    """Every (kind, path) of these that has no group yet, with each one's parents before it, shortest first."""
    have = {(kind_of(g.kind), tuple(_folded(groups[p].name) for p in reversed(above(g.id, groups))) + (_folded(g.name),)) for g in groups.values()}
    wanted: dict[tuple[str, tuple[str, ...]], tuple[str, ...]] = {}
    for kind, path in paths:
        for upto in range(1, len(path) + 1):
            key = (kind, tuple(_folded(p) for p in path[:upto]))
            if key not in have:
                wanted.setdefault(key, path[:upto])
    return sorted(((kind, names) for (kind, _key), names in wanted.items()), key=lambda w: (len(w[1]), KINDS.index(w[0]), w[1]))


def found_at(kind: str, path: Sequence[str], groups: Mapping[str, ChartGroup]) -> Optional[str]:
    """The group at the end of this path of names, or None."""
    at: Optional[str] = None
    for name in path:
        at = next((g.id for g in groups.values() if kind_of(g.kind) == kind and g.parent_id == at and _folded(g.name) == _folded(name)), None)
        if at is None:
            return None
    return at
