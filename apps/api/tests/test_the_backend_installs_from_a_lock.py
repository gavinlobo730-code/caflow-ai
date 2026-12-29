"""The backend is built from a hash-pinned lock, and the production image holds neither the tests nor the test runner (engineering-04, ops-27).

WHAT WAS WRONG
    requirements.txt held fifteen floating `>=` lines among its pins and there was no lock, so a build next month
    could resolve to different versions from the ones the suite passed on (the environment the review ran in had
    resolved pandas to a major, 3.x, that the `>=2.0.0` was never written against). pytest sat in the production
    requirements. The Dockerfile did `COPY . .` and the build context held the whole tests/ directory and every
    production-schema snapshot in tests/fixtures.

THE SHAPE
    requirements.in            what a person edits: the direct runtime dependencies, with the ranges the old file had
    requirements.txt           pip-compile's output for it: EVERY package, pinned, with the hash of each file
    requirements-dev.in/.txt   what only the suite needs (pytest), constrained to the runtime lock's versions
    Dockerfile                 `pip install --require-hashes -r requirements.txt`; nothing else
    .dockerignore              leaves tests/ and the dev files out of the context
    .github/workflows          every pip install of the project's requirements is the same hashed command

WHAT THIS CANNOT PROVE, and what does
    That the lock is the lock pip-compile WOULD write today needs the network and PyPI, so it is not asserted here.
    What is asserted is everything that makes a lock a lock: each pin exact and hashed, the .in file satisfied by it,
    the dev lock agreeing with it, and nothing else able to install a different set. The first run of the `docker
    image` workflow builds the Dockerfile and inspects the result (no tests/, no pytest, the installed set equal to
    the lock), which is the half a unit test cannot reach.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import Version

API = Path(__file__).resolve().parents[1]
REPO = API.parents[1]
WORKFLOWS = REPO / ".github" / "workflows"


def _logical_lines(path: Path) -> list[str]:
    """requirements lines with their backslash continuations joined, comments and blanks dropped."""
    out: list[str] = []
    buf = ""
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip()
        if not buf and (not line.strip() or line.lstrip().startswith("#")):
            continue
        if line.lstrip().startswith("#") and buf:
            continue            # a `# via` comment between a pin's hash lines
        if line.endswith("\\"):
            buf += line[:-1].strip() + " "
            continue
        out.append((buf + line.strip()).strip())
        buf = ""
    assert not buf, f"{path.name} ends inside a continuation"
    return out


def _pins(path: Path) -> dict[str, tuple[str, list[str]]]:
    """canonical name -> (version, [hashes]) for every requirement in a compiled lock."""
    pins: dict[str, tuple[str, list[str]]] = {}
    for line in _logical_lines(path):
        if line.startswith("-"):
            continue
        hashes = re.findall(r"--hash=sha256:([0-9a-f]+)", line)
        body = re.sub(r"\s*--hash=\S+", "", line).strip()
        req = Requirement(body)
        specs = list(req.specifier)
        assert len(specs) == 1 and specs[0].operator == "==", (
            f"{path.name}: {line[:80]!r} is not pinned with ==. A lock holds nothing else.")
        pins[canonicalize_name(req.name)] = (specs[0].version, hashes)
    return pins


RUNTIME = API / "requirements.txt"
DEV = API / "requirements-dev.txt"

#: The fewest packages the runtime lock can hold and still have been parsed. It exists to catch a parse that found
#: almost nothing, not to count the lock: it was 80 against 86 locked packages, and xhtml2pdf 0.2.28 stopped depending
#: on pyHanko (its PDF-signing toolkit) and with it on aiohttp, oscrypto, asn1crypto, python-bidi, uritools, yarl,
#: multidict, frozenlist, propcache, aiosignal, aiohappyeyeballs, attrs and pyhanko-certvalidator, which took the lock to
#: 73 on 2 Nov 2026 with no import of any of the fourteen in this tree. A floor tied to the count fails on every
#: dependency that sheds its own dependencies, so it sits well below the count.
RUNTIME_LOCK_FLOOR = 70


def test_the_lock_files_exist_beside_the_files_they_are_compiled_from():
    for name in ("requirements.in", "requirements.txt", "requirements-dev.in", "requirements-dev.txt"):
        assert (API / name).is_file(), name


@pytest.mark.parametrize("lock", [RUNTIME, DEV], ids=lambda p: p.name)
def test_every_requirement_is_pinned_exactly_and_carries_a_hash_of_every_file(lock):
    pins = _pins(lock)
    assert len(pins) >= (RUNTIME_LOCK_FLOOR if lock is RUNTIME else 4), "the parse found almost nothing"
    unhashed = [n for n, (_, hashes) in pins.items() if not hashes]
    assert not unhashed, f"pinned but not hashed (pip --require-hashes would refuse the file): {unhashed}"
    bad = [(n, h) for n, (_, hs) in pins.items() for h in hs if not re.fullmatch(r"[0-9a-f]{64}", h)]
    assert not bad, bad


def test_the_lock_says_it_was_compiled_for_the_version_of_python_the_image_runs():
    dockerfile = (API / "Dockerfile").read_text(encoding="utf-8")
    image = re.search(r"^FROM python:(\d+\.\d+)", dockerfile, re.M)
    assert image, "the Dockerfile no longer starts from a python:X.Y image"
    for lock in (RUNTIME, DEV):
        head = lock.read_text(encoding="utf-8")[:400]
        assert f"pip-compile with Python {image.group(1)}" in head, (
            f"{lock.name} was compiled for a different Python from the image's {image.group(1)}; the resolution "
            "of a package with a version-specific dependency can differ")


# ── the .in file and the lock agree ────────────────────────────────────────────

def test_every_direct_dependency_is_in_the_lock_at_a_version_the_range_allows():
    pins = _pins(RUNTIME)
    direct = [Requirement(line) for line in _logical_lines(API / "requirements.in")]
    assert len(direct) >= 20
    for req in direct:
        name = canonicalize_name(req.name)
        assert name in pins, f"{req.name} is in requirements.in and not in the lock: recompile (see requirements.in)"
        version = pins[name][0]
        assert req.specifier.contains(version, prereleases=True), (
            f"{req.name}{req.specifier} does not allow the locked {version}: the two files disagree")


def test_the_ranges_the_old_file_had_are_the_ranges_the_in_file_has():
    """The lock records what the ranges resolve to; it must not quietly tighten or loosen them, and it must not let a
    range jump a major version unseen. Only RANGES are held: this list also quoted three exact pins (fastapi, gunicorn,
    python-multipart) as "this change bumps nothing", which was true on the day the lock was introduced and made every
    later bump of those three, Dependabot's included, fail a guard that is about ranges (2 Oct 2026). An exact pin moves
    by editing the file and recompiling; a range moving is the thing worth stopping.

    TWO KINDS OF RANGE, AND THE SECOND IS NOT HELD AT ONE VERSION (26 Nov 2026, POST-A-560). httpx and google-genai
    carry an UPPER bound, and that bound is the guard (httpx 0.28 changed how a client is built; google-genai 2 is a
    different library), so each is held exactly. pydantic, pandas and reportlab carry only a MINIMUM, and a minimum is
    exactly what Dependabot's python group raises each week to the version it locks: the test used to quote the minimum
    to the patch (`pydantic>=2.14.2`), so the first routine bump of any of the three failed it, which it did on
    pull request 1196 with nothing wrong in the bump. What matters about a minimum is that it stays a plain minimum
    (nobody adds an upper bound, which would freeze the library behind the lock), that it is never LOWERED below what
    the lock was built on (that would let an older, different version satisfy the file), and that it stays in the same
    major version (a jump from pydantic 2 to 3 is a decision, not a weekly bump). Each is held to those three."""
    by_name: dict[str, list[Requirement]] = {}
    for line in _logical_lines(API / "requirements.in"):
        requirement = Requirement(line)
        by_name.setdefault(canonicalize_name(requirement.name), []).append(requirement)

    held_exactly = {"httpx": ">=0.27.0,<0.28.0", "google-genai": ">=1.0.0,<2.0.0"}
    for name, spec in held_exactly.items():
        assert any(r.specifier == SpecifierSet(spec) for r in by_name.get(name, [])), (
            f"{name}{spec} changed: a range the lock was introduced with moved")

    # The minimums the lock was built on (pydantic 2.14.2, pandas 3.1.0, reportlab 5.1.0, quoted on 2 Nov 2026). The lock
    # held pandas 3.0.6 and reportlab 5.0.1 before that, so no major version moved; the owner approved the change.
    floors = {"pydantic": "2.14.2", "pandas": "3.1.0", "reportlab": "5.1.0"}
    for name, floor in floors.items():
        assert by_name.get(name), f"{name} is no longer a direct dependency: this guard has nothing to hold"
        for requirement in by_name[name]:
            clauses = list(requirement.specifier)
            assert [c.operator for c in clauses] == [">="], (
                f"{requirement} is no longer a plain minimum: an upper bound or another clause was added")
            minimum = Version(clauses[0].version)
            assert minimum >= Version(floor), f"{requirement} was LOWERED below {floor}, the minimum the lock was built on"
            assert minimum.major == Version(floor).major, (
                f"{requirement} jumped a major version from {floor}: that is a decision, not a weekly bump")


def test_the_range_guard_catches_what_it_is_for_and_lets_a_routine_bump_through():
    """The restated guard is only worth having if it still fails on an accidental move. Run on made-up lines."""
    def moves(line: str, floor: str = "2.14.2") -> bool:
        requirement = Requirement(line)
        clauses = list(requirement.specifier)
        if [c.operator for c in clauses] != [">="]:
            return True
        minimum = Version(clauses[0].version)
        return minimum < Version(floor) or minimum.major != Version(floor).major

    assert not moves("pydantic>=2.14.2")                 # the floor itself
    assert not moves("pydantic>=2.14.4")                 # a routine bump, the one Dependabot made
    assert not moves("pydantic[email]>=2.15.0")          # a minor bump, the extra kept
    assert moves("pydantic>=2.14.2,<2.15")               # an upper bound was added
    assert moves("pydantic>=2.0.0")                      # lowered below the floor
    assert moves("pydantic>=3.0.0")                      # a major jump
    assert moves("pydantic==2.14.4")                     # no longer a range at all


def test_the_runtime_set_holds_no_test_only_package():
    runtime, dev = _pins(RUNTIME), _pins(DEV)
    assert "pytest" in dev and "pytest" not in runtime
    for name in ("pytest", "pluggy", "iniconfig"):
        assert name not in runtime, f"{name} is test-only and is in the production lock"
    direct = {canonicalize_name(Requirement(l).name) for l in _logical_lines(API / "requirements.in")}
    assert "pytest" not in direct


def test_the_dev_lock_never_disagrees_with_the_runtime_lock():
    """The suite must run against the versions production runs. A package in both is pinned once, to one version."""
    runtime, dev = _pins(RUNTIME), _pins(DEV)
    differ = {n: (runtime[n][0], dev[n][0]) for n in runtime.keys() & dev.keys() if runtime[n][0] != dev[n][0]}
    assert not differ, f"CI would test a different version from the one the image installs: {differ}"
    assert "-c requirements.txt" in (API / "requirements-dev.in").read_text(encoding="utf-8")


# ── the image ──────────────────────────────────────────────────────────────────

def test_the_dockerfile_installs_the_runtime_lock_with_hashes_and_nothing_else():
    text = (API / "Dockerfile").read_text(encoding="utf-8")
    installs = [l for l in text.splitlines() if re.match(r"\s*RUN\s+.*pip install", l)]
    assert installs, "the Dockerfile no longer installs anything with pip"
    for line in installs:
        assert "--require-hashes" in line, f"an unhashed install in the image: {line.strip()}"
        assert "-r requirements.txt" in line and "requirements-dev" not in line
    assert "requirements-dev" not in "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def test_the_build_context_leaves_out_the_tests_and_the_dev_files():
    entries = {l.strip() for l in (API / ".dockerignore").read_text(encoding="utf-8").splitlines()
               if l.strip() and not l.startswith("#")}
    assert "tests/" in entries or "tests" in entries, "the image would carry the whole test suite and its fixtures"
    for dev in ("requirements-dev.txt", "requirements-dev.in", "requirements.in"):
        assert dev in entries, dev
    # And the three things the image DOES need are not caught by an over-eager pattern.
    for needed in ("requirements.txt", "migrations", "migrations/", "main.py"):
        assert needed not in entries, f"{needed} is excluded from the image"


def test_nothing_the_image_runs_imports_the_test_suite_or_its_runner():
    """tests/ and pytest are not in the image, so a runtime module that imported either would fail on Render and
    pass here. Source scan over what `COPY . .` leaves: every top-level module and package except tests/, scripts/
    (not imported by the app) and migrations/."""
    skip = {"tests", "scripts", "migrations", "__pycache__"}
    offenders = []
    scanned = 0
    for path in API.rglob("*.py"):
        rel = path.relative_to(API)
        if rel.parts[0] in skip or any(p.startswith(".") for p in rel.parts):
            continue
        scanned += 1
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            if any(n.split(".")[0] in {"pytest", "tests", "_pytest"} for n in names):
                offenders.append(f"{rel}:{node.lineno}")
    assert scanned > 300, "the walk found almost nothing"
    assert not offenders, f"the image would not start: {offenders}"


# ── CI ─────────────────────────────────────────────────────────────────────────

def _project_installs(path: Path) -> list[str]:
    out = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("#"):
            continue
        if re.search(r"pip install\b.*-r\s+\S*requirements\S*\.txt", line):
            out.append(line)
    return out


def test_every_workflow_install_of_the_project_requirements_is_hashed_and_names_the_dev_lock():
    seen = 0
    for wf in sorted(WORKFLOWS.glob("*.yml")):
        for line in _project_installs(wf):
            seen += 1
            assert "--require-hashes" in line, f"{wf.name}: an install that checks no hashes: {line}"
            assert "requirements.txt" in line
            if wf.name == "backend-ci.yml":
                assert "requirements-dev.txt" in line, f"{wf.name}: CI would have no test runner: {line}"
    assert seen >= 3, "the backend CI no longer installs from the requirements files at all"


def test_the_backend_ci_cache_is_keyed_on_both_locks():
    text = (WORKFLOWS / "backend-ci.yml").read_text(encoding="utf-8")
    keyed = re.findall(r"cache-dependency-path: \|\n\s+apps/api/requirements\.txt\n\s+apps/api/requirements-dev\.txt", text)
    assert len(keyed) == text.count("cache: \"pip\""), (
        "a setup-python cache keyed on only one lock restores a stale environment when the other changes")


def test_the_image_workflow_builds_the_dockerfile_and_inspects_what_came_out():
    text = (WORKFLOWS / "docker-image.yml").read_text(encoding="utf-8")
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    assert "docker build" in code and "apps/api" in code
    assert re.search(r"test ! -e /app/tests|! test -e /app/tests|\[ ! -e /app/tests \]", code), "no check for tests/"
    assert "import pytest" in code, "no check that the test runner is absent"
    assert re.search(r"--entrypoint pip\b.*\bfreeze\b", code) and "compare_freeze_to_lock.py" in code, (
        "no check that the installed set is the lock")
    assert "import main" in code, "no check that the app starts with only the locked set"
    # Not a required check, and not on every pull request.
    assert not re.search(r"^\s*paths(-ignore)?:", code, re.M)


# ── the comparison the image workflow runs ─────────────────────────────────────

def _compare_module():
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location(
        "compare_freeze_to_lock_under_test", API / "scripts" / "ci" / "compare_freeze_to_lock.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["compare_freeze_to_lock_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


def _freeze_of(pins: dict[str, str]) -> str:
    return "\n".join(f"{name}=={version}" for name, version in sorted(pins.items())) + "\n"


def test_a_freeze_that_is_exactly_the_lock_passes():
    cmp = _compare_module()
    lock = cmp.pins_in_lock(RUNTIME.read_text(encoding="utf-8"))
    assert len(lock) >= RUNTIME_LOCK_FLOOR
    assert cmp.compare(lock, cmp.pins_in_freeze(_freeze_of(lock))) == []


def test_the_two_spellings_of_a_name_are_the_same_package():
    cmp = _compare_module()
    assert cmp.normalise("pdfminer.six") == cmp.normalise("pdfminer-six") == "pdfminer-six"
    assert cmp.normalise("PyJWT") == "pyjwt" and cmp.normalise("typing_extensions") == "typing-extensions"
    assert cmp.pins_in_freeze("pdfminer.six==20260107\nPyJWT==2.8.0\n") == {
        "pdfminer-six": "20260107", "pyjwt": "2.8.0"}


def test_pip_and_setuptools_are_not_the_locks_business():
    cmp = _compare_module()
    assert cmp.pins_in_freeze("pip==24.0\nsetuptools==65.5.1\nwheel==0.42.0\nsix==1.17.0\n") == {"six": "1.17.0"}


@pytest.mark.parametrize("change, expect", [
    (lambda d: d.pop("six"), "in the lock and NOT installed: six"),
    (lambda d: d.update(pytest="9.1.1"), "installed and NOT in the lock: pytest"),
    (lambda d: d.update(six="9.9.9"), "six: lock says"),
])
def test_every_kind_of_difference_is_named(change, expect):
    cmp = _compare_module()
    lock = {"six": "1.17.0", "idna": "3.20"}
    installed = dict(lock)
    change(installed)
    problems = cmp.compare(lock, installed)
    assert any(expect in p for p in problems), problems


def test_an_empty_comparison_is_refused_not_passed(tmp_path, monkeypatch):
    import io
    cmp = _compare_module()
    lock = tmp_path / "requirements.txt"
    lock.write_text("six==1.17.0 \\\n    --hash=sha256:" + "0" * 64 + "\n")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert cmp.main(["compare", str(lock)]) == 2
    monkeypatch.setattr("sys.stdin", io.StringIO("six==1.17.0\n"))
    assert cmp.main(["compare", str(lock)]) == 0
    monkeypatch.setattr("sys.stdin", io.StringIO("six==1.17.1\n"))
    assert cmp.main(["compare", str(lock)]) == 1


def _folders_above(tree: ast.Module) -> list[tuple[int, int]]:
    """(line, n) of every `….parents[n]` worked out while the module loads: not inside a function, which only runs where it is called."""
    found, todo = [], list(tree.body)
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents" and isinstance(node.slice, ast.Constant):
            found.append((node.lineno, node.slice.value))
        todo.extend(ast.iter_child_nodes(node))
    return found


def test_what_the_image_loads_never_counts_folders_past_its_own_root():
    """In the image `apps/api` is `/app`, so a module that asks for the repository's folder by number (`parents[3]`) raises while it loads, and passes everywhere else.
    The step that builds the law's word index did, and only the build of the image said so (30-12-2026). `.parent.parent…` stops at the root instead."""
    run = re.findall(r"^RUN python -m ([\w.]+)", (API / "Dockerfile").read_text(encoding="utf-8"), re.M)
    assert run, "the Dockerfile runs no module of ours: this test reads nothing"
    files = [API / f"{m.replace('.', '/')}.py" for m in run] + [API / "main.py"] + [
        f for d in ("core", "domain", "jobs", "middleware", "models", "repositories", "routers", "services") for f in (API / d).rglob("*.py")]
    past = [f"{f.relative_to(API)}:{line} parents[{n}]" for f in files if f.exists() for line, n in _folders_above(ast.parse(f.read_text(encoding="utf-8")))
            if n > len(f.relative_to(API).parts)]
    assert not past, past
