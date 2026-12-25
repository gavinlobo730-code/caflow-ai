"""The CI selector must find the guards an apps/web-only PR can break.

WHY. `.github/workflows/backend-ci.yml` skipped every python guard on a diff
that touched no `apps/api` file, and announced it: "the required jobs will
report green without running". A module conversion during the redesign is
exactly that diff, so the guard written to catch a screen that stops calling
its engine was switched off by the PR that would do it. The
`browser-contract` job closes that, and it decides what to run by calling
`scripts/ci/tests_reading_the_browser.py`.

That script is now load-bearing, so it gets a guard of its own. Two properties
matter and each has failed somewhere in this repo before:

  * IT MUST FOLLOW IMPORTS. `test_the_redesign_cannot_orphan_an_endpoint.py`
    builds no path of its own — it imports `_sources`, `_routes` and
    `_pattern` from `test_every_mounted_endpoint_has_a_way_in`. A selector
    that greps for the path expression misses the single most important guard
    in the set while looking like it works.

  * IT MUST NEVER RETURN NOTHING. An empty list handed to pytest collects the
    WHOLE suite, which is the cost this job exists to avoid, and it would pass
    — so "found nothing" has to be a loud failure, not a quiet one.

Deliberately NOT asserted: an exact module count. The list is derived so a
guard added later joins it, and pinning the number would fail every time
somebody writes a test — which teaches people to edit the number rather than
read the failure.
"""
from __future__ import annotations

import importlib.util
import pathlib
import re
import subprocess
import sys

import pytest

API_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = API_ROOT / "scripts" / "ci" / "tests_reading_the_browser.py"


def _load():
    spec = importlib.util.spec_from_file_location("_selector", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_the_selector_script_exists() -> None:
    assert SCRIPT.is_file(), (
        f"{SCRIPT} has moved — backend-ci.yml's browser-contract job calls it by "
        "path and would fail the run. Update the workflow, do not delete this test."
    )


def test_it_finds_the_guard_that_builds_the_path_itself() -> None:
    names = {p.name for p in _load().modules_reading_the_browser()}
    assert "test_every_mounted_endpoint_has_a_way_in.py" in names


def test_it_follows_imports_to_a_guard_with_no_path_of_its_own() -> None:
    """The orphan-endpoint guard is reached only through its import."""
    module = _load()
    names = {p.name for p in module.modules_reading_the_browser()}

    target = "test_the_redesign_cannot_orphan_an_endpoint.py"
    assert target in names, (
        f"{target} is missing from the CI selection. It is THE guard for the "
        "redesign and it has no apps/web path of its own — it imports one. A "
        "selector that stopped following imports would drop it silently."
    )

    # Prove the import step is what puts it there, so this test fails if the
    # transitive walk is removed even when the result happens to look right.
    source = (API_ROOT / "tests" / target).read_text()
    assert not module._BUILDS_WEB_PATH.search(source), (
        f"{target} now builds the apps/web path directly, so it would be found "
        "without the import walk. That is fine, but this test no longer proves "
        "the walk works — point it at another importer or delete it."
    )


def test_it_covers_the_marketing_frontend_too() -> None:
    """apps/marketing is a second frontend with the same hole one dir over."""
    names = {p.name for p in _load().modules_reading_the_browser()}
    target = "test_the_marketing_site_says_what_the_product_does.py"
    assert target in names, (
        f"{target} reads apps/marketing and is not selected. A marketing-only "
        "PR touches no apps/api file, so the full suite skips and this guard "
        "would never run on the diff it exists to check."
    )


def test_a_comment_mentioning_apps_web_is_not_a_read(tmp_path: pathlib.Path) -> None:
    """Matching the bare string finds ~89 modules; most only talk about it.

    Held on a synthetic tests directory and not on this repository's own count of files that mention the path against files that read it:
    that comparison needed at least one file in the suite to talk about `apps/web` without reading it, so it failed on the day every such
    file became a reader (a guard that reads the screen's type, POST-A-272), which says nothing about the selector."""
    module = _load()
    (tmp_path / "test_reads.py").write_text('import pathlib\nROOT = pathlib.Path(__file__).parents[3] / "apps" / "web"\n')
    (tmp_path / "test_talks.py").write_text('"""Mentions apps/web only in prose, and in a # apps/web comment."""\n# apps/web\nx = 1\n')
    (tmp_path / "test_imports_a_reader.py").write_text("from test_reads import ROOT\n")
    original = module.TESTS
    module.TESTS = tmp_path
    try:
        selected = sorted(p.name for p in module.modules_reading_the_browser())
    finally:
        module.TESTS = original
    assert selected == ["test_imports_a_reader.py", "test_reads.py"], (
        "The selector is matching prose rather than the path expression, which "
        "would pull most of the suite into a job that exists to stay small.")


def test_finding_nothing_is_a_failure_not_an_empty_run(tmp_path: pathlib.Path) -> None:
    """An empty argv makes pytest collect everything — that must not happen."""
    # Matched by SHAPE rather than by the exact pattern string: the pattern
    # legitimately changes (it gained "marketing" on 16-09-2026) and a test
    # that pins its spelling silently stops patching anything. The assert
    # below is what caught that, so keep it.
    broken, n = re.subn(
        r"^_BUILDS_WEB_PATH = re\.compile\(.*$",
        "_BUILDS_WEB_PATH = re.compile(r'ZZZ_MATCHES_NOTHING')",
        SCRIPT.read_text(),
        count=1,
        flags=re.MULTILINE,
    )
    assert n == 1, "_BUILDS_WEB_PATH assignment not found — rewrite this test"

    # ⚠️ NOT IN `tests/`. `test_a_file_in_tests_is_a_test_or_a_named_helper` reads every file in that folder and, under pytest-xdist,
    # runs on another worker at the same moment: it listed this copy, this `finally` deleted it, and that test failed with
    # FileNotFoundError (seen once in 30,000 tests; POST-A-363). The script finds the tests and the web app by its OWN location
    # (`parents[2] / "tests"`, `parents[3] / "apps" / "web"`), so the copy goes at the same depth inside a temporary tree that
    # holds an empty `tests/` and no web app: a selector that finds nothing, which is the case this test is about. (Written in
    # `tests/`, the same lookups resolved to a folder that does not exist and the test passed by accident of the path; patching
    # the web-path pattern alone no longer empties the result, because the script has a second way to recognise a web read.)
    root = tmp_path / "apps" / "api"
    (root / "tests").mkdir(parents=True)
    (root / "scripts" / "ci").mkdir(parents=True)
    tmp = root / "scripts" / "ci" / "tests_reading_the_browser.py"
    tmp.write_text(broken)
    try:
        run = subprocess.run(
            [sys.executable, str(tmp)], capture_output=True, text=True
        )
    finally:
        tmp.unlink(missing_ok=True)

    assert run.returncode != 0, "a selector that finds nothing must exit non-zero"
    assert not run.stdout.strip(), "it must print no module names"


def _run(result: str, *, web: str, api: str) -> int:
    """The gate's step, asked with one set of answers: 0 where the step would not run, and what it exits with where it would."""
    text = (pathlib.Path(__file__).resolve().parents[3] / ".github" / "workflows" / "backend-ci.yml").read_text(encoding="utf-8")
    gate = text.split("    name: pytest — mock mode (Python 3.11)\n", 1)[1].split("\n  migrations-part:", 1)[0]
    assert re.search(r"^    needs: \[[^\]]*\bbrowser-contract\b[^\]]*\]$", gate, re.M), "the required check does not wait for the guards"
    step = gate.split("      - name: The guards that read a web app passed\n", 1)[1].split("\n      - ", 1)[0]
    asked = " ".join(step.split("if: >-\n", 1)[1].split("        env:", 1)[0].split())
    for name, value in (("needs.browser-contract.result", result), ("needs.scope.outputs.web", web), ("needs.scope.outputs.api", api)):
        asked = asked.replace(name, repr(value))
    assert re.fullmatch(r"[\w\s'()=!&|]+", asked), asked
    return 1 if eval(asked.replace("&&", " and ").replace("||", " or ")) and "exit 1" in step else 0  # noqa: S307 - our own expression


@pytest.mark.parametrize("result,web,api,fails", [
    ("failure", "true", "false", True), ("cancelled", "true", "false", True), ("skipped", "true", "false", True),
    ("success", "true", "false", False), ("skipped", "true", "true", False), ("skipped", "false", "true", False),
    ("skipped", "false", "false", False)])
def test_a_web_only_change_does_not_pass_the_required_check_while_these_guards_are_red(result, web, api, fails):
    """POST-C-015: they were no required check of their own, so a web-only pull request merged with them red."""
    assert bool(_run(result, web=web, api=api)) is fails
