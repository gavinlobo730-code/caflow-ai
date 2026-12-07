"""The old-branch clean-up deletes only what the owner approved: branches released by a pull request closed by 27-11-2026 (POST-A-563).

The owner chose on 29-11-2026 a one-click job that deletes exactly the branches counted on 27-11-2026 and nothing else. These hold:
  * a branch whose merged or closed pull request's last commit is the branch's tip, closed by the end of 27-11-2026 India time,
    goes; one closed a minute later (in India) stays;
  * a branch with an open pull request stays even if an older one released it; a branch whose tip moved on after its pull request
    stays; a branch with no pull request stays; the default branch stays whatever its pull requests say;
  * the dependency bot's branches stay (it removes its own);
  * the job lists by default and deletes only when asked, and reads every page rather than trusting `--paginate`.
"""
from __future__ import annotations

import pathlib

from scripts import old_branches as ob

ROOT = pathlib.Path(__file__).resolve().parents[3]


def _b(name, sha):
    return {"name": name, "commit": {"sha": sha}}


def _p(ref, sha, state, closed_at, number):
    return {"head": {"ref": ref, "sha": sha}, "state": state, "closed_at": closed_at, "number": number}


BRANCHES = [_b("main", "m"), _b("old-merged", "a1"), _b("old-closed", "b1"), _b("closed-after", "c1"), _b("open-now", "d2"),
            _b("moved-on", "e2"), _b("never-a-pr", "f1"), _b("dependabot/pip/x", "g1")]
PULLS = [
    _p("old-merged", "a1", "closed", "2026-11-20T10:00:00Z", 10),
    _p("old-closed", "b1", "closed", "2026-11-27T18:29:00Z", 11),       # 23:59 IST on the 27th: in the count
    _p("closed-after", "c1", "closed", "2026-11-27T18:31:00Z", 12),     # 00:01 IST on the 28th: not in it
    _p("open-now", "d1", "closed", "2026-11-01T00:00:00Z", 13), _p("open-now", "d2", "open", None, 14),
    _p("moved-on", "e1", "closed", "2026-11-01T00:00:00Z", 15),
    _p("main", "m", "closed", "2026-11-01T00:00:00Z", 16),
    _p("dependabot/pip/x", "g1", "closed", "2026-11-01T00:00:00Z", 17),
]


def test_only_branches_released_by_a_pull_request_closed_by_the_count_go():
    choice = ob.choose(BRANCHES, PULLS)
    assert choice.delete == [("old-closed", 11), ("old-merged", 10)]
    kept = dict(choice.keep)
    assert set(kept) == {"main", "closed-after", "open-now", "moved-on", "never-a-pr", "dependabot/pip/x"}
    assert "after the branches were counted" in kept["closed-after"]
    assert "open pull request" in kept["open-now"] and "commits no pull request carried" in kept["moved-on"]
    assert "no pull request" in kept["never-a-pr"] and "default branch" in kept["main"]


def test_the_workflow_lists_by_default_and_runs_only_by_hand():
    text = (ROOT / ".github" / "workflows" / "delete-old-branches.yml").read_text()
    assert "workflow_dispatch:" in text and "schedule:" not in text and "push:" not in text
    assert "default: list" in text and '--mode "${{ inputs.mode }}"' in text


def test_the_script_lists_unless_told_to_delete_and_pages_by_number():
    source = (ROOT / "apps" / "api" / "scripts" / "old_branches.py").read_text()
    assert 'default="list"' in source and "if args.mode != \"delete\":" in source
    assert "--paginate" not in source.replace("`--paginate` can stop", "") and "page={page}" in source
