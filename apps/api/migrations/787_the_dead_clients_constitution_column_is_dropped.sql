-- Migration 787: drop `clients.constitution`, a second vocabulary for a client's legal form that nothing reads or writes (ledger POST-B-310).
--
-- Migration 003 gave `clients` a `constitution TEXT` with its own eight-value CHECK (`clients_constitution_check`). The product records a
-- client's legal form in `entity_type`, which migration 453 widened to eleven values (HUF, AOP and BOI) and which
-- `domain/income_tax/assessee.py` maps to a tax basis; 453 left `constitution` alone on purpose ("widening a dead column is a second place to
-- say the same thing"). It stayed a trap: a reader who trusted it would get a different answer from `entity_type`, or nothing. Decided by the
-- owner on 1-12-2026: remove it now.
--
-- READ FROM PRODUCTION ON 2-12-2026 (read-only): 11 clients, NONE with a value in `constitution`, so no data is lost; no function body, index
-- or policy mentions it; its own CHECK is the one constraint; and ONE view depends on it. Nothing in apps/api or apps/web reads or writes it.
--
-- THE VIEW. `public.clients_external` (migration 073, Guardrail G2, `WHERE is_internal = false`) names it in an explicit column list
-- (migration 556 recreated the view that way), so the column cannot be dropped while it does. Nothing in the product reads the view
-- (`tests/test_the_revenue_ops_design_record_names_what_exists.py::test_nothing_reads_the_clients_external_view`), but it is the single
-- predicate the design record names, so it is recreated and not dropped, exactly as 556 did: the same predicate, `security_invoker`, the same
-- column list MINUS `constitution`, SELECT for the three roles that held it, restated because a dropped view loses its grants.
--
-- WHAT THIS DOES NOT DO. It does not touch `entity_type` or its CHECK.
--
-- One transaction (the runner applies each file in one). Locks `clients` for the length of the ALTER, which on eleven rows is nothing.
-- Reversible: 787_..._rollback.sql adds the column back, empty, with its CHECK, and recreates the view as it was. Idempotent.

DROP VIEW IF EXISTS public.clients_external;

ALTER TABLE public.clients DROP COLUMN IF EXISTS constitution;   -- clients_constitution_check goes with it

CREATE VIEW public.clients_external
WITH (security_invoker = true) AS
  SELECT id, client_name, entity_type, pan, gstin, mobile, email, address_line1, address_line2, city, state, pincode, state_code,
         financial_year_start, financial_year_end, gst_registration_date, gst_filing_frequency, assigned_to, status, notes,
         created_at, updated_at, deleted_at, firm_id, legal_name, trade_name, assigned_manager, assigned_executive,
         onboarding_status, phone, portal_enabled, portal_user_id, portal_invited_at, credit_limit_paise, payment_terms_days,
         is_internal
    FROM public.clients
   WHERE is_internal = false;

REVOKE ALL ON public.clients_external FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.clients_external TO anon, authenticated, service_role;

COMMENT ON VIEW public.clients_external IS
  'Amd v1.1 Guardrail G2: the single predicate (is_internal=false) feeding client counts, Clients list, Health triage, lifecycle dashboards, and client-facing Deadlines.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name IN ('clients', 'clients_external') AND column_name = 'constitution') THEN
        RAISE EXCEPTION 'migration 787: constitution is still on clients or clients_external';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'public.clients'::regclass AND conname = 'clients_constitution_check') THEN
        RAISE EXCEPTION 'migration 787: clients_constitution_check is still there';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_class c WHERE c.oid = 'public.clients_external'::regclass
                      AND 'security_invoker=true' = ANY (c.reloptions)) THEN
        RAISE EXCEPTION 'migration 787: clients_external is not security_invoker, so the caller''s row security would not apply through it';
    END IF;
    IF NOT (has_table_privilege('anon', 'public.clients_external', 'SELECT')
            AND has_table_privilege('authenticated', 'public.clients_external', 'SELECT')
            AND has_table_privilege('service_role', 'public.clients_external', 'SELECT')) THEN
        RAISE EXCEPTION 'migration 787: clients_external lost its SELECT grants';
    END IF;
    IF has_table_privilege('authenticated', 'public.clients_external', 'INSERT')
       OR has_table_privilege('authenticated', 'public.clients_external', 'UPDATE')
       OR has_table_privilege('authenticated', 'public.clients_external', 'DELETE') THEN
        RAISE EXCEPTION 'migration 787: clients_external can be written through';
    END IF;
END $$;
