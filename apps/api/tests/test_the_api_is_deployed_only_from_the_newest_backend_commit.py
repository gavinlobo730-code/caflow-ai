"""The API is deployed only from the newest commit on main that changes the backend (3-12-2026).

Render's deploy hook names no commit, so Render builds whatever main holds WHEN IT IS CALLED. On 3 December a run on main
whose commit was no longer the newest asked for a deploy, and Render shipped the newer commit's code an hour before that
commit's own run had applied its migration: a daily step read a column that did not exist yet. The `deploy-api` job now asks
main first. These tests take the step's script out of the workflow file as it stands and run it under bash, the shell GitHub
runs it with, against real git histories (a bare repository standing in for GitHub's, and a clone standing in for the
runner's checkout), with a stand-in for `curl` that records whether it was called. Nothing reaches the network.

What each case pins:
  * main has not moved: the step deploys;
  * main has moved on to a commit that changes the backend: nothing is deployed, the step succeeds and says why (the newer
    commit's run applies its migrations and then deploys);
  * main has moved on only in apps/web or apps/marketing: the step deploys (that newer commit never runs the migration or
    deploy jobs, so holding back would leave this commit undeployed);
  * main cannot be read, or this run's commit is no longer in its history: nothing is deployed and the step fails;
  * the request names this run's commit (24-12-2026), so a merge that lands after main was asked is not deployed early;
  * the hook address is never printed, in any case.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "backend-ci.yml"
HOOK = "https://hook.invalid/deploy/srv-secret?key=do-not-print-me"

pytestmark = pytest.mark.skipif(shutil.which("git") is None or shutil.which("bash") is None,
                                reason="needs git and bash")


def deploy_script() -> str:
    """The `run:` block of the deploy step, de-indented, exactly as the workflow file holds it."""
    text = WORKFLOW.read_text(encoding="utf-8")
    job = text.split("\n  deploy-api:\n", 1)
    assert len(job) == 2, "the deploy-api job is not where this test looks for it"
    step = re.search(r"- name: Ask Render to deploy\n(?:.*\n)*?\s+run: \|\n((?:(?: {10}.*)?\n)+)", job[1] + "\n")
    assert step, "the deploy step's run block was not found"
    lines = step.group(1).splitlines()
    body = "\n".join(line[10:] for line in lines).rstrip() + "\n"
    assert "${{" not in body, "the script must not carry workflow expressions, so it runs here as it runs there"
    return body


def _git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _commit(work: Path, path: str, content: str) -> str:
    f = work / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(content, encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", f"change {path}")
    _git(work, "push", "-q", "origin", "HEAD:main")
    return _git(work, "rev-parse", "HEAD")


class Repo:
    """A bare 'GitHub', a 'developer' clone that merges to it, and the runner's checkout of one commit."""

    def __init__(self, tmp: Path):
        self.origin = tmp / "origin.git"
        self.dev = tmp / "dev"
        self.runner = tmp / "runner"
        self.bin = tmp / "bin"
        self.calls = tmp / "curl-calls"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.dev)], check=True, capture_output=True)
        _git(self.dev, "checkout", "-q", "-b", "main")
        self.first = _commit(self.dev, "apps/api/main.py", "v1\n")
        self.bin.mkdir()
        curl = self.bin / "curl"
        curl.write_text(f'#!/bin/sh\nfor last; do :; done\necho "$last" >> "{self.calls}"\nprintf 200\n', encoding="utf-8")
        curl.chmod(curl.stat().st_mode | stat.S_IEXEC)

    def merge(self, path: str, content: str) -> str:
        return _commit(self.dev, path, content)

    def run_for(self, sha: str, *, origin: Path | None = None, hook: str = HOOK) -> subprocess.CompletedProcess:
        """Check `sha` out the way actions/checkout does (full history, detached) and run the step for it."""
        if self.runner.exists():
            shutil.rmtree(self.runner)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.runner)], check=True, capture_output=True)
        _git(self.runner, "checkout", "-q", "--detach", sha)
        if origin is not None:
            _git(self.runner, "remote", "set-url", "origin", str(origin))
        env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "GITHUB_SHA": sha,
               "RENDER_DEPLOY_HOOK": hook}
        env.pop("GITHUB_STEP_SUMMARY", None)
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", deploy_script()],
                              cwd=self.runner, env=env, capture_output=True, text=True)

    @property
    def deployed(self) -> bool:
        return bool(self.asked)

    @property
    def asked(self) -> list[str]:
        """The addresses the step asked, in order."""
        return self.calls.read_text().split() if self.calls.exists() else []


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


def _never_prints_the_hook(r: subprocess.CompletedProcess) -> None:
    assert HOOK not in r.stdout and HOOK not in r.stderr
    assert "do-not-print-me" not in r.stdout + r.stderr


def test_when_main_has_not_moved_the_api_is_deployed(repo: Repo):
    sha = repo.merge("apps/api/routers/x.py", "x\n")
    r = repo.run_for(sha)
    assert r.returncode == 0, r.stdout + r.stderr
    assert repo.deployed
    assert f"Render accepted the request to deploy {sha[:9]} (HTTP 200)" in r.stdout
    assert repo.asked == [f"{HOOK}&ref={sha}"], "the request does not name the commit whose migrations have run"
    _never_prints_the_hook(r)


def test_a_hook_address_with_no_question_mark_still_names_the_commit(repo: Repo):
    sha = repo.merge("apps/api/routers/x.py", "x\n")
    r = repo.run_for(sha, hook="https://hook.invalid/deploy/srv-secret")
    assert r.returncode == 0, r.stdout + r.stderr
    assert repo.asked == [f"https://hook.invalid/deploy/srv-secret?ref={sha}"]


@pytest.mark.parametrize("later_path", [
    "apps/api/migrations/792_new.sql",       # the case that broke production: a newer migration
    "apps/api/routers/y.py",                 # newer backend code
    "docs/open-items/README.md",             # a docs change still runs the migration job, so its run deploys
    ".github/workflows/backend-ci.yml",
])
def test_when_main_has_moved_on_to_a_backend_commit_nothing_is_deployed_from_here(repo: Repo, later_path: str):
    sha = repo.merge("apps/api/routers/x.py", "x\n")
    newer = repo.merge(later_path, "later\n")
    r = repo.run_for(sha)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not repo.deployed, "an older run asked Render to build a newer commit whose migrations may not have run"
    assert newer[:9] in r.stdout and "Nothing was deployed from here" in r.stdout
    _never_prints_the_hook(r)


def test_a_backend_commit_behind_frontend_ones_still_counts(repo: Repo):
    sha = repo.merge("apps/api/routers/x.py", "x\n")
    repo.merge("apps/web/app/page.tsx", "web\n")
    repo.merge("apps/api/migrations/792_new.sql", "later\n")
    repo.merge("apps/marketing/app/page.tsx", "site\n")
    r = repo.run_for(sha)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not repo.deployed


def test_when_main_has_moved_on_only_in_the_frontends_the_api_is_deployed(repo: Repo):
    sha = repo.merge("apps/api/routers/x.py", "x\n")
    repo.merge("apps/web/app/page.tsx", "web\n")
    repo.merge("apps/marketing/app/page.tsx", "site\n")
    r = repo.run_for(sha)
    assert r.returncode == 0, r.stdout + r.stderr
    assert repo.deployed, "a frontend-only commit never deploys the API, so holding back here would leave it undeployed"
    assert repo.asked == [f"{HOOK}&ref={sha}"]
    _never_prints_the_hook(r)


def test_when_main_cannot_be_read_nothing_is_deployed_and_the_step_fails(repo: Repo, tmp_path: Path):
    sha = repo.merge("apps/api/routers/x.py", "x\n")
    r = repo.run_for(sha, origin=tmp_path / "no-such-repository.git")
    assert r.returncode != 0
    assert not repo.deployed
    assert "could not be read" in r.stdout
    _never_prints_the_hook(r)


def test_when_this_runs_commit_is_no_longer_in_mains_history_nothing_is_deployed_and_the_step_fails(repo: Repo):
    sha = repo.merge("apps/api/routers/x.py", "x\n")
    # main is rewritten so that `sha` is not an ancestor of it any more.
    _git(repo.dev, "reset", "-q", "--hard", repo.first)
    (repo.dev / "apps/api/other.py").write_text("other\n", encoding="utf-8")
    _git(repo.dev, "add", "-A")
    _git(repo.dev, "commit", "-q", "-m", "rewritten")
    _git(repo.dev, "push", "-q", "--force", "origin", "HEAD:main")
    r = repo.run_for(sha)
    assert r.returncode != 0
    assert not repo.deployed
    assert "not in main's history" in r.stdout


def test_with_no_hook_set_nothing_is_asked_of_main_or_of_render(repo: Repo, tmp_path: Path):
    sha = repo.merge("apps/api/routers/x.py", "x\n")
    # An unreadable origin as well: with no hook the step stops before it asks main anything.
    r = repo.run_for(sha, origin=tmp_path / "no-such-repository.git", hook="")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "RENDER_DEPLOY_HOOK is not set" in r.stdout
    assert not repo.deployed


def test_the_deploy_job_checks_out_the_whole_history_before_it_asks():
    """The comparison needs this run's commit and main's newest in one repository; a shallow checkout has neither's
    ancestry, and `merge-base --is-ancestor` would then refuse every deploy."""
    job = WORKFLOW.read_text(encoding="utf-8").split("\n  deploy-api:\n", 1)[1]
    job = job.split("\n  # ", 1)[0] if "\n  #" in job else job
    checkout = job.index("uses: actions/checkout@")
    assert re.search(r"uses: actions/checkout@[^\n]+\n\s+with:\n\s+(?:#.*\n\s+)*fetch-depth: 0", job[checkout:])
    assert checkout < job.index("- name: Ask Render to deploy")
