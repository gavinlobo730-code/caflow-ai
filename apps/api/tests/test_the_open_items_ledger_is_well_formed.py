"""The open-items ledger (docs/open-items/) stays one line per item, with stable ids, and says nothing false about itself.

WHY THIS EXISTS

    On 2-7 October 2026 the audit, finding, "what is left" and plan documents (about 4 MB, none of them
    kept in step with the others) were replaced as the answer to "what is still open?" by six files of
    one-line items: before or after the demo, times three buckets of who must act. The point of the change is
    that a new session, or one that has just been compacted, can find everything still to do in ONE place.
    That only holds while the place stays well formed, so this test states the rules the ledger relies on
    rather than any particular item:

      * an item is exactly one line, `- **PRE-A-001** · `theme` · priority ...`, in the file its id belongs to
        (PRE-A in pre-demo-A-mine.md, POST-C in post-demo-C-yours.md, ...);
      * ids are unique across all six files, the new-findings file and the parked file and are never reused by a different
        item (the test cannot see history, so it checks only uniqueness; the README says never renumber);
      * THE BACKLOG DOES NOT GROW (the owner's rule of 7 November 2026): a backlog file may hold only an id that was in the
        ledger on the evening of 5 November 2026 (`tests/fixtures/ledger_backlog_baseline.txt`); a finding made later is
        written in `new-findings.md`, which is counted apart so the backlog's number shows progress on its own;
      * every line names an allowed theme and priority and has a bold title;
      * an id cited in the README's lists or in decisions-and-strategy.md exists (closing an item without
        removing it from those lists leaves a dangling reference, which is how an index rots);
      * every before-the-demo item appears in the README's ordered checklist (a new pre-demo item that
        nobody put in the checklist is invisible to the person working through it);
      * the generated counts block in the README is current (`python3 scripts/open_items_counts.py`);
      * the ledger carries no secret-looking string and no model identifier, because the repository is
        public.

    It deliberately does NOT check an item's facts: that is what reading the code is for, and the README says
    each line was verified on a stated date and goes stale.
"""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
LEDGER = REPO / "docs" / "open-items"
SECTIONS = {
    "pre-demo-A-mine.md": "PRE-A",
    "pre-demo-B-ours.md": "PRE-B",
    "pre-demo-C-yours.md": "PRE-C",
    "post-demo-A-mine.md": "POST-A",
    "post-demo-B-ours.md": "POST-B",
    "post-demo-C-yours.md": "POST-C",
}
#: The new-findings file holds a finding of any kind made from 6 November 2026 on, so it takes an id of any of the six prefixes.
NEW_FINDINGS_FILE = "new-findings.md"
#: The ids the backlog held on the evening of 5 November 2026 (IST): the only ids a backlog file or the parked file may hold.
BASELINE = REPO / "apps" / "api" / "tests" / "fixtures" / "ledger_backlog_baseline.txt"
#: A line born `POST-A`/`PRE-A` that waits on someone lives in the B file of its phase (the owner's rule of 30-11-2026: the A files hold only what Claude can do
#: with no one's help). Its id keeps the letter it was born with because ids are never renumbered, so the B files accept A ids and the A files accept nothing else.
BORN_A_IN_B = {"pre-demo-B-ours.md": ("PRE-A",),
               # a line born C whose work is Claude's but which waits (a session with the owner, or an outside event) is Claude's build that cannot start by itself, so it
               # sits here and not among the owner's own tasks (25-12-2026, when the owner said the A files hold only what depends on nobody but Claude)
               "post-demo-B-ours.md": ("POST-A", "POST-C"),
               # and the mirror image, 30-11-2026: a line born B that the owner decided to build, with nothing more needed from anyone, is in the A file
               # and, 24-12-2026, a line born C that turned out to need no one: the owner agreed to have every "only you" item re-checked, and one whose text is now
               # stored, or that never needed a person, comes to Claude's list with its id (`a_file_problems` still refuses one that waits on someone)
               "pre-demo-A-mine.md": ("PRE-B", "PRE-C"), "post-demo-A-mine.md": ("POST-B", "POST-C")}

#: The owner's two set-aside groups (30-11-2026): money and marketing and website. They hold a line of ANY letter and phase, with its id unchanged, and are not counted as open.
LATER_FILES = ("money-later.md", "marketing-website-later.md", "lawyer-later.md", "insta-ideas.md")

#: The owner's documents group (14-12-2026): every item that waits on a document or a file the owner sends. Any letter and phase, ids unchanged,
#: and counted in the open numbers as its own column.
DOCUMENTS_FILE = "documents-to-receive.md"

#: The owner's official-login group (27-12-2026): every item that needs somebody signed in to a government portal. The documents group's rules, for the same reasons.
LOGINS_FILE = "needs-a-login.md"

#: The parked file holds after-demo items of any letter, never a pre-demo one (README, "post-demo-parked.md").
PARKED_FILE = "post-demo-parked.md"
PARKED_PREFIXES = {"POST-A", "POST-B", "POST-C"}
THEMES = {
    "gst-returns", "gst-einvoice-eway", "tds-tcs", "income-tax-itr", "payroll-statutory",
    "accounting-gl-reporting", "banking", "sales-purchase-docs", "inventory-fixed-assets", "ai",
    "security-access-rls", "platform-ops-ci-deploy", "frontend-ux", "marketing-commercial-legal",
    "filing-integrations-registrations", "schema-data-migrations", "docs-hygiene",
    "demo-and-onboarding", "dependencies", "other",
}
ITEM = re.compile(
    r"^- \*\*(?P<id>(?P<prefix>(?:PRE|POST)-[ABC])-\d{3,4})\*\* · `(?P<theme>[a-z\-]+)` · (?P<prio>high|normal|low)\b"
)
ANY_ID = re.compile(r"\b((?:PRE|POST)-[ABC]-\d{3,4})\b")
SECRETISH = re.compile(
    r"eyJ[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|whsec_[A-Za-z0-9]{10,}"
    r"|\b(?:password|passwd|secret|token)\s*[:=]\s*[\"']?[A-Za-z0-9/+_-]{12,}",
    re.I,
)
MODEL_NAME = re.compile(r"claude-(?:opus|sonnet|haiku|fable)|\b(?:Opus|Sonnet|Haiku|Fable)\s*[0-9]", re.I)


def _lines(name: str):
    return (LEDGER / name).read_text(encoding="utf-8").splitlines()


def _items():
    """Yield (file, line_no, line, match-or-None) for every bullet in the section files."""
    for name in [*SECTIONS, NEW_FINDINGS_FILE, PARKED_FILE, *LATER_FILES, DOCUMENTS_FILE, LOGINS_FILE]:
        for n, line in enumerate(_lines(name), 1):
            if line.startswith("- "):
                yield name, n, line, ITEM.match(line)


def test_the_ledger_has_its_files():
    for name in [*SECTIONS, NEW_FINDINGS_FILE, PARKED_FILE, *LATER_FILES, DOCUMENTS_FILE, LOGINS_FILE, "README.md", "progress.md", "decisions-and-strategy.md", "checked-closed.md", "deletion-plan.md", "coming-soon.md", "decisions-taken-2026-10-14.md", "owner-list.md", "depends-on-something.md"]:
        assert (LEDGER / name).is_file(), f"docs/open-items/{name} is missing"


def test_every_bullet_in_a_section_file_is_a_well_formed_item_in_the_right_file():
    bad = []
    seen_any = 0
    for name, n, line, m in _items():
        seen_any += 1
        if not m:
            bad.append(f"{name}:{n} is not `- **ID** · `theme` · priority ...`: {line[:90]}")
            continue
        if name == NEW_FINDINGS_FILE:
            if m["prefix"] not in {*SECTIONS.values()}:
                bad.append(f"{name}:{n} carries id {m['id']} with a prefix the ledger does not use")
        elif name in LATER_FILES or name in (DOCUMENTS_FILE, LOGINS_FILE):
            pass  # any letter, any phase: the owner set these aside, or grouped them by what they wait on, with their ids
        elif name == PARKED_FILE:
            if m["prefix"] not in PARKED_PREFIXES:
                bad.append(f"{name}:{n} carries id {m['id']}: a pre-demo item is never parked")
        elif m["prefix"] != SECTIONS[name] and m["prefix"] not in BORN_A_IN_B.get(name, ()):
            bad.append(f"{name}:{n} carries id {m['id']} but this file holds {SECTIONS[name]}-NNN")
        if m["theme"] not in THEMES:
            bad.append(f"{name}:{n} {m['id']} has unknown theme `{m['theme']}`")
        if " — **" not in line or ".** " not in line:
            bad.append(f"{name}:{n} {m['id']} has no bold `Title.` after the em dash")
    assert seen_any > 0, "no items found at all: the collector is broken"
    assert not bad, "\n".join(bad[:25])


def test_the_a_files_hold_only_what_claude_can_do_with_no_ones_help():
    """The owner's rule of 30-11-2026. A line lettered A that waits on the owner for a document, a reading or a decision (`waits on owner`), needs the owner's hands
    (`live session`) or is `held` is not in an A file: it is in the B file of its phase, still carrying its A id. A count of 'Claude can do alone' that included them
    read 72 and was true of 33; the README reports the true number, so a line that waits must not drift back."""
    spec = importlib.util.spec_from_file_location("open_items_counts", REPO / "scripts" / "open_items_counts.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    assert mod.a_file_problems(LEDGER) == []
    # The A file has been empty since 31-12-2026, when its last item closed, so the collector is shown to read lines on the file that still has the most.
    assert sum(1 for _ in mod.read_items(LEDGER / "post-demo-B-ours.md")) > 0, "no line was read: the collector is broken"


def test_the_backlog_does_not_grow_a_finding_made_since_5_november_goes_to_the_new_findings_file():
    baseline = {ln.strip() for ln in BASELINE.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}
    assert len(baseline) > 600, f"{BASELINE.name} lost its ids ({len(baseline)})"
    grown = []
    for name, n, _line, m in _items():
        if m and name != NEW_FINDINGS_FILE and name not in (*LATER_FILES, DOCUMENTS_FILE, LOGINS_FILE) and m["id"] not in baseline:
            grown.append(f"{name}:{n} {m['id']} was not in the ledger on the evening of 5 November 2026: a finding made since goes in new-findings.md")
    assert not grown, "\n".join(grown[:20])
    # and the new-findings file holds none of the backlog's ids: a line is in one list or the other
    both = [f"new-findings.md:{n} {m['id']} is a backlog id" for name, n, _l, m in _items() if m and name == NEW_FINDINGS_FILE and m["id"] in baseline]
    assert not both, "\n".join(both[:20])


def test_ids_are_unique_across_the_six_files_the_new_findings_file_and_the_parked_file():
    ids = {}
    dup = []
    for name, n, _line, m in _items():
        if not m:
            continue
        if m["id"] in ids:
            dup.append(f"{m['id']} in {name}:{n} and {ids[m['id']]}")
        ids[m["id"]] = f"{name}:{n}"
    assert not dup, "\n".join(dup)


def _all_ids() -> set[str]:
    return {m["id"] for _, _, _, m in _items() if m}


def test_no_list_cites_an_id_that_no_longer_exists():
    ids = _all_ids()
    dangling = []
    for name in ("README.md", "decisions-and-strategy.md", "depends-on-something.md"):
        text = (LEDGER / name).read_text(encoding="utf-8")
        for cited in sorted(set(ANY_ID.findall(text))):
            if cited not in ids:
                dangling.append(f"{name} cites {cited}, which is not in any section file (closed? remove it from the list)")
    assert not dangling, "\n".join(dangling)


def test_every_pre_demo_item_is_in_the_readmes_ordered_checklist():
    readme = (LEDGER / "README.md").read_text(encoding="utf-8")
    cited = set(ANY_ID.findall(readme))
    missing = sorted(i for i in _all_ids() if i.startswith("PRE-") and i not in cited)
    assert not missing, f"pre-demo items missing from the README checklist: {missing}"


def test_the_generated_counts_in_the_readme_are_current():
    spec = importlib.util.spec_from_file_location("open_items_counts", REPO / "scripts" / "open_items_counts.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    readme = (LEDGER / "README.md").read_text(encoding="utf-8")
    assert mod.apply(readme, mod.render_block(LEDGER)) == readme, (
        "docs/open-items/README.md counts are out of date: run python3 scripts/open_items_counts.py"
    )


def test_the_ledger_is_safe_to_publish():
    problems = []
    for path in sorted(LEDGER.glob("*.md")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for rx, what in ((SECRETISH, "secret-looking string"), (MODEL_NAME, "model identifier")):
                m = rx.search(line)
                if m:
                    problems.append(f"{path.name}:{n} {what}: {m.group(0)[:30]}")
    assert not problems, "\n".join(problems[:20])
