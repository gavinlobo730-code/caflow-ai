-- 986_what_decides_whether_a_company_files_in_xbrl.sql
--
-- WHAT IS WRONG
--     A company files its financial statements either in Form AOC-4 or in Form AOC-4 XBRL (rule 3 of the Companies (Filing of Documents and Forms in XBRL) Rules
--     2015, as substituted on 7-11-2017), and the product prepared an XBRL file for any company without saying whether it files one. Two of the facts the rule
--     turns on, whether the company is listed or an Indian subsidiary of one that is, and whether its business is one the rule exempts, are in no ledger.
--
-- WHAT THIS DOES
--     xbrl_filing_classes: what the CA says of those facts for a year, one row a client a year. A year with no row uses the newest one before it, and the screen
--     says which. A NULL is "nobody has said" and is never read as no. The capital, the turnover and the standards are read from the books and the client's record,
--     so none is kept here.
--
-- Written by the API alone, after it has asked who is calling. Nothing stored changes.

BEGIN;

CREATE TABLE IF NOT EXISTS public.xbrl_filing_classes (
  id                    UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id               UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id             UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  financial_year        TEXT        NOT NULL,
  -- Listed with a stock exchange in India, or an Indian subsidiary of a company that is.
  listed_or_subsidiary  BOOLEAN,
  -- A business the rule's second proviso exempts, or 'none' of them.
  business              TEXT,
  -- For a company on Ind AS: it chose to follow them, and is not required to.
  ind_as_by_choice      BOOLEAN,
  recorded_by           UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT xbrl_filing_classes_year CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT xbrl_filing_classes_business CHECK (business IS NULL OR business IN ('nbfc', 'housing_finance', 'banking', 'insurance', 'none')),
  CONSTRAINT xbrl_filing_classes_one_a_year UNIQUE (client_id, financial_year)
);
COMMENT ON TABLE public.xbrl_filing_classes IS
  'POST-B-256, migration 986. What the CA says of a company that decides whether it files in XBRL and that no ledger holds. NULL: nobody has said.';

ALTER TABLE public.xbrl_filing_classes ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "xbrl_filing_classes_firm_isolation" ON public.xbrl_filing_classes;
CREATE POLICY "xbrl_filing_classes_firm_isolation" ON public.xbrl_filing_classes
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "xbrl_filing_classes_assignment_scope" ON public.xbrl_filing_classes;
CREATE POLICY "xbrl_filing_classes_assignment_scope" ON public.xbrl_filing_classes
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "xbrl_filing_classes_internal_partner_only" ON public.xbrl_filing_classes;
CREATE POLICY "xbrl_filing_classes_internal_partner_only" ON public.xbrl_filing_classes
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "xbrl_filing_classes_ro_insert" ON public.xbrl_filing_classes;
CREATE POLICY "xbrl_filing_classes_ro_insert" ON public.xbrl_filing_classes
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "xbrl_filing_classes_ro_update" ON public.xbrl_filing_classes;
CREATE POLICY "xbrl_filing_classes_ro_update" ON public.xbrl_filing_classes
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "xbrl_filing_classes_ro_delete" ON public.xbrl_filing_classes;
CREATE POLICY "xbrl_filing_classes_ro_delete" ON public.xbrl_filing_classes
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.xbrl_filing_classes FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.xbrl_filing_classes TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.xbrl_filing_classes');
    PERFORM public.guard_member_firm('public.xbrl_filing_classes');
END $$;

COMMIT;
