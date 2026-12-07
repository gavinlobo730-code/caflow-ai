"""The old branches the owner approved deleting, listed by default and deleted only when asked (POST-A-563).

THE OWNER'S DECISION (29-11-2026, IST, option (a)): a one-click job the owner runs once from GitHub, which deletes exactly the
branches counted on 27-11-2026 and nothing else. That count judged each branch by its pull request, because every change is
squash-merged and git cannot say which branches are merged: a branch could go when a pull request whose LAST COMMIT IS EXACTLY
THE BRANCH'S TIP was merged or closed; a branch with an open pull request, a branch carrying commits no pull request carried, a
branch that never had a pull request, the default branch and the working branch all stay. 163 branches met it that day.

HOW "NOTHING ELSE" IS HELD. The list is not frozen in a file (the count kept none); the same rule is applied again with one more
condition: the pull request that releases the branch was closed on or before 27-11-2026, India time (`COUNTED_ON`). A branch that
qualifies only through a pull request closed later was not in that count and stays, as does anything pushed since. Branches
deleted since then (GitHub has deleted a merged pull request's branch by itself since "Automatically delete head branches" was
switched on) are simply not there.

MODES. `list` (the default) prints every branch it would delete and every branch it keeps with the reason, and deletes nothing.
`delete` deletes exactly the listed ones, one at a time, and says how many went and which could not. It never deletes a branch
that has an open pull request, whatever else is true, and never the default branch.

Run by `.github/workflows/delete-old-branches.yml`, by hand, from the Actions tab. Reads and deletes through `gh api` with the
workflow's own token.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

#: The end of the day the branches were counted, India time (27-11-2026 23:59:59 IST).
COUNTED_ON = datetime(2026, 11, 27, 23, 59, 59, tzinfo=timezone(timedelta(hours=5, minutes=30)))

#: Never deleted, whatever their pull requests say.
ALWAYS_KEPT = frozenset({"main"})

#: The dependency bot's branches are its own: it deletes one when its pull request closes, and the count of 27-11-2026 reached
#: none of them (the four it saw had open pull requests). Kept, so a bot branch released later is not taken for one counted.
BOT_PREFIX = "dependabot/"


@dataclass(frozen=True)
class Choice:
    delete: list[tuple[str, int]]          # (branch, the pull request that releases it)
    keep: list[tuple[str, str]]            # (branch, why it stays)


def _closed_at(pull: dict) -> datetime | None:
    raw = pull.get("closed_at")
    return datetime.fromisoformat(str(raw).replace("Z", "+00:00")) if raw else None


def choose(branches: list[dict], pulls: list[dict], *, default_branch: str = "main", counted_on: datetime = COUNTED_ON) -> Choice:
    """`branches`: GitHub's branch list (name, commit.sha). `pulls`: every pull request (head.ref, head.sha, state, closed_at,
    number). Pure, so the rule is tested without GitHub."""
    by_ref: dict[str, list[dict]] = {}
    for p in pulls:
        by_ref.setdefault(str((p.get("head") or {}).get("ref") or ""), []).append(p)
    delete: list[tuple[str, int]] = []
    keep: list[tuple[str, str]] = []
    for b in sorted(branches, key=lambda x: str(x.get("name"))):
        name, tip = str(b.get("name")), str((b.get("commit") or {}).get("sha") or "")
        mine = by_ref.get(name, [])
        if name in ALWAYS_KEPT or name == default_branch:
            keep.append((name, "the default branch"))
        elif name.startswith(BOT_PREFIX):
            keep.append((name, "the dependency bot's own branch, which it removes itself"))
        elif any(p.get("state") == "open" for p in mine):
            keep.append((name, "it has an open pull request"))
        elif not mine:
            keep.append((name, "no pull request ever came from it"))
        else:
            releasing = [p for p in mine if p.get("state") == "closed" and str((p.get("head") or {}).get("sha")) == tip]
            in_count = [p for p in releasing if (_closed_at(p) or counted_on + timedelta(days=1)) <= counted_on]
            if in_count:
                delete.append((name, int(in_count[-1]["number"])))
            elif releasing:
                keep.append((name, "its pull request closed after the branches were counted on 27-11-2026"))
            else:
                keep.append((name, "it carries commits no pull request carried"))
    return Choice(delete=delete, keep=keep)


def _gh(*args: str) -> str:
    return subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout


def _all(path: str) -> list[dict]:
    """Every page, by page number (`--paginate` can stop after the first page silently)."""
    out: list[dict] = []
    page = 1
    while True:
        rows = json.loads(_gh(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}"))
        out.extend(rows)
        if len(rows) < 100:
            return out
        page += 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--mode", choices=("list", "delete"), default="list")
    args = ap.parse_args(argv)
    repo = os.environ["REPO"]
    default_branch = json.loads(_gh(f"repos/{repo}"))["default_branch"]
    choice = choose(_all(f"repos/{repo}/branches"), _all(f"repos/{repo}/pulls?state=all"), default_branch=default_branch)
    for name, number in choice.delete:
        print(f"{'delete' if args.mode == 'delete' else 'would delete'}: {name} (pull request #{number})")
    for name, why in choice.keep:
        print(f"keep: {name}: {why}")
    print(f"{len(choice.delete)} to go, {len(choice.keep)} kept")
    if args.mode != "delete":
        print("Nothing was deleted: run again with mode 'delete' to delete the branches listed above.")
        return 0
    failed = []
    for name, _number in choice.delete:
        try:
            _gh("-X", "DELETE", f"repos/{repo}/git/refs/heads/{name}")
        except subprocess.CalledProcessError as exc:
            failed.append(f"{name}: {exc.stderr.strip()[:200]}")
    print(f"{len(choice.delete) - len(failed)} deleted, {len(failed)} could not be")
    for line in failed:
        print(f"not deleted: {line}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
