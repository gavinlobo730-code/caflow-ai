"""The static half of migrations 468 and 469 — what can be pinned without a
database, in the job that has none.

The behavioural proof is `test_a_suspended_member_is_nobody_to_the_database_pg.py`.
This file holds the three things that proof cannot, because each is a fact about
the REPOSITORY and not about a schema:

1. THE SQL NAMES ONLY PAIRS THE MATRIX DEFINES, AT THE ROLE THE MATRIX SAYS.
   Migration 469's storage policies call `my_permission('document', 'write',
   'Executive')` and its siblings. SQL holds no vocabulary (403's rule), so a
   pair PERMISSIONS does not define resolves closed for EVERYBODY — every upload
   refused, a Partner's included — and a minimum role the matrix does not say is
   a quiet change of who may write. Both are read OUT of the migration and
   asserted against `core/permissions.py`, from the Python side.

2. EVERY UPLOAD PATH PUTS THE CLIENT SECOND. 469 reads the second folder as the
   client and asks `can_access_client` about it. A new upload that writes
   `{firm}/exports/...` would be refused for everybody but a Partner with a
   "violates row-level security" and nothing pointing at why. The path templates
   are read from the API's own source (by AST) and the browser's (by regex), so a
   new door fails here with a sentence.

3. A LATER MIGRATION CANNOT REVERT 468 BY DERIVING FROM THE WRONG ANCESTOR. The
   rule in CLAUDE.md — derive a replacement from the migration that LAST defined
   the function, found by number — has been got wrong twice before a real
   database caught it. The five functions 468 replaced are found by scanning the
   migration directory, and the highest-numbered definer of each must still ask
   the liveness rule (or the hardened helper). A migration 480 that starts from
   019's `get_my_firm_id` would reopen the hole and compile.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from core.migration_files import in_order, number_of
from core.permissions import PERMISSIONS, Role, is_known_permission

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = API_ROOT / "migrations"
WEB_ROOT = API_ROOT.parent / "web"

STORAGE_MIGRATION = MIGRATIONS / "469_a_stored_file_opens_only_for_the_staff_assigned_to_its_client.sql"
SESSION_MIGRATION = MIGRATIONS / "468_a_suspended_or_signed_out_member_is_nobody_to_the_database.sql"

_RANK = {Role.REVIEWER: 0, Role.EXECUTIVE: 1, Role.MANAGER: 2, Role.PARTNER: 3}


def _sql(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _code(sql: str) -> str:
    """The migration without its `--` comments, which explain the old shape in
    prose and would otherwise satisfy or trip a substring test."""
    return "\n".join(line.split("--", 1)[0] for line in sql.splitlines())


# ── 1. the pairs and the minimum roles ───────────────────────────────────────
def _storage_pairs() -> list[tuple[str, str, str]]:
    return re.findall(r"my_permission\('(\w+)',\s*'(\w+)',\s*'(\w+)'\)", _code(_sql(STORAGE_MIGRATION)))


def test_the_storage_policies_name_only_pairs_the_matrix_defines():
    pairs = _storage_pairs()
    assert pairs, "469 names no my_permission pair — the parser read nothing"
    for resource, action, _minimum in pairs:
        assert is_known_permission(resource, action), (
            f"469 asks my_permission('{resource}', '{action}', …) and PERMISSIONS has no "
            f"such pair, so it resolves closed for EVERYBODY — every upload refused")


DROPPED_BY = MIGRATIONS / "551_a_signed_in_session_reads_and_writes_none_of_the_document_tables_and_opens_no_stored_file.sql"


def _policies_469() -> set[str]:
    return set(re.findall(r'CREATE POLICY "(\w+)" ON storage\.objects', _code(_sql(STORAGE_MIGRATION))))


def _policies_dropped_by_551() -> set[str]:
    return set(re.findall(r"'(\w+_storage_(?:select|insert|delete))'", _code(_sql(DROPPED_BY))))


def test_the_storage_policies_ask_the_matrix_s_own_minimum_role():
    # Migration 551 dropped every member policy 469 created on storage.objects (a signed-in session opens no stored file; the API's
    # privileged client does), so a tier 469 wrote is history and cannot drift from the matrix where nothing reads it. The comparison
    # runs only while one of them is still live. It stopped being live before POST-B-349 moved `accounting` `write` to Executive.
    created = _policies_469()
    assert created, "469 creates no storage policy, so the parser read nothing"
    if created <= _policies_dropped_by_551():
        return
    for resource, action, minimum in _storage_pairs():
        roles = PERMISSIONS[resource][action]
        lowest = min(roles, key=lambda r: _RANK[r])
        assert minimum.lower() == lowest.value.lower(), (
            f"469 gives {resource}:{action} a minimum of {minimum} where "
            f"PERMISSIONS' lowest role is {lowest.value}")


def test_the_three_upload_resources_are_all_named():
    """Three routes upload under the caller's own token. Dropping one from the
    OR refuses a per-person grant at the last step."""
    names = {(r, a) for r, a, _ in _storage_pairs()}
    assert {("document", "write"), ("accounting", "write"), ("year_end", "write")} <= names
    assert ("year_end", "read") in names


def test_a_delete_is_partner_only_for_the_same_reason_the_row_is():
    code = _code(_sql(STORAGE_MIGRATION))
    delete = re.search(r'CREATE POLICY "documents_storage_delete".*?;', code, re.S)
    assert delete, "the Documents delete policy could not be read"
    assert "public.my_role_at_least('Partner')" in delete.group(0)
    # 261's tier for the row it must agree with.
    row = _sql(MIGRATIONS / "261_role_aware_write_policies_part2.sql")
    assert re.search(r"\['client_documents',\s*'Executive',\s*'Partner'\]", row), (
        "client_documents' delete tier moved — a blob a member could delete and a row "
        "they could not is a row pointing at nothing; 469's delete tier must move with it")


def test_the_year_end_bucket_has_no_member_delete_policy_left():
    code = _code(_sql(STORAGE_MIGRATION))
    assert re.search(r'DROP POLICY IF EXISTS "year_end_exports_storage_delete"', code)
    assert not re.search(r'CREATE POLICY "year_end_exports_storage_delete"', code)


def test_the_role_storage_connects_as_may_run_what_the_policies_call():
    """204's lesson, as text: every function a policy calls is granted."""
    code = _code(_sql(STORAGE_MIGRATION))
    for fn in ("can_access_client(text)", "my_permission(text, text, text)", "my_role_at_least(text)"):
        assert re.search(
            rf"GRANT EXECUTE ON FUNCTION public\.{re.escape(fn)}\s+TO supabase_storage_admin", code), (
            f"469 no longer grants supabase_storage_admin {fn}; every upload would fail "
            f"with 'permission denied for function'")


# ── 2. every upload path puts the client second ──────────────────────────────
_DOCUMENT_BUCKETS = {"Documents", "year-end-exports"}


def _python_upload_paths() -> list[tuple[str, str]]:
    """(file:line, rendered folder) for every door the API opens onto a bucket these policies governed.

    Since POST-A-339 (the Storage step) no route uploads with the caller's own client: every file goes through
    `core/storage_door.storage_folder(bucket, folder, folder, ...)`, the server's client bound to the folders named. So what 469
    asked of a path (the firm first and the client second) is read off the DOOR'S folders, which is where the route now says it:
    the template is the folders joined by `/`, `{…}` standing for a value."""
    found: list[tuple[str, str]] = []
    for path in sorted((API_ROOT / "routers").glob("*.py")):
        src = path.read_text(encoding="utf-8")
        if "storage_folder(" not in src:
            continue
        tree = ast.parse(src)
        constants = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
                     for t in n.targets if isinstance(t, ast.Name)}
        for call in ast.walk(tree):
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "storage_folder"):
                continue
            bucket = call.args[0]
            name = constants.get(bucket.id) if isinstance(bucket, ast.Name) else getattr(bucket, "value", None)
            if name not in _DOCUMENT_BUCKETS:
                continue          # `shared-reports` and `firm-assets` have their own layouts and never had these policies
            folders = [a.value if isinstance(a, ast.Constant) else "{" + ast.unparse(a) + "}" for a in call.args[1:]]
            found.append((f"{path.name}:{call.lineno}", "/".join(folders)))
    return found


def _the_second_folder_is_the_client(template: str) -> bool:
    folders = template.split("/")
    if len(folders) < 2:
        return False
    return "firm" in folders[0].lower() and "client" in folders[1].lower()


def test_every_api_upload_path_is_firm_then_client_then_the_rest():
    paths = _python_upload_paths()
    sites = {site.split(":")[0] for site, _ in paths}
    # Not vacuous: the known doors onto these two buckets are all seen.
    assert {"debit_notes.py", "purchase_credit_notes.py", "purchase_bills.py", "document_intelligence_v1.py",
            "year_end_exports.py", "client_documents.py", "it_notice_attachments.py", "portal_data.py"} <= sites, sorted(sites)
    for site, tmpl in paths:
        assert _the_second_folder_is_the_client(tmpl), (
            f"{site} opens the folder '{tmpl}'. Every file of these buckets sits under {{firm_id}}/{{client_id}}/…: the firm "
            f"first and the client second, which is what the door's bound folder (and the policies of migration 469 while they "
            f"stood) read.")


def _web_upload_paths() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for ext in ("*.tsx", "*.ts"):
        for path in (WEB_ROOT / "app").rglob(ext):
            if "node_modules" in path.parts:
                continue
            src = path.read_text(encoding="utf-8")
            for m in re.finditer(
                    r"\.from\((?:\"Documents\"|STORAGE_BUCKET|VAULT_BUCKET)\)\s*\.upload\(\s*(\w+)", src):
                var = m.group(1)
                decl = re.search(rf"(?:const|let)\s+{var}\s*=\s*`([^`]*)`", src)
                found.append((f"{path.relative_to(WEB_ROOT)}", decl.group(1) if decl else f"<{var}?>"))
    return found


def test_every_browser_upload_path_is_firm_then_client_then_the_rest():
    paths = _web_upload_paths()
    # The floor is what the POST-A-010 list says the browser still uploads from, not a number written here: that item
    # moves the doors behind the API one at a time (the server's own uploads are held by the test above), so a fixed
    # count would fail on each move, and a scan gone blind would pass on a lowered one. When the list holds no upload
    # the browser makes none and there is nothing left to scan.
    from tests.test_a_sensitive_table_is_not_read_from_the_browser import REMAINING, WEB as _WEB
    uploading = {rel for (rel, name) in REMAINING
                 if name == "storage" and rel.startswith("app/") and ".upload(" in (_WEB / rel).read_text(encoding="utf-8")}
    missed = uploading - {site for site, _ in paths}
    assert not missed, f"the scan no longer sees the browser upload in {sorted(missed)}"
    for site, tmpl in paths:
        assert re.match(r"\$\{\w*[fF]irm\w*\}/\$\{\w*[cC]lient\w*\}/", tmpl), (
            f"{site} uploads to '{tmpl}'. Migration 469 reads the second folder as the "
            f"client; write ${{firmId}}/${{clientId}}/…")


# ── 3. a later migration cannot revert 468 ───────────────────────────────────
def _last_definer(name: str) -> tuple[str, str]:
    pattern = re.compile(
        rf"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+(?:public\.)?{re.escape(name)}\s*\(", re.I)
    last = None
    for path in in_order(MIGRATIONS, rollbacks=True):
        if path.name.startswith("_") or path.name.endswith("_rollback.sql"):
            continue
        if pattern.search(path.read_text(encoding="utf-8")):
            last = path
    assert last is not None, f"no migration defines {name}"
    # The BODY of that one function, not the whole file: 468 defines five, and
    # three of them legitimately select from `users`.
    code = _code(last.read_text(encoding="utf-8"))
    start = list(pattern.finditer(code))[-1].start()
    opening = code.index("$$", start)
    closing = code.index("$$", opening + 2)
    return last.name, code[opening + 2:closing]


@pytest.mark.parametrize("name", ["get_my_firm_id", "get_my_role", "get_my_user_id"])
def test_the_last_definer_of_each_helper_still_asks_the_liveness_rule(name):
    where, body = _last_definer(name)
    assert "staff_session_is_live" in body, (
        f"{name} was last defined by {where}, which does not ask staff_session_is_live — "
        f"a suspended member's session is honoured by every RLS policy again. Derive the "
        f"replacement from 468 (the last definer, found by number), not from 019/073/079.")


@pytest.mark.parametrize("name", ["can_access_client", "my_permission"])
def test_the_last_definer_of_the_two_readers_does_not_read_users(name):
    where, body = _last_definer(name)
    assert "get_my_user_id()" in body, (
        f"{name} was last defined by {where}, which does not resolve the caller through "
        f"get_my_user_id() — it reads `users` itself and a suspension no longer reaches it.")
    assert not re.search(r"\b(?:from|join)\s+(?:public\.)?users\b", body, re.I), (
        f"{name} ({where}) selects from users directly")


def test_the_last_definers_are_the_ones_this_change_wrote():
    """Not vacuous: today the answer for all five is 468, so the guard is looking
    at the right file rather than at nothing."""
    for name in ("get_my_firm_id", "get_my_role", "get_my_user_id",
                 "can_access_client", "my_permission"):
        where, _ = _last_definer(name)
        assert where == SESSION_MIGRATION.name or number_of(where) > 468, (name, where)


def test_the_liveness_rule_mirrors_the_two_tests_core_auth_makes():
    """Pinned to the Python authority: the SQL says what core/auth.py says."""
    sql = _code(_sql(SESSION_MIGRATION))
    assert "COALESCE(p_is_active, TRUE)" in sql                 # `is_active is False`
    assert ">= extract(epoch FROM p_sessions_revoked_at)" in sql  # refuses only `iat <`
    assert "ELSE FALSE" in sql                                  # fails closed on an unreadable iat
    auth = (API_ROOT / "core" / "auth.py").read_text(encoding="utf-8")
    assert 'user_data.get("is_active") is False' in auth
    # The `iat` half of the revocation lives in core/auth_time.py now, beside the half the database does NOT yet
    # mirror: a renewed token is also refused when the person last proved who they are before the revocation
    # (POST-A-482). The SQL reads `iat` alone; bringing it to the API's rule is POST-A-494.
    auth_time = (API_ROOT / "core" / "auth_time.py").read_text(encoding="utf-8")
    assert 'float(payload["iat"]) < revoked_epoch' in auth_time
    assert "auth_time.issued_before_revocation" in auth
