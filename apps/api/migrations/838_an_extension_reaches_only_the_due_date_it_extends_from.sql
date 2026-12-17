-- Migration 838: an extension reaches only the obligations whose rule date is the date it extends FROM, where it says one (POST-A-718).
--
-- WHAT WAS WRONG
--   `public.apply_due_date_extensions` (migration 803) moves every obligation of an extension's type whose period start the extension
--   covers, wherever the extended date is later than the obligation's own. That is right for a GST return, which has one due date
--   for everybody. It is wrong for a return of income: s.139(1) gives different persons different dates (Explanation 2's table),
--   and CBDT Circular No. 07/2026 of 28-09-2026 (docs/compliance/sources/income-tax/cbdt-circular-07-2026.txt) extends ONE of them,
--   "from 31.10.2026 to 21.11.2026", for the persons in Sl. No. 2 of that table. Recorded as it stood, the entry would also have
--   moved every 31 July and 31 August return of AY 2026-27 to 21 November, which the circular does not do, and shown those clients
--   a date the law does not give them.
--
-- WHAT THIS DOES
--   1. `due_date_extensions.extends_from`: the due date the notification extends from, where its text names one (or, for a date the
--      statute defines by reference to it, the date that reference gives). NULL: the extension reaches every obligation it covers,
--      as before.
--   2. `apply_due_date_extensions` asks it on both branches: an obligation is moved only where its rule date is `extends_from`, and
--      a moved obligation whose extension now names a different `extends_from` is put back. The body is migration 803's, the only
--      earlier definition, with those two conditions added and nothing else changed. `domain/compliance/due_date_extensions.in_force`
--      states the same rule for a date worked out on the spot, and tests/test_the_date_the_law_now_sets_is_one_rule_pg.py holds the
--      two to one answer.
--
-- WHO: unchanged. The API alone, with its service-role client; nothing is granted to the signed-in or anonymous roles.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.due_date_extensions ADD COLUMN IF NOT EXISTS extends_from DATE;

COMMENT ON COLUMN public.due_date_extensions.extends_from IS
  'POST-A-718, migration 838. The due date the notification extends from, where its text names one: the extension then moves only '
  'an obligation whose rule date is this date. NULL: every obligation of its type whose period start it covers.';

CREATE OR REPLACE FUNCTION public.apply_due_date_extensions(p_obligation_type text DEFAULT NULL, p_firm_id uuid DEFAULT NULL,
                                                            p_client_id uuid DEFAULT NULL)
RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_extended integer;
    v_restored integer;
BEGIN
    WITH candidates AS (
        SELECT r.id, COALESCE(r.statutory_due_date, r.due_date) AS rule_date, r.obligation_type, r.period_start, c.state_code
        FROM public.compliance_records r
        JOIN public.clients c ON c.id = r.client_id
        WHERE r.deleted_at IS NULL
          AND (p_obligation_type IS NULL OR r.obligation_type = p_obligation_type)
          AND (p_firm_id IS NULL OR r.firm_id = p_firm_id)
          AND (p_client_id IS NULL OR r.client_id = p_client_id)
    ),
    best AS (
        SELECT DISTINCT ON (k.id) k.id AS record_id, k.rule_date, e.id AS extension_id, e.extended_due_date
        FROM candidates k
        JOIN public.due_date_extensions e
          ON e.withdrawn_at IS NULL
         AND e.obligation_type = k.obligation_type
         AND k.period_start BETWEEN e.covers_from AND e.covers_to
         AND (e.state_codes IS NULL OR k.state_code = ANY (e.state_codes))
         AND (e.extends_from IS NULL OR e.extends_from = k.rule_date)
         AND e.extended_due_date > k.rule_date
        ORDER BY k.id, e.extended_due_date DESC, e.recorded_at DESC, e.id
    )
    UPDATE public.compliance_records r
       SET statutory_due_date = b.rule_date, due_date = b.extended_due_date, due_date_extension_id = b.extension_id,
           updated_at = now()
      FROM best b
     WHERE r.id = b.record_id
       AND (r.due_date_extension_id IS DISTINCT FROM b.extension_id OR r.due_date IS DISTINCT FROM b.extended_due_date);
    GET DIAGNOSTICS v_extended = ROW_COUNT;

    UPDATE public.compliance_records r
       SET due_date = r.statutory_due_date, statutory_due_date = NULL, due_date_extension_id = NULL, updated_at = now()
     WHERE r.due_date_extension_id IS NOT NULL
       AND (p_obligation_type IS NULL OR r.obligation_type = p_obligation_type)
       AND (p_firm_id IS NULL OR r.firm_id = p_firm_id)
       AND (p_client_id IS NULL OR r.client_id = p_client_id)
       AND NOT EXISTS (
           SELECT 1 FROM public.due_date_extensions e JOIN public.clients c ON c.id = r.client_id
            WHERE e.id = r.due_date_extension_id AND e.withdrawn_at IS NULL
              AND r.period_start BETWEEN e.covers_from AND e.covers_to
              AND (e.state_codes IS NULL OR c.state_code = ANY (e.state_codes))
              AND (e.extends_from IS NULL OR e.extends_from = r.statutory_due_date));
    GET DIAGNOSTICS v_restored = ROW_COUNT;

    RETURN v_extended + v_restored;
END
$$;

COMMENT ON FUNCTION public.apply_due_date_extensions(text, uuid, uuid) IS
  'POST-B-324, migration 803; POST-A-718, migration 838. Sets each obligation''s due date from the latest live extension that covers '
  'it, reaches its rule date (extends_from, where the extension names one) and is later than that date, and puts the rule''s date '
  'back where none covers it any more. NULL arguments: every type, firm or client. Returns how many obligations changed. '
  'Idempotent. Called by the API alone.';

REVOKE ALL ON FUNCTION public.apply_due_date_extensions(text, uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.apply_due_date_extensions(text, uuid, uuid) TO service_role;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'due_date_extensions' AND column_name = 'extends_from') THEN
        RAISE EXCEPTION 'migration 838: due_date_extensions.extends_from was not added';
    END IF;
    IF has_table_privilege('authenticated', 'public.due_date_extensions', 'SELECT, INSERT, UPDATE, DELETE')
       OR has_table_privilege('anon', 'public.due_date_extensions', 'SELECT, INSERT, UPDATE, DELETE') THEN
        RAISE EXCEPTION 'migration 838: a signed-in or anonymous role still reaches due_date_extensions';
    END IF;
END $$;

COMMIT;
