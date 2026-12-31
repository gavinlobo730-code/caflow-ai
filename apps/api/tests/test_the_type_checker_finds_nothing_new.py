"""The type checker reads the whole server and finds nothing, and a new finding fails here (POST-A-035).

WHY
    A figure passed where a row was expected, a value that may be None used as a date, a day sent as text to a function that asks it for its year:
    each runs until the branch that meets it, and on a money path that is a refusal or a wrong figure in front of a CA. mypy (pinned exactly in
    requirements-dev.in, configured in pyproject.toml) reads every module the server is made of.

WHAT IT WAS WORTH
    The first run over `services/` and `routers/` named two faults no test had seen. A client's Labour Welfare Fund answer could not be saved with the
    day the Act began to reach them: the request carries text and the service took a date, and the tests handed the service a date. And a repository
    method that had just been taken out as uncalled was called from inside its own class, where every test had put a stand-in for the whole class.

WHAT IS HELD
    No finding at all. The list of the first day (510 in `domain/` and `core/`, 29-11-2026) and the 1,500 or so that `services/`, `routers/`,
    `repositories/`, `models/` and `jobs/` added are gone, so there is no list to add to: put the code right, or say with `# type: ignore[kind]` and a
    reason why the checker is wrong, which it refuses once it is no longer needed.

    What the database client answers is not in the library's own types, so a small plugin says it (scripts/ci/mypy_untyped_rows.py): the last tests here
    hold it to what it claims, because a plugin that said too much would hide findings everywhere at once.

WHAT IS NOT
    A row is an untyped dict, so a wrong column name is not seen here (`test_backend_columns_exist_pg.py` asks the schema that). A function may still
    leave its parameters untyped; its body is read all the same. A date compared with a text is not refused either: `date` says it can be compared
    with anything.

    mypy is a test dependency, so a missing one is a FAILURE here, never a skip: a check that skips whenever its tool is absent is a check that CI can
    stop running without anybody seeing.
"""
from __future__ import annotations

import subprocess
import sys
import typing
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
CONFIG = API / "pyproject.toml"
PACKAGES = ("domain", "core", "middleware", "models", "repositories", "services", "jobs", "routers")


def run_mypy(*targets: str, cwd: Path = API, cache: Path | None = None, config: Path | None = None) -> tuple[int, str]:
    import mypy  # noqa: F401  (a missing tool is a failure, never a skip)
    args = [sys.executable, "-m", "mypy", "--show-error-codes", "--no-pretty"]
    if cache is not None:
        args += ["--cache-dir", str(cache)]
    if config is not None:
        args += ["--config-file", str(config)]
    proc = subprocess.run(args + list(targets), cwd=cwd, capture_output=True, text=True, timeout=900)
    return proc.returncode, proc.stdout + proc.stderr


def test_the_type_checker_finds_nothing_in_the_server(tmp_path_factory):
    code, output = run_mypy(cache=tmp_path_factory.mktemp("mypy-cache"))
    assert code == 0 and "Success: no issues found in" in output, (
        "the type checker finds something. Put it right; `python -m mypy` in apps/api shows the same lines:\n" + output[-6000:])
    read = int(output.rsplit("no issues found in", 1)[1].split()[0])
    there = sum(1 for package in PACKAGES for _ in (API / package).rglob("*.py"))
    assert read >= there, f"the checker read {read} files and the packages hold {there}: is a package missing from `files` in pyproject.toml?"


def _project(tmp_path: Path, **modules: str) -> Path:
    """A scratch project under the product's own settings, plugin included. `services__m` is services/m.py."""
    text = CONFIG.read_text(encoding="utf-8")
    text = text[text.index("[tool.mypy]"):]
    files = text[text.index("files = ["):].split("\n", 1)[0]
    settings = text.replace(files, 'files = ["."]').replace('"scripts/ci/mypy_untyped_rows.py"', f'"{API / "scripts" / "ci" / "mypy_untyped_rows.py"}"')
    (tmp_path / "pyproject.toml").write_text(settings, encoding="utf-8")
    for name, body in modules.items():
        path = tmp_path / (name.replace("__", "/") + ".py")
        path.parent.mkdir(exist_ok=True)
        (path.parent / "__init__.py").touch()
        path.write_text(body, encoding="utf-8")
    return tmp_path


def _kinds(root: Path, *targets: str) -> set[tuple[str, str]]:
    _code, output = run_mypy(*targets, cwd=root, config=root / "pyproject.toml")
    assert "Error importing plugin" not in output and "error: " in output or "Success" in output, output
    return {(line.split(":")[0], line.rsplit("[", 1)[1].rstrip("]")) for line in output.splitlines() if ": error: " in line}


def test_what_the_settings_refuse(tmp_path):
    root = _project(
        tmp_path,
        services__none="def f(x: int = None) -> int:\n    return x\n",
        services__untyped="def g(rows):\n    return 'a' + len('b')\n",
        services__never="def h(paise: int) -> bool:\n    return paise == '0'\n",
        services__maybe="def m(asked: bool) -> int:\n    if asked:\n        answer = 1\n    return answer\n",
        services__spent="x: int = 1  # type: ignore[assignment]\n",
        services__day="import datetime\nfrom typing import Optional\n\ndef keep(since: Optional[datetime.date]) -> None: ...\n\ndef route(since: Optional[str]) -> None:\n    keep(since)\n")
    assert _kinds(root) == {
        ("services/none.py", "assignment"), ("services/untyped.py", "operator"), ("services/never.py", "comparison-overlap"),
        ("services/maybe.py", "possibly-undefined"),
        ("services/spent.py", "unused-ignore"), ("services/day.py", "arg-type")}


ROWS = """from typing import Optional

def take(client_id: str) -> None: ...

def untyped(row: dict) -> None:
    take(row.get("client_id"))

def typed(row: dict[str, Optional[str]]) -> None:
    take(row.get("client_id"))

def said(row: dict[str, str]) -> None:
    take(row.get("client_id"))
"""


def test_an_untyped_row_is_untyped_outside_the_money_rules_and_a_typed_one_keeps_its_answer(tmp_path):
    root = _project(tmp_path, services__rows=ROWS, domain__rows=ROWS)
    _code, output = run_mypy(cwd=root, config=root / "pyproject.toml")
    lines = {tuple(line.split(":")[:2]) for line in output.splitlines() if ": error: " in line}
    assert lines == {("services/rows.py", "9"), ("services/rows.py", "12"), ("domain/rows.py", "6"), ("domain/rows.py", "9"), ("domain/rows.py", "12")}, output


def test_a_read_that_may_find_nothing_always_answers_and_its_row_may_still_be_missing(tmp_path):
    root = _project(tmp_path, services__one="""from supabase import Client

def one(db: Client) -> object:
    found = db.table("clients").select("id").eq("id", "x").maybe_single().execute()
    return found.data
""")
    code, output = run_mypy(cwd=root, config=root / "pyproject.toml")
    assert code == 0, output
    plain = root / "plain.toml"
    plain.write_text((root / "pyproject.toml").read_text(encoding="utf-8").replace('"pydantic.mypy", ', "").split("plugins = [")[0]
                     + "ignore_missing_imports = true\n", encoding="utf-8")
    _code, output = run_mypy(cwd=root, config=plain)
    assert "union-attr" in output, "the library now says it always answers: take the plugin's second rule out"


@pytest.mark.parametrize("module,choices,boxes", [
    ("domain.payroll.lwf", "LEFT_OUT_AS", "LeftOutAs"), ("domain.payroll.greater_chennai", "LOCAL_BODIES", "LocalBody")])
def test_a_box_offers_exactly_the_words_its_rule_knows(module, choices, boxes):
    """A box's type has to spell its words out, so they stand twice in the module: once as the rule's own tuple and once as the type."""
    m = __import__(module, fromlist=["_"])
    assert set(typing.get_args(getattr(m, boxes))) == set(getattr(m, choices))
