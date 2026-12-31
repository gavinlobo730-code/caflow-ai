"""
render.yaml must describe the environment the backend actually reads.

THE MISTAKE THIS EXISTS TO CATCH
    The manifest and the running service drifted apart with nothing to notice.
    At the point this test was written the backend read 24 environment
    variables and render.yaml declared 11 — and one of the 11
    (DOCUMENT_INTELLIGENCE_PROVIDER) was read by no code at all.

    Two of the gaps had teeth:

      * GEMINI_API_KEY was read by routers/document_intelligence_v1.py and
        declared nowhere. Image-based invoice extraction fails CLOSED — it logs
        "refusing to fabricate an extraction" and returns nothing — so a
        missing key looks like a quiet feature, not an outage.

      * ENABLE_SCHEDULER was declared with a literal value that never reached
        the service, because the service was created by hand rather than from
        this blueprint. jobs/scheduler.py stays dormant unless it reads exactly
        "true", so compliance reminders, recurring invoices and escalations
        simply never ran, and nothing said so.

    Both failure modes are silent. That is precisely the kind a test has to
    cover, because operating the system will not surface them.

WHAT IT DOES NOT DO
    It cannot see the Render dashboard, so it cannot tell you a declared
    variable is actually SET in production. It only keeps the manifest honest
    about what the code needs. Confirming the dashboard is a human step.
"""
import re
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = API_ROOT.parents[1]
MANIFEST = REPO_ROOT / "render.yaml"

# Read by the backend, deliberately NOT declared in render.yaml. Each entry is a
# reason, not a parking space — test_no_exempt_entry_is_stale fails once a name
# stops being read, so this list cannot quietly outlive its justification.
EXEMPT: dict[str, str] = {
    # scripts/smoke_api.py runs in CI (.github/workflows/smoke.yml), never in
    # the deployed service, and so does the robot CA (scripts/robot_ca, run by
    # .github/workflows/robot-ca.yml), which signs in with the same five. Declaring these on Render would put a real user's
    # password into the service's own environment — read by nothing, exposed to
    # everything the process can reach. The script skips with exit 0 when they
    # are unset, which is exactly what should happen anywhere but that workflow.
    "REPO":
        "CI-only (scripts/old_branches.py, run by hand by .github/workflows/delete-old-branches.yml, POST-A-563). The "
        "repository the old-branch clean-up reads and deletes in; the deployed service never reads it.",
    "GITHUB_ENV":
        "CI-only (scripts/ci/fetch_postgrest.py). The file GitHub gives a step to hand a variable to the steps after it; there is none on the server.",
    "SMOKE_BASE_URL":
        "CI-only (scripts/smoke_api.py, run by .github/workflows/smoke.yml). The "
        "deployed service never reads it; it names the deployment being tested.",
    "SMOKE_EMAIL":
        "CI-only (scripts/smoke_api.py). The account the smoke check signs in as, "
        "which is a property of the test run and not of the running service.",
    "SMOKE_PASSWORD":
        "CI-only (scripts/smoke_api.py). A real account's password — it belongs "
        "in a GitHub Actions secret and nowhere near the service environment.",
    "SMOKE_TOTP_SECRET":
        "CI-only (scripts/smoke_api.py). The key of the authenticator enrolled on the "
        "smoke account for the robot; a GitHub Actions secret and never a service setting.",
    "SMOKE_CLIENT_ID":
        "CI-only (scripts/smoke_api.py). Picks a client with a real ledger so the "
        "latency budgets mean something; the service has no use for it.",
    "SMOKE_START_DATE":
        "CI-only (scripts/smoke_api.py), defaulted in the script. Overrides the "
        "reporting window the smoke check asks for; not a service setting.",
    "SMOKE_END_DATE":
        "CI-only (scripts/smoke_api.py), defaulted in the script. Overrides the "
        "reporting window the smoke check asks for; not a service setting.",
    "SMOKE_TIMINGS_FILE":
        "CI-only (scripts/smoke_api.py). Where the smoke run keeps its per-endpoint "
        "timings for the workflow to upload (ops-12). Unset, nothing is written.",
    "SMOKE_DEPLOYMENT":
        "CI-only (scripts/smoke_api.py). Says whether a timings file measured the live "
        "deployment or a candidate the workflow was aimed at by hand, so a candidate's "
        "numbers are not read as the live service's history. Defaults to 'live'.",
    "GITHUB_SHA":
        "CI-only (scripts/smoke_api.py), set by GitHub Actions. Stamped into the timings "
        "file so a slow run can be tied to the commit that was live; a service reads none.",
    "GITHUB_RUN_ID":
        "CI-only (scripts/smoke_api.py), set by GitHub Actions. Stamped into the timings "
        "file so two copies of one run are counted once in the history.",
    "GITHUB_EVENT_NAME":
        "CI-only (scripts/smoke_api.py), set by GitHub Actions. Stamped into the timings "
        "file (schedule or workflow_dispatch); a service reads none.",
    "NEXT_PUBLIC_SUPABASE_ANON_KEY":
        "Compatibility fallback only. core/supabase_client.py reads it when "
        "SUPABASE_ANON_KEY is unset, because the frontend spelling is what "
        "existed first. Declaring it would legitimise a second name for one "
        "value; SUPABASE_ANON_KEY is the one that belongs on the server.",
    "ENVIRONMENT":
        "Sentry's environment tag, defaulting to 'production' in main.py. "
        "Setting it wrong mislabels dashboards; leaving it unset is correct "
        "for this service, so declaring it would invite a needless value.",
    "MFA_REQUIRED_ROLES":
        "Only consulted when REQUIRE_MFA is on, and defaults to "
        "'Partner,Manager,Executive,Reviewer' — every staff role that reads the "
        "client data the guard is attached to (POST-B-013). The default IS "
        "the intended production value, so declaring it here would create a "
        "second place for it to drift from core/security_config.py, which "
        "explains the choice.",
    "GROQ_TEXT_MODEL":
        "Model-name override with a working default pinned in code. Declaring "
        "it would encourage pinning a model in the environment, where a stale "
        "value outlives the code that expects it.",
    "GEMINI_VISION_MODEL":
        "Same reasoning as GROQ_TEXT_MODEL — an override, not a requirement.",
    "GROQ_TEXT_MODEL_FALLBACK":
        "A comma-separated list of models the gateway tries, in order, when "
        "GROQ_TEXT_MODEL fails (domain/ai/groq_text). UNSET on purpose and by "
        "default: no fallback name is built in, because a default nobody has "
        "called is the 29-09-2026 mistake again. Declaring it in the manifest "
        "would invite a value that nobody has verified Groq serves; it is set in "
        "the Render dashboard by whoever has checked the model exists.",
    "GEMINI_VISION_MODEL_FALLBACK":
        "As GROQ_TEXT_MODEL_FALLBACK, for the vision door (domain/ai/"
        "gemini_vision): the models tried, in order, when GEMINI_VISION_MODEL "
        "fails. Unset by default — Google has retired a model ahead of its "
        "announced date before, and a fallback is a thing to choose, not assume.",
    "RAZORPAY_KEY_ID":
        "Live payment-gateway credential. Only read when PAYMENT_PROVIDER is "
        "'razorpay', which is declared. Listing the gateway secrets in the "
        "manifest implies the real gateway is expected to be wired up; it is "
        "not, and MVP Phase 1 runs the mock provider.",
    "RAZORPAY_KEY_SECRET":
        "As RAZORPAY_KEY_ID — real-money credential, mock provider is default.",
    "RAZORPAY_WEBHOOK_SECRET":
        "As RAZORPAY_KEY_ID — real-money credential, mock provider is default.",
    "SENTRY_TRACES_SAMPLE_RATE":
        "Performance-tracing knob, defaulting to 0 (off) in main.py. Declaring "
        "it would invite someone to set a rate; the free Sentry tier drops "
        "events once the transaction quota is gone, and the events it drops "
        "include the posting failures Sentry is installed to surface. Raising "
        "it should be a deliberate act on a paid plan, not a filled-in blank.",
    "HARNESS_PG":
        "The test database's address, on a developer's machine or a CI runner (scripts/local_stack.py, the full local copy the weekly walk opens). "
        "The deployed service has no such database.",
    "GITHUB_ACTIONS":
        "Set by GitHub Actions itself, to 'true', on a CI runner and nowhere else. "
        "scripts/db/apply_migrations.py reads it to decide whether to print a "
        "workflow-command error annotation for a failed migration; the service never "
        "reads it. Declaring it in the manifest would invite a value on Render, where "
        "it would turn a CI formatting convention on for no reader.",
    "RENDER_GIT_COMMIT":
        "Set by Render itself, on every deploy, to the commit it built. core/observability reads it to tag Sentry events "
        "with the build they came from (POST-A-044), and core/client_ip reads its presence as 'this runs on Render', where "
        "every public request passed through Cloudflare (POST-A-676). It is not ours to declare: a value in the manifest "
        "would shadow the platform's and tag every event with a commit that is not the one running.",
    "SENTRY_RELEASE":
        "An optional override of the release tag, read by core/observability only to let the SDK's own reading of it win over "
        "RENDER_GIT_COMMIT. Unset by default on purpose: a hand-set release is a thing to choose, and a stale one would "
        "mislabel every event after the next deploy.",
    "MOCK_WEBHOOK_SECRET":
        "Mock payment provider's webhook signing secret. services/payments/"
        "mock.py refuses a hardcoded default on purpose, so an unset value "
        "disables mock webhooks rather than trusting anything that arrives — "
        "the safe direction, and not something production needs set.",
}

# `os.environ.get("X")`, `os.getenv("X")`, `os.environ["X"]`, and the indirect
# `_flag("X")` helper in core/security_config.py and `env_or_default("X", ...)` in core/env.py
# (the way to read a setting that has a default: a blank dashboard value is "not set"). The
# helpers matter: without them USE_USER_JWT and REQUIRE_MFA — two flags that decide whether RLS
# and MFA are enforced — and PAYMENT_PROVIDER and EMAIL_FROM read as unused, which is the wrong
# direction to be wrong in.
_READ = re.compile(
    r"""(?:os\.environ\.get|os\.getenv|_flag|env_or_default)\(\s*["']([A-Z][A-Z0-9_]*)["']"""
    r"""|os\.environ\[\s*["']([A-Z][A-Z0-9_]*)["']\s*\]"""
)

# Deliberately not PyYAML: it is installed in this container but absent from
# requirements.txt, so importing it would make the suite pass locally and error
# in CI. The manifest's env block is a flat list of `- key: NAME` and needs no
# real parser.
_DECLARED = re.compile(r"^\s*-\s*key:\s*([A-Z][A-Z0-9_]*)\s*$", re.M)

_SKIP_DIRS = {"tests", ".venv", "venv", "__pycache__", "migrations", "node_modules"}


def _read_by_code() -> dict[str, set[str]]:
    """env var -> the files reading it."""
    found: dict[str, set[str]] = {}
    for path in API_ROOT.rglob("*.py"):
        if set(path.parts) & _SKIP_DIRS:
            continue
        try:
            src = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for direct, indexed in _READ.findall(src):
            name = direct or indexed
            found.setdefault(name, set()).add(path.relative_to(API_ROOT).as_posix())
    return found


def _declared() -> set[str]:
    return set(_DECLARED.findall(MANIFEST.read_text(encoding="utf-8")))


pytestmark = pytest.mark.skipif(
    not MANIFEST.is_file(), reason="render.yaml not in this checkout")


def test_the_scan_finds_both_sides():
    """Vacuity guard. If either half comes back empty the checks below are
    assertions about nothing, and would pass through any amount of drift."""
    assert len(_read_by_code()) >= 15, "no env reads parsed from apps/api"
    assert len(_declared()) >= 10, "no env vars parsed from render.yaml"


def test_the_scan_sees_indirectly_read_flags():
    """Anchors the `_flag()` half of the pattern. These two are read through a
    helper rather than os.environ directly, and a regex that only matched the
    direct form would report them as unused — the exact reasoning that would
    get a security flag deleted as dead config."""
    read = _read_by_code()

    for name in ("USE_USER_JWT", "REQUIRE_MFA"):
        assert name in read, f"{name} no longer parses as read — check _READ"


def test_every_variable_the_code_reads_is_declared_or_exempt():
    read = _read_by_code()
    missing = sorted(set(read) - _declared() - set(EXEMPT))

    assert not missing, (
        "the backend reads these environment variables but render.yaml does "
        "not declare them, so a service rebuilt from the manifest would be "
        "missing them:\n  "
        + "\n  ".join(f"{n}  ({', '.join(sorted(read[n]))})" for n in missing)
        + "\n\nAdd each to render.yaml, or to EXEMPT with the reason it should "
          "stay undeclared."
    )


def test_no_declared_variable_is_read_by_nothing():
    """Dead config is not harmless: it tells whoever reads the manifest that
    the service needs something it does not, and the next person to wire up a
    real setting of that name inherits a value nobody chose."""
    dead = sorted(_declared() - set(_read_by_code()))

    assert not dead, (
        f"render.yaml declares variables no code reads: {dead}. Remove them, "
        f"or point the code at them if the setting was meant to be honoured."
    )


def test_no_exempt_entry_is_stale():
    """An exemption that outlives its variable is a hole: the name can come
    back into use later and skip the declaration check entirely."""
    stale = sorted(set(EXEMPT) - set(_read_by_code()))

    assert not stale, f"EXEMPT names variables no code reads any more: {stale}"


def test_every_exemption_states_a_reason():
    for name, why in EXEMPT.items():
        assert len(why) > 60, f"{name}: say why it stays undeclared, not just that it does"


# Render's regions, ordered by distance from the Supabase project's ap-south-1
# (Mumbai). Only these are close enough for the manifest to accept.
_REGIONS_NEAR_THE_DATABASE = {"singapore"}
_REGION = re.compile(r"^\s*region:\s*([a-z-]+)\s*$", re.M)


def test_the_service_is_declared_in_a_region_near_the_database():
    """The single largest performance fact about this deployment, and the one
    least visible from the code.

    The service ran in Oregon while its database ran in ap-south-1 (Mumbai) —
    about 13,000 km apart — so every query paid an intercontinental round trip.
    On /api/accounting/cash-flow for a client with 12,836 posted entries: 13.01s
    total, 12.39s of it the entries fetch, of which Postgres itself accounted for
    0.55s per page under EXPLAIN ANALYZE. Roughly 86% of the slowest endpoint in
    the product was distance, not work. Trivial endpoints paid it too —
    /api/currencies/policy took 1.47s to read almost nothing.

    Three separate attempts to locate that cost in application code failed,
    because it was never in the code. This test exists so the answer is not
    re-derived the hard way: it fails if the region is dropped, or set back to
    somewhere far from the data.

    Changing regions on Render means recreating the service, so a wrong value
    here is expensive to discover late — which is exactly why it is asserted
    rather than left to whoever next runs the blueprint.
    """
    declared = _REGION.findall(MANIFEST.read_text(encoding="utf-8"))

    assert declared, (
        "render.yaml declares no region. Render then picks its default (Oregon), "
        "which put the service 13,000 km from its own database — see this test's "
        "docstring for what that cost.")
    assert len(declared) == 1, f"expected one service region, found {declared}"
    assert declared[0] in _REGIONS_NEAR_THE_DATABASE, (
        f"region '{declared[0]}' is not near the database (ap-south-1 / Mumbai). "
        f"Acceptable: {sorted(_REGIONS_NEAR_THE_DATABASE)}. If the DATABASE moved, "
        f"update this set and say where it went.")


def test_the_scheduler_flag_is_declared():
    """Called out by name because its failure is the quietest one here: unset,
    jobs/scheduler.py logs a warning and every recurring job stops, while the
    API keeps serving normally and nothing looks wrong."""
    assert "ENABLE_SCHEDULER" in _declared()
