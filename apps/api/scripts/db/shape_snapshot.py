#!/usr/bin/env python3
"""What the `public` schema is, as short fingerprints: one read-only query that production and a database built from the migrations both answer (POST-B-307).

`schema_snapshot.py`, `guard_snapshot.py` and `privilege_snapshot.py` each keep whole definitions of one part, for the checks that ask about one direction. This
keeps ALL of it, small enough to be read out of the SQL console in one answer, for the one question they do not ask: is it the same database? A table is one
line of eight parts, a function one line of four.

    python scripts/db/shape_snapshot.py --sql                         print the query (it reads the catalog and nothing else)
    python scripts/db/shape_snapshot.py --dsn "$SCRATCH"              print a database's own answer
    python scripts/db/shape_snapshot.py --dsn "$NEW" --against-production   print what differs from production's kept answer
    python scripts/db/shape_snapshot.py --keep answer.json            write tests/fixtures/production_shape.json from the answer production gave

`tests/fixtures/README.md` says when to take it again.

WHAT IS LEFT OUT, and why: what belongs to an extension (a plain PostgreSQL keeps two of them in `public`, Supabase does not); comments; the order of a table's
columns (a table made by hand has another); the owner's own rights; and MAINTAIN, a right PostgreSQL 17 has and 16 does not.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import apply_migrations as am

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "production_shape.json"

#: The answers that are one value a name, each compared whole.
WHOLE = ("types", "sequences", "a new object starts with", "buckets", "rules on stored files", "tables broadcast as they change")
#: The parts of a table's line, in order. `rights` and `row security` are written out; the others are the first eight characters of an md5.
TABLE_PARTS = ("columns", "constraints", "indexes", "triggers", "row rules", "column rights", "rights", "row security")
FUNCTION_PARTS = ("body", "how it runs", "arguments", "who may run it")

SHAPE_SQL = """SET search_path = "$user", public, extensions;
WITH roles(name, short) AS (VALUES ('PUBLIC', 'p'), ('anon', 'a'), ('authenticated', 'u'), ('service_role', 's')),
rel AS (
  SELECT k.oid, k.relname AS name, k.relkind, k.relacl, k.relowner, k.reloptions, k.relrowsecurity, k.relforcerowsecurity
    FROM pg_class k JOIN pg_namespace n ON n.oid = k.relnamespace
   WHERE n.nspname = 'public' AND k.relkind IN ('r', 'p', 'v', 'm')
     AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = k.oid AND d.deptype = 'e')
),
fn AS (
  SELECT p.* FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
   WHERE n.nspname = 'public' AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
),
rights AS (
  SELECT q.oid, string_agg(q.short || ':' || q.held, ' ' ORDER BY q.short) AS held FROM (
    SELECT rel.oid, roles.short, string_agg(CASE x.privilege_type WHEN 'TRUNCATE' THEN 'T' WHEN 'REFERENCES' THEN 'R' WHEN 'TRIGGER' THEN 'G'
                                                                  ELSE lower(left(x.privilege_type, 1)) END, '' ORDER BY x.privilege_type) AS held
      FROM rel CROSS JOIN LATERAL aclexplode(COALESCE(rel.relacl, acldefault('r', rel.relowner))) x
      LEFT JOIN pg_roles r ON r.oid = x.grantee JOIN roles ON roles.name = COALESCE(r.rolname, 'PUBLIC')
     WHERE x.privilege_type IN ('SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER') GROUP BY 1, 2) q GROUP BY 1
),
tables AS (
  SELECT rel.name, concat_ws('|',
    (SELECT left(md5(string_agg(a.attname || ' ' || format_type(a.atttypid, a.atttypmod) || ' ' || a.attnotnull || ' ' || COALESCE(pg_get_expr(d.adbin, d.adrelid), '')
                                || ' ' || a.attgenerated::text || a.attidentity::text, E'\\n' ORDER BY a.attname)), 8)
       FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
      WHERE a.attrelid = rel.oid AND a.attnum > 0 AND NOT a.attisdropped),
    CASE WHEN rel.relkind IN ('v', 'm') THEN left(md5(pg_get_viewdef(rel.oid) || COALESCE(rel.reloptions::text, '')), 8)
         ELSE COALESCE((SELECT left(md5(string_agg(c.conname || ' ' || pg_get_constraintdef(c.oid), E'\\n' ORDER BY c.conname)), 8)
                          FROM pg_constraint c WHERE c.conrelid = rel.oid AND c.contype NOT IN ('t', 'n')), '-') END,
    COALESCE((SELECT left(md5(string_agg(pg_get_indexdef(i.indexrelid), E'\\n' ORDER BY i.indexrelid::regclass::text)), 8) FROM pg_index i WHERE i.indrelid = rel.oid), '-'),
    COALESCE((SELECT left(md5(string_agg(pg_get_triggerdef(t.oid) || t.tgenabled::text, E'\\n' ORDER BY t.tgname)), 8) FROM pg_trigger t WHERE t.tgrelid = rel.oid AND NOT t.tgisinternal), '-'),
    COALESCE((SELECT left(md5(string_agg(y.policyname || y.permissive || y.cmd || y.roles::text || COALESCE(y.qual, '') || '/' || COALESCE(y.with_check, ''), E'\\n' ORDER BY y.policyname)), 8)
                FROM pg_policies y WHERE y.schemaname = 'public' AND y.tablename = rel.name), '-'),
    COALESCE((SELECT left(md5(string_agg(a.attname || a.attacl::text, E'\\n' ORDER BY a.attname)), 8) FROM pg_attribute a
               WHERE a.attrelid = rel.oid AND a.attnum > 0 AND NOT a.attisdropped AND a.attacl IS NOT NULL), '-'),
    COALESCE((SELECT held FROM rights WHERE rights.oid = rel.oid), '-'),
    CASE WHEN rel.relforcerowsecurity THEN 'forced' WHEN rel.relrowsecurity THEN 'on' ELSE 'off' END) AS line
    FROM rel
),
functions AS (
  SELECT fn.oid::regprocedure::text AS name, concat_ws('|',
    left(md5(btrim(regexp_replace(regexp_replace(replace(fn.prosrc, E'\\r', ''), '--[^\\n]*', '', 'g'), '[\\s;]+', ' ', 'g'))), 8),
    (SELECT l.lanname FROM pg_language l WHERE l.oid = fn.prolang) || ' ' || CASE WHEN fn.prosecdef THEN 'as its owner' ELSE 'as the caller' END || ' ' || fn.provolatile::text
      || CASE WHEN fn.proisstrict THEN ' strict' ELSE '' END || ' ' || COALESCE(array_to_string(fn.proconfig, ' '), 'no settings'),
    left(md5(pg_get_function_arguments(fn.oid) || ' ' || COALESCE(pg_get_function_result(fn.oid), '')), 8),
    COALESCE((SELECT string_agg(roles.short, '' ORDER BY roles.short) FROM aclexplode(COALESCE(fn.proacl, acldefault('f', fn.proowner))) x
                LEFT JOIN pg_roles r ON r.oid = x.grantee JOIN roles ON roles.name = COALESCE(r.rolname, 'PUBLIC')), '-')) AS line
    FROM fn
),
starts AS (
  SELECT CASE d.defaclobjtype WHEN 'r' THEN 'tables' WHEN 'S' THEN 'sequences' WHEN 'f' THEN 'functions' ELSE d.defaclobjtype::text END AS name,
         string_agg(roles.short || ':' || x.privilege_type, ' ' ORDER BY roles.short, x.privilege_type) AS line
    FROM pg_default_acl d CROSS JOIN LATERAL aclexplode(d.defaclacl) x LEFT JOIN pg_roles r ON r.oid = x.grantee JOIN roles ON roles.name = COALESCE(r.rolname, 'PUBLIC')
   WHERE d.defaclrole = (SELECT relowner FROM pg_class WHERE oid = 'public.firms'::regclass) AND d.defaclnamespace = 'public'::regnamespace AND x.privilege_type <> 'MAINTAIN' GROUP BY 1
)
SELECT jsonb_build_object(
  'applied_through', (SELECT max(split_part(filename, '_', 1)::int) FROM public.schema_migrations),
  'taken_at', to_char(now() AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM-DD HH24:MI') || ' IST',
  'tables', (SELECT jsonb_object_agg(name, line) FROM tables),
  'functions', (SELECT jsonb_object_agg(name, line) FROM functions),
  'types', COALESCE((SELECT jsonb_object_agg(t.typname, (SELECT string_agg(e.enumlabel, ',' ORDER BY e.enumsortorder) FROM pg_enum e WHERE e.enumtypid = t.oid))
                       FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace WHERE n.nspname = 'public' AND t.typtype = 'e'), '{}'::jsonb),
  'sequences', COALESCE((SELECT jsonb_object_agg(s.sequencename, s.data_type::text) FROM pg_sequences s WHERE s.schemaname = 'public'), '{}'::jsonb),
  'a new object starts with', COALESCE((SELECT jsonb_object_agg(name, line) FROM starts), '{}'::jsonb),
  'buckets', (SELECT jsonb_object_agg(b.id, CASE WHEN b.public THEN 'public' ELSE 'private' END) FROM storage.buckets b),
  'rules on stored files', COALESCE((SELECT jsonb_object_agg(y.tablename || ' ' || y.policyname, y.permissive || ' ' || y.cmd || ' ' || y.roles::text || ' '
                                            || left(md5(COALESCE(y.qual, '') || '/' || COALESCE(y.with_check, '')), 8)) FROM pg_policies y WHERE y.schemaname = 'storage'), '{}'::jsonb),
  'tables broadcast as they change', COALESCE((SELECT jsonb_object_agg(p.schemaname || '.' || p.tablename, p.pubname) FROM pg_publication_tables p), '{}'::jsonb)
) AS shape;
"""


def shape_of(dsn: str) -> dict:
    """The answer of one database."""
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=SHAPE_SQL, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"the shape could not be read: {r.stderr.strip()[:600]}")
    return json.loads(r.stdout[r.stdout.index("{"):])


def differences(one: dict, other: dict) -> list[tuple[str, str, str]]:
    """What differs between two answers, as (kind, name, part): a table's or a function's parts are named one by one."""
    found: list[tuple[str, str, str]] = []
    for kind, parts in (("tables", TABLE_PARTS), ("functions", FUNCTION_PARTS)):
        for name in sorted(set(one[kind]) | set(other[kind])):
            a, b = one[kind].get(name), other[kind].get(name)
            if a is None or b is None:
                found.append((kind, name, "only in one of them"))
            elif a != b:
                found += [(kind, name, part) for part, x, y in zip(parts, a.split("|"), b.split("|"), strict=True) if x != y]
    for kind in WHOLE:
        found += [(kind, name, "all of it") for name in sorted(set(one[kind]) | set(other[kind])) if one[kind].get(name) != other[kind].get(name)]
    return found


# ── against production's kept answer ─────────────────────────────────────────────────────────────────────────

#: The dashboard's own switch, "turn row security on for every new table", as a function and an event trigger. No file of ours makes it.
SUPABASES_OWN = {("functions", "rls_auto_enable()")}

#: What migration 999 changes in production, a line each: `kind | name | part`. When the answer is taken again after 999 has run there: empty the file's lines, and
#: take `without_truncate` out. A file and not a list here, because a table named in the code is read as one the code uses.
GIVEN_BY_999: set[tuple[str, str, str]] = {
    tuple(part.strip() for part in line.split("|"))                       # type: ignore[misc]
    for line in (FIXTURE.parent / "what_migration_999_gives_production.txt").read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")}


def without_truncate(answer: dict) -> dict:
    """The answer as it reads once TRUNCATE, REFERENCES and TRIGGER are taken from the API roles, which 999 does for every table at once."""
    out = copy.deepcopy(answer)
    at = TABLE_PARTS.index("rights")
    for name, line in out["tables"].items():
        parts = line.split("|")
        held = [(who, re.sub("[TRG]", "", may)) for who, may in (h.split(":") for h in parts[at].split() if ":" in h)]
        parts[at] = " ".join(f"{who}:{may}" for who, may in held if may) or "-"
        out["tables"][name] = "|".join(parts)
    starts = out["a new object starts with"]
    starts["tables"] = " ".join(p for p in starts.get("tables", "").split() if p.split(":")[1] not in {"TRUNCATE", "REFERENCES", "TRIGGER"})
    return out


def named_later(through: int, folder: Path = am.MIGRATIONS_DIR) -> set[str]:
    """Every word of every migration production had not run when it was asked, less 999, whose own part is written out above."""
    words: set[str] = set()
    for m in am.discover_migrations(folder):
        if m.number > through and m.number != 999:
            words |= set(re.findall(r"[a-z_][a-z0-9_]*", re.sub(r"--[^\n]*", "", m.path.read_text(encoding="utf-8")).lower()))
    return words


def unexplained(production: dict, built: dict, later: set[str]) -> list[tuple[str, str, str]]:
    """What differs, less what Supabase makes for itself, what 999 gives production and what is on something a later migration names."""
    return [d for d in differences(without_truncate(production), built)
            if d[:2] not in SUPABASES_OWN and d not in GIVEN_BY_999 and d[1].split("(")[0] not in later]


def against_production(built: dict) -> int:
    production = json.loads(FIXTURE.read_text(encoding="utf-8"))
    through = production["applied_through"]
    left = unexplained(production, built, named_later(through))
    for d in left:
        print(" · ".join(d))
    asked = f"as it answered on {production['taken_at']}, through migration {through}"
    print(f"{len(left)} differences from production {asked}, that no later migration explains." if left else f"The same as production {asked}.")
    return 1 if left else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sql", action="store_true", help="Print the query.")
    ap.add_argument("--dsn", help="Print the answer of this database.")
    ap.add_argument("--against-production", action="store_true", help="With --dsn: print what differs from production's kept answer. Exits 1 when something does.")
    ap.add_argument("--keep", metavar="ANSWER", help="Write the fixture from a file holding production's answer (the object, or rows with a `shape` column).")
    args = ap.parse_args(argv)
    if args.sql:
        print(SHAPE_SQL)
    elif args.dsn and args.against_production:
        return against_production(shape_of(args.dsn))
    elif args.dsn:
        print(json.dumps(shape_of(args.dsn), indent=1, sort_keys=True))
    elif args.keep:
        answer = json.loads(Path(args.keep).read_text(encoding="utf-8"))
        shape = answer[0]["shape"] if isinstance(answer, list) else answer
        FIXTURE.write_text(json.dumps(shape, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{FIXTURE.name}: {len(shape['tables'])} tables and {len(shape['functions'])} functions, through migration {shape['applied_through']}")
    else:
        ap.print_help()
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
