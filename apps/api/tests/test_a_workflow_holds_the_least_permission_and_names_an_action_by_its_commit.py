"""Every GitHub workflow says what its token may do, and names every outside action by its commit (POST-A-909).

A workflow with no `permissions` block runs with the repository's default token, which may be able to write; five had none. And an
action named by a tag (`actions/checkout@v7`) is whatever its author's tag points at on the day it runs, inside a job that holds the
production database's address: every one was named that way. A commit cannot be moved. Dependabot reads the version in the comment
beside the commit and raises both together.
"""
from __future__ import annotations

import pathlib
import re

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_WORKFLOWS = sorted((_ROOT / ".github" / "workflows").glob("*.yml"))
_USES = re.compile(r"^\s*(?:- )?uses:\s*(\S+)(.*)$")


def _read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def _top_permissions(text: str) -> dict[str, str] | None:
    """The workflow's own block, read off its indentation (no YAML reader is installed): None where it has none or a blanket one."""
    found = re.search(r"(?m)^permissions:[ \t]*(\{\})?[ \t]*\n((?:[ \t]+[^\n]*\n|[ \t]*#[^\n]*\n)*)", text)
    if found is None or not (found[1] or found[2].strip()):
        return None
    return dict(re.findall(r"(?m)^  ([a-z-]+):\s*([a-z]+)", found[2]))


def _jobs(text: str) -> list[str]:
    return re.findall(r"(?m)^  ([A-Za-z0-9_-]+):[ \t]*$", text[re.search(r"(?m)^jobs:$", text).end():])


def test_the_workflows_are_there_to_be_read():
    assert len(_WORKFLOWS) >= 15


@pytest.mark.parametrize("path", _WORKFLOWS, ids=lambda p: p.stem)
def test_a_workflow_names_its_permissions_at_the_top_and_gives_itself_nothing_to_write_there(path):
    top = _top_permissions(_read(path))
    assert top is not None, f"{path.name} has no top-level permissions block, or a blanket one"
    writes = [k for k, v in top.items() if v == "write"]
    assert not writes or path.name in _WRITES_AT_THE_TOP, (
        f"{path.name} gives every job {writes}: name a write on the one job that needs it, with the reason beside it")


#: A workflow whose only job is the one that writes, so the top is that job's own.
_WRITES_AT_THE_TOP = {p.name for p in _WORKFLOWS if len(_jobs(_read(p))) == 1}


def test_the_reader_tells_the_kinds_of_block_apart():
    assert _top_permissions("name: x\njobs:\n") is None
    assert _top_permissions("permissions: write-all\njobs:\n") is None
    assert _top_permissions("permissions: {}\n\njobs:\n") == {}
    assert _top_permissions("permissions:\n  contents: read\n  actions: write\n\njobs:\n") == {"contents": "read", "actions": "write"}


@pytest.mark.parametrize("path", _WORKFLOWS, ids=lambda p: p.stem)
def test_an_outside_action_is_named_by_its_commit_with_its_version_beside_it(path):
    loose = []
    for number, line in enumerate(_read(path).splitlines(), 1):
        found = _USES.match(line)
        if not found or found[1].startswith("./"):
            continue
        if not re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", found[1]) or not re.fullmatch(r"\s+# v\d[\w.]*", found[2]):
            loose.append(f"{path.name}:{number} {line.strip()}")
    assert not loose, "an action named by a tag can be moved by its author:\n" + "\n".join(loose)


def test_one_action_is_one_commit_everywhere():
    seen: dict[str, set[str]] = {}
    for path in _WORKFLOWS:
        for line in _read(path).splitlines():
            found = _USES.match(line)
            if found and "@" in found[1]:
                name, commit = found[1].split("@")
                seen.setdefault(name, set()).add(commit)
    assert seen and not {k: v for k, v in seen.items() if len(v) > 1}


def test_dependabot_raises_the_actions_and_the_owners_file_names_both_places():
    assert '- package-ecosystem: "github-actions"' in _read(_ROOT / ".github" / "dependabot.yml")
    owners = [line.split() for line in _read(_ROOT / ".github" / "CODEOWNERS").splitlines() if line and not line.startswith("#")]
    assert {o[0] for o in owners} == {"/apps/api/migrations/", "/.github/"} and all(o[1].startswith("@") for o in owners)
