-- Migration 808: the three scratch tables the July 2026 round-off fix left in production are dropped (POST-B-297).
--
-- WHAT THEY ARE
--   `_backup_247_invoices`, `_backup_247_journal_lines` and `_mig247_targets` were made by hand in production during the data fix
--   of migrations 247 and 248 (invoice round-off) as the before-copies and the working set. No migration creates them, so they exist
--   only in production, outside the schema the repository describes, and every schema comparison has had to account for them.
--   Row security is on with no policy, so nothing signed in could read them. Migration 337 (section 5) wrote the three statements
--   below and held them back, because a pre-correction copy of a ledger is evidence of an edit to it (Companies Act s.128(5) with
--   Rule 3(1) of the Companies (Accounts) Rules 2014) once real books are involved.
--
-- WHY NOW
--   The owner decided on 1-12-2026 to drop them, after a look that they hold only dummy data. Production was read on 6-12-2026
--   (IST) under the owner's read-only permission: the invoice copy holds 5,597 rows of ONE client, of the firm called "Test Firm"
--   (client eac1c949-54c4-4963-b623-ef41015be8fa, the made-up "Apex Trading Solutions"), the journal-line copy 22,928 rows written
--   on 17 and 18 July 2026, the working set 5,597 rows; none of the firm's clients is a real practice's client.
--
-- THE GUARD
--   If the invoice copy holds a row of any other client by the time this runs, it refuses and drops nothing, naming the count:
--   that would be a copy nobody has looked at. On a database built from the migrations the tables do not exist and this is a
--   no-op. Nothing recreates them: no migration defines their shape, so the rollback cannot bring them back, and says so.

SELECT set_config('lock_timeout', '15s', true);

DO $$
DECLARE
  v_other integer;
BEGIN
  IF to_regclass('public._backup_247_invoices') IS NOT NULL THEN
    EXECUTE 'SELECT count(*) FROM public._backup_247_invoices WHERE client_id IS DISTINCT FROM '
            '''eac1c949-54c4-4963-b623-ef41015be8fa''::uuid' INTO v_other;
    IF v_other > 0 THEN
      RAISE EXCEPTION 'migration 808: _backup_247_invoices holds % row(s) of a client other than the test client read on 6-12-2026; '
                      'nothing is dropped until somebody has looked at them (POST-B-297)', v_other;
    END IF;
  END IF;
END $$;

DROP TABLE IF EXISTS public._backup_247_invoices;
DROP TABLE IF EXISTS public._backup_247_journal_lines;
DROP TABLE IF EXISTS public._mig247_targets;
