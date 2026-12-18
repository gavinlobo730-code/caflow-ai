-- Migration 853: a client records its business turnover for a year, which decides whether it is a buyer under s.194Q (POST-A-612).
--
-- WHAT THE LAW ASKS (read 18-12-2026 IST in the stored texts)
--   * 1961 Act s.194Q(1), Explanation: a "buyer" is "a person whose total sales, gross receipts or turnover from the business
--     carried on by him exceed ten crore rupees during the financial year immediately preceding the financial year in which the
--     purchase of goods is carried out", not being a person the Central Government notifies.
--   * 2025 Act s.402(6), Table Sl. No. 1: the same words for a purchase of goods under s.393(1) [Table: Sl. No. 8(ii)], "tax year"
--     for "financial year".
--   Nothing in the product recorded that turnover, so the section was applied wherever the CA marked a supplier for it, whether
--   or not the client was a buyer that year.
--
-- WHAT THIS DOES
--   A client table (one row per client and year), written only by the API with its privileged client, in the shape every client
--   table carries since migration 370, with the tenant guards and the row-level audit trigger. The figure is the CA's statement
--   of the year's total sales, gross receipts or turnover from the business; the product does not derive it, and a year with no
--   row is NOT RECORDED (the TDS computation then says the buyer test is not settled), never nil.

BEGIN;

CREATE TABLE IF NOT EXISTS public.client_business_turnover (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          uuid NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        uuid NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    financial_year   text NOT NULL,
    turnover_paise   bigint NOT NULL,
    note             text,
    stated_by        uuid REFERENCES public.users(id),
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT client_business_turnover_year_check CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
    CONSTRAINT client_business_turnover_amount_check CHECK (turnover_paise >= 0),
    CONSTRAINT client_business_turnover_note_check CHECK (note IS NULL OR length(note) <= 500),
    CONSTRAINT uq_client_business_turnover UNIQUE (firm_id, client_id, financial_year)
);

SELECT public.guard_client_firm('public.client_business_turnover');
SELECT public.guard_member_firm('public.client_business_turnover');

DROP TRIGGER IF EXISTS trg_audit_capture ON public.client_business_turnover;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.client_business_turnover
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

ALTER TABLE public.client_business_turnover ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.client_business_turnover FROM PUBLIC;
REVOKE ALL ON public.client_business_turnover FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.client_business_turnover TO service_role;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['client_business_turnover'] LOOP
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
