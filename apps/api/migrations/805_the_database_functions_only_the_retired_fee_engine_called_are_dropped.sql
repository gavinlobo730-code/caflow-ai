-- Migration 805: the database functions only the retired fee engine called are dropped (POST-A-607).
--
-- WHAT WAS LEFT
--   POST-B-193 (3-12-2026) deleted the earlier fee engine's writers: the fee receipt service that called
--   `record_fee_receipt_atomic` (migration 172; renamed `record_fee_receipt_atomic__unguarded` and wrapped by a guarded function of
--   the same name in migration 486) and the repository's number generator that called `next_invoice_number` (migration 124). Nothing
--   in apps/api, apps/web or any database function calls any of the three now, and they still hold their grants: the wrapper is
--   executable by every signed-in member (it asks billing:write before it writes, so this is clutter with a door, not a hole), and
--   the two others by the service role.
--
-- WHAT THIS DOES
--   Drops the three functions, without CASCADE: if anything in the database still depends on one, the drop refuses and the whole
--   migration with it, and nothing changes. A second run finds nothing to drop.
--
-- WHAT IT DOES NOT DO
--   * `invoice_sequences` (migration 124, the counter `next_invoice_number` advanced) is left. Nothing reads it for a number: the
--     firm's invoice series is `sales_numbering_service`, which takes the starting number from the invoice settings. The branding
--     route's write that seeded the counter is removed in the same change; the table itself goes in a later migration once that
--     change is deployed, with the guard lists that name it (POST-A-625).
--   * `fee_invoices` and the other tables of the earlier engine are not touched here.
--
-- Locks: ACCESS EXCLUSIVE on each function's catalogue row only, for the length of the transaction.

BEGIN;

DROP FUNCTION IF EXISTS public.record_fee_receipt_atomic(uuid, uuid, date, bigint, text, text, text);
DROP FUNCTION IF EXISTS public.record_fee_receipt_atomic__unguarded(uuid, uuid, date, bigint, text, text, text);
DROP FUNCTION IF EXISTS public.next_invoice_number(uuid);

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
              WHERE n.nspname = 'public'
                AND p.proname IN ('record_fee_receipt_atomic', 'record_fee_receipt_atomic__unguarded', 'next_invoice_number')) THEN
    RAISE EXCEPTION 'migration 805: a function only the retired fee engine called is still there (another overload?)';
  END IF;
END $$;

COMMIT;
