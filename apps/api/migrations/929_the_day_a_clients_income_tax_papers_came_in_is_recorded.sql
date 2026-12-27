-- Migration 929: the day a client's income-tax papers for a year came in is recorded (POST-A-068).
--
-- WHAT WAS MISSING
--   A filing season is worked by who has sent their papers and who has not, and the list of returns by stage had to say that nothing recorded it.
--
-- WHAT THIS DOES
--   One row a client a financial year, made by a person: the Indian day everything needed for the return was in hand, and a note of their own. No row
--   means nobody has said so, which is not the same as the papers not being there. It moves no return and says nothing about what the papers hold.
--
-- WHO MAY TOUCH IT: the API alone, naming the firm and the client it has asserted. Nobody signed in holds a privilege; the row policies are the second lock.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.itr_papers_received (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id         UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
    client_id       UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    financial_year  TEXT        NOT NULL,
    received_on     DATE        NOT NULL,
    note            TEXT,
    recorded_by     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT itr_papers_received_year_check CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
    CONSTRAINT itr_papers_received_note_check CHECK (note IS NULL OR char_length(btrim(note)) BETWEEN 1 AND 500),
    CONSTRAINT itr_papers_received_one_a_client_a_year UNIQUE (firm_id, client_id, financial_year)
);

COMMENT ON TABLE public.itr_papers_received IS
    'POST-A-068, migration 929. The Indian day a person said a client''s papers for an income-tax return were all in hand. No row: nobody has said so. '
    'Written by the API only; it moves no return.';

-- The database refuses a row whose client, or whose recorder, is another firm's.
SELECT public.guard_client_firm('public.itr_papers_received');
SELECT public.guard_member_firm('public.itr_papers_received');

DROP TRIGGER IF EXISTS trg_audit_capture ON public.itr_papers_received;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.itr_papers_received
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

ALTER TABLE public.itr_papers_received ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.itr_papers_received FROM PUBLIC;
REVOKE ALL ON public.itr_papers_received FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.itr_papers_received TO service_role;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['itr_papers_received'] LOOP
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_firm_isolation', t);
    EXECUTE format('CREATE POLICY %I ON public.%I FOR ALL TO authenticated '
                   'USING (firm_id = (SELECT public.get_my_firm_id())) WITH CHECK (firm_id = (SELECT public.get_my_firm_id()))',
                   t || '_firm_isolation', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_assignment_scope', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                   'USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false)) '
                   'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))',
                   t || '_assignment_scope', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_internal_partner_only', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                   'USING ((SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text) '
                   'WITH CHECK ((SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)',
                   t || '_internal_partner_only', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_insert', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_insert', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_update', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR UPDATE TO authenticated USING '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false)) '
                   'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_update', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_delete', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR DELETE TO authenticated USING '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_delete', t);
    END LOOP;
END $$;

COMMIT;
