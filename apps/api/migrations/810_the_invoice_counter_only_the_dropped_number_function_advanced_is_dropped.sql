-- Migration 810: the invoice counter only the dropped number function advanced is dropped (POST-A-625).
--
-- WHAT IS LEFT
--   `invoice_sequences` (migration 124) was the per-firm counter `next_invoice_number` advanced. Migration 805 dropped that function
--   with the rest of the retired fee engine, and the branding route's write that seeded the counter went in the same change. Nothing
--   in apps/api, apps/web or any database function reads or writes the table now: the firm's invoice series is
--   `sales_numbering_service`, which takes the starting number from the invoice settings.
--
-- PRODUCTION, read on 6-12-2026 (IST) under the owner's read-only permission of 5-12-2026: the table holds no row, no constraint
--   names it from another table, and no function or view names it.
--
-- WHAT THIS DOES
--   Drops the table, without CASCADE, so a dependency nobody found makes the whole migration refuse and nothing changes. It refuses
--   first, with the count, if a row has appeared since. A second run finds nothing to drop. The lists of tables the guards keep
--   (firm-level tables, audit triggers, the signed-in role's reach and writes, and the tables only the API writes) drop it in the
--   same change.
--
-- Locks: ACCESS EXCLUSIVE on the empty table, for the length of the transaction.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DO $$
DECLARE
  v_rows bigint;
BEGIN
  IF to_regclass('public.invoice_sequences') IS NOT NULL THEN
    EXECUTE 'SELECT count(*) FROM public.invoice_sequences' INTO v_rows;
    IF v_rows > 0 THEN
      RAISE EXCEPTION 'migration 810: invoice_sequences holds % row(s); something still writes it, so it is not dropped (POST-A-625)', v_rows;
    END IF;
  END IF;
END $$;

DROP TABLE IF EXISTS public.invoice_sequences;

COMMIT;
