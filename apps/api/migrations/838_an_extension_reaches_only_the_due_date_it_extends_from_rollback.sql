-- Rollback of migration 838. Refused while a live extension names the date it extends from: without the column that extension would
-- reach every obligation of its type, which is what 838 exists to stop. Otherwise the function goes back to migration 803's body
-- (restated from 803 verbatim) and the column is dropped.

BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.due_date_extensions WHERE extends_from IS NOT NULL AND withdrawn_at IS NULL) THEN
        RAISE EXCEPTION 'rollback of migration 838 refused: a live extension names the due date it extends from';
    END IF;
END $$;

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
              AND (e.state_codes IS NULL OR c.state_code = ANY (e.state_codes)));
    GET DIAGNOSTICS v_restored = ROW_COUNT;

    RETURN v_extended + v_restored;
END
$$;

COMMENT ON FUNCTION public.apply_due_date_extensions(text, uuid, uuid) IS
  'POST-B-324, migration 803. Sets each obligation''s due date from the latest live extension that covers it and is later than the '
  'rule''s date, and puts the rule''s date back where none covers it any more. NULL arguments: every type, firm or client. Returns '
  'how many obligations changed. Idempotent. Called by the API alone.';

REVOKE ALL ON FUNCTION public.apply_due_date_extensions(text, uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.apply_due_date_extensions(text, uuid, uuid) TO service_role;

ALTER TABLE public.due_date_extensions DROP COLUMN IF EXISTS extends_from;

COMMIT;
