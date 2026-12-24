#!/usr/bin/env python3
"""Say which of the repository's scheduled checks last failed, since when, and at what (POST-A-755).

WHY THIS EXISTS
    The weekly browser drive failed every week from 29 November 2026 and nobody knew until somebody read a run for another reason: nothing waits
    on a scheduled job, so a red one stops nobody. The open-items ledger is what every session reads first, so its README says to run this, and a
    check found failing becomes a line in new-findings.md like any other fault.

        python3 scripts/scheduled_checks.py            # each scheduled check: its last run, and for a failing one since when and in which step
        python3 scripts/scheduled_checks.py --why      # and the lines of its log that say what failed

    The list is READ from .github/workflows (every workflow with a `schedule:`), never written here, so a new scheduled job is asked about without
    anybody remembering to add it. It reads GitHub through `gh api` and writes nothing. It exits 1 while any scheduled check is failing or has
    stopped running.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
IST = timezone(timedelta(hours=5, minutes=30))
#: A weekly job is a week apart and GitHub starts a cron hours late, so nine days without a run is one that has stopped.
STOPPED_AFTER = timedelta(days=9)
#: What a failed step writes: the browser drive's FAIL lines, the walk's screens, pytest's, and GitHub's own error lines.
WHY = re.compile(r"^(FAIL |FAILED |not ok |##\[error\]|\s+/\S+$)")


def scheduled(folder: Path = WORKFLOWS) -> dict[str, str]:
    """{file name: the workflow's name} for every workflow that runs on a schedule."""
    out = {}
    for path in sorted(folder.glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        if re.search(r"^  schedule:\s*$", text, re.M):
            name = re.search(r"^name:\s*(.+?)\s*$", text, re.M)
            out[path.name] = name.group(1).strip("\"'") if name else path.stem
    return out


def _api(path: str) -> dict:
    return json.loads(subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout)


def _repo() -> str:
    url = subprocess.run(["git", "-C", str(ROOT), "remote", "get-url", "origin"], check=True, capture_output=True, text=True).stdout.strip()
    return "/".join(re.split(r"[/:]", url.removesuffix(".git"))[-2:])


def _when(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def standing(runs: list[dict], now: datetime) -> tuple[str, dict | None, int]:
    """("passing" | "failing" | "stopped" | "never ran", the last finished run, how many in a row did not pass). Runs newest first."""
    done = [r for r in runs if r["status"] == "completed" and r["conclusion"] not in ("skipped", "cancelled")]
    if not done:
        return "never ran", None, 0
    failed = next((i for i, r in enumerate(done) if r["conclusion"] == "success"), len(done))
    if now - _when(runs[0]["created_at"]) > STOPPED_AFTER:
        return "stopped", done[0], failed
    return ("failing" if failed else "passing"), done[0], failed


def _ist(stamp: str) -> str:
    return _when(stamp).astimezone(IST).strftime("%d %b, %H:%M IST")


def main(argv: list[str]) -> int:
    repo, now, bad = _repo(), datetime.now(timezone.utc), 0
    for file, name in scheduled().items():
        runs = _api(f"repos/{repo}/actions/workflows/{file}/runs?event=schedule&per_page=20")["workflow_runs"]
        state, last, failed = standing(runs, now)
        if last is None:
            print(f"{state:<9} {name}")
            continue
        print(f"{state:<9} {name}: last run {_ist(last['created_at'])}")
        if state == "passing":
            continue
        bad += 1
        if state == "stopped":
            print(f"          no run in the {STOPPED_AFTER.days} days before now; GitHub turns a schedule off after 60 days without a commit")
        if failed:
            first = [r for r in runs if r["status"] == "completed" and r["conclusion"] not in ("skipped", "cancelled")][failed - 1]
            print(f"          not passed since {_ist(first['created_at'])} ({failed} run{'' if failed == 1 else 's'})")
        for job in _api(f"repos/{repo}/actions/runs/{last['id']}/jobs?per_page=100")["jobs"]:
            if job["conclusion"] in ("success", "skipped"):
                continue
            steps = [s["name"] for s in job["steps"] if s["conclusion"] == "failure"]
            print(f"          {job['name']}: {'; '.join(steps) or job['conclusion']}")
            if "--why" in argv:
                log = subprocess.run(["gh", "api", f"repos/{repo}/actions/jobs/{job['id']}/logs"], capture_output=True, text=True).stdout
                for line in (raw.split(" ", 1)[-1] for raw in log.splitlines()):
                    if WHY.match(line):
                        print(f"            {line.strip()[:220]}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
