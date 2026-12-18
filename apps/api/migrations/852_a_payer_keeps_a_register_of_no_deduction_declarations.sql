-- Migration 852: a payer keeps a register of the no-deduction declarations it receives (POST-A-724, and POST-A-726 point (1)).
--
-- WHAT THE LAW ASKS (read 18-12-2026 IST in the stored texts)
--   * 1961 Act s.197A(1), (1A) and (1C) with rule 29C of the 1962 Rules: a resident payee may declare that the tax on his
--     estimated total income is nil, in Form 15G (or Form 15H for an individual of sixty or more); the payer allots each
--     declaration received in a quarter a unique identification number (rule 29C(3)), reports its particulars with that number in
--     the quarter's TDS statement even when no tax was deducted (29C(4)-(5)), keeps it seven years (29C(6)), and delivers a copy
--     to the Commissioner by the seventh day of the following month (s.197A(2)).
--   * From tax year 2026-27, the 2025 Act's s.393(6) with rule 211 of the 2026 Rules: the same declaration in Form No. 121, the
--     number allotted each quarter (211(3)), reported in the rule 219 statement regardless of deduction (211(4)), kept seven
--     years (211(5)), and a copy delivered by the seventh of the following month (s.393(7)).
--   * Neither rule states the number's format: it is the Director General of Income-tax (Systems)'s, which is not held here, so
--     the number is the payer's to record, not the product's to make up.
--
-- WHAT THIS DOES
--   A client table, written only by the API with its privileged client, in the shape every client table carries since migration
--   370 (firm isolation, the assignment scope, the internal practice's Partner-only rule, the read-only client rules), with the
--   tenant guards and the row-level audit trigger. `exemption_regime` is POST-A-726 point (1): the Kerala High Court (South
--   Indian Bank v. ITO, 25-11-2025) reads the test as the basic exemption limit, and no source says which regime's, so the CA
--   records it for each declarant and nothing is a default. A declaration is withdrawn by `withdrawn_at`, never deleted, because
--   the payer must be able to produce it for seven years.

BEGIN;

CREATE TABLE IF NOT EXISTS public.no_deduction_declarations (
    id                            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id                       uuid NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id                     uuid NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    vendor_id                     uuid REFERENCES public.vendors(id) ON DELETE SET NULL,
    declarant_name                text NOT NULL,
    declarant_pan                 text NOT NULL,
    form                          text NOT NULL,
    financial_year                text NOT NULL,
    received_on                   date NOT NULL,
    manner                        text NOT NULL,
    identification_number         text,
    income_nature                 text,
    declared_amount_paise         bigint,
    estimated_total_income_paise  bigint,
    aged_sixty_or_more            boolean,
    exemption_regime              text,
    copy_delivered_on             date,
    tds_return_id                 uuid REFERENCES public.tds_returns(id) ON DELETE SET NULL,
    note                          text,
    created_by                    uuid REFERENCES public.users(id),
    created_at                    timestamptz NOT NULL DEFAULT now(),
    updated_at                    timestamptz NOT NULL DEFAULT now(),
    withdrawn_at                  timestamptz,
    CONSTRAINT no_deduction_declarations_form_check CHECK (form IN ('15G', '15H', '121')),
    CONSTRAINT no_deduction_declarations_manner_check CHECK (manner IN ('paper', 'electronic')),
    CONSTRAINT no_deduction_declarations_regime_check CHECK (exemption_regime IS NULL OR exemption_regime IN ('old', 'new')),
    CONSTRAINT no_deduction_declarations_pan_check CHECK (declarant_pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'),
    CONSTRAINT no_deduction_declarations_year_check CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
    CONSTRAINT no_deduction_declarations_name_check CHECK (length(btrim(declarant_name)) BETWEEN 1 AND 200),
    CONSTRAINT no_deduction_declarations_number_check CHECK (identification_number IS NULL OR length(btrim(identification_number)) BETWEEN 1 AND 40),
    CONSTRAINT no_deduction_declarations_amounts_check CHECK (
        (declared_amount_paise IS NULL OR declared_amount_paise >= 0)
        AND (estimated_total_income_paise IS NULL OR estimated_total_income_paise >= 0)),
    CONSTRAINT no_deduction_declarations_note_check CHECK (note IS NULL OR length(note) <= 2000)
);

CREATE INDEX IF NOT EXISTS idx_no_deduction_declarations_client_year
    ON public.no_deduction_declarations (firm_id, client_id, financial_year, received_on);
-- One number names one declaration of a client's year (rule 29C(3), rule 211(3)); a withdrawn one frees nothing.
CREATE UNIQUE INDEX IF NOT EXISTS uq_no_deduction_declarations_number
    ON public.no_deduction_declarations (firm_id, client_id, financial_year, identification_number)
    WHERE identification_number IS NOT NULL;

SELECT public.guard_client_firm('public.no_deduction_declarations');
SELECT public.guard_member_firm('public.no_deduction_declarations');

DROP TRIGGER IF EXISTS trg_audit_capture ON public.no_deduction_declarations;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.no_deduction_declarations
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

ALTER TABLE public.no_deduction_declarations ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.no_deduction_declarations FROM PUBLIC;
REVOKE ALL ON public.no_deduction_declarations FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.no_deduction_declarations TO service_role;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['no_deduction_declarations'] LOOP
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
