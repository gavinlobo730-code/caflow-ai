-- 956: an LLP's partners, and what its two yearly filings ask that the books cannot say (POST-A-614)
--
-- An LLP files its annual return on LLP Form 11 within sixty days of its year (LLP Act 2008 s.35(1)) and its Statement of Account and Solvency on LLP Form 8 within
-- thirty days of the end of six months after it (s.34(3); LLP Rules 2009 rule 24(4)). Form 11 is a list of its partners and Form 8 is its books laid out in the
-- form's own lines, and the product had nowhere to keep either the partners or what a CA says of the lines.
--
-- llp_partners     one row a partner, an individual or a body corporate, with the particulars fields 7 and 8 of Form 11 ask. A partner who leaves keeps the row,
--                  with the day they left; only a row typed by mistake is removed, and it is kept with who removed it.
-- llp_form_papers  what a CA said for one form of one year: which line of Form 8 an account is on where the books do not say, the turnover by kind, the contingent
--                  liabilities, the penalties and compounding. The shape is the API's to hold (`models/llp.py`).
--
-- client_statutory_identity.llpin  the LLP's number with the Registrar.
--
-- All are written and read by the API alone. No row changes. Rollback: 956_an_llps_partners_and_what_its_two_yearly_filings_ask_are_kept_rollback.sql, which loses what was recorded.

BEGIN;

CREATE TABLE IF NOT EXISTS public.llp_partners (
  id                     UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id                UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id              UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  kind                   TEXT        NOT NULL,
  -- Which row of Form 11's field 9 a body corporate is counted in. NULL for an individual.
  body_type              TEXT,
  name                   TEXT        NOT NULL,
  designated             BOOLEAN     NOT NULL DEFAULT false,
  -- DPIN, PAN or passport number of an individual; CIN, FCRN, LLPIN, FLLPIN or another number of a body corporate.
  identifier_kind        TEXT,
  identifier             TEXT,
  address                TEXT,
  country                TEXT,
  -- Who signs for a body corporate.
  nominee_name           TEXT,
  nominee_identifier     TEXT,
  nominee_designation    TEXT,
  appointed_on           DATE,
  ceased_on              DATE,
  designation_changed_on DATE,
  previous_designation   TEXT,
  previous_name          TEXT,
  obligation_paise       BIGINT,
  received_paise         BIGINT,
  -- 120 days or more in India in the financial year (section 7, Explanation, as amended in 2021). NULL: not said.
  resident_in_india      BOOLEAN,
  llps_count             INTEGER,
  companies_count        INTEGER,
  notes                  TEXT,
  created_by             UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_by             UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  removed_at             TIMESTAMPTZ,
  removed_by             UUID        REFERENCES public.users(id) ON DELETE SET NULL,

  CONSTRAINT llp_partners_kind CHECK (kind IN ('individual', 'body_corporate')),
  CONSTRAINT llp_partners_body CHECK ((kind = 'body_corporate') = (body_type IS NOT NULL)
    AND (body_type IS NULL OR body_type IN ('llp', 'company', 'foreign_llp', 'foreign_company', 'llp_outside_india', 'company_outside_india'))),
  CONSTRAINT llp_partners_name CHECK (char_length(btrim(name)) BETWEEN 1 AND 200),
  CONSTRAINT llp_partners_identifier CHECK ((identifier IS NULL) = (identifier_kind IS NULL)
    AND (identifier_kind IS NULL OR identifier_kind IN ('DPIN', 'PAN', 'PASSPORT', 'CIN', 'FCRN', 'LLPIN', 'FLLPIN', 'OTHER'))),
  CONSTRAINT llp_partners_days CHECK (ceased_on IS NULL OR appointed_on IS NULL OR ceased_on >= appointed_on),
  CONSTRAINT llp_partners_money CHECK (coalesce(obligation_paise, 0) >= 0 AND coalesce(received_paise, 0) >= 0),
  CONSTRAINT llp_partners_counts CHECK (coalesce(llps_count, 0) >= 0 AND coalesce(companies_count, 0) >= 0)
);
CREATE INDEX IF NOT EXISTS idx_llp_partners_client ON public.llp_partners (firm_id, client_id) WHERE removed_at IS NULL;
COMMENT ON TABLE public.llp_partners IS
  'POST-A-614, migration 956. The partners of a client that is an LLP, with what LLP Form 11 asks of each. One who left keeps the row and the day.';

ALTER TABLE public.llp_partners ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "llp_partners_firm_isolation" ON public.llp_partners;
CREATE POLICY "llp_partners_firm_isolation" ON public.llp_partners
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "llp_partners_assignment_scope" ON public.llp_partners;
CREATE POLICY "llp_partners_assignment_scope" ON public.llp_partners
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "llp_partners_internal_partner_only" ON public.llp_partners;
CREATE POLICY "llp_partners_internal_partner_only" ON public.llp_partners
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "llp_partners_ro_insert" ON public.llp_partners;
CREATE POLICY "llp_partners_ro_insert" ON public.llp_partners
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "llp_partners_ro_update" ON public.llp_partners;
CREATE POLICY "llp_partners_ro_update" ON public.llp_partners
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "llp_partners_ro_delete" ON public.llp_partners;
CREATE POLICY "llp_partners_ro_delete" ON public.llp_partners
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.llp_partners FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.llp_partners TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.llp_partners');
    PERFORM public.guard_member_firm('public.llp_partners');
END $$;

CREATE TABLE IF NOT EXISTS public.llp_form_papers (
  id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id        UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id      UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  financial_year TEXT        NOT NULL,
  form           TEXT        NOT NULL,
  answers        JSONB       NOT NULL DEFAULT '{}'::jsonb,
  updated_by     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT llp_form_papers_year CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT llp_form_papers_form CHECK (form IN ('form_8', 'form_11')),
  CONSTRAINT llp_form_papers_answers CHECK (jsonb_typeof(answers) = 'object'),
  CONSTRAINT llp_form_papers_one_a_year UNIQUE (client_id, financial_year, form)
);
COMMENT ON TABLE public.llp_form_papers IS
  'POST-A-614, migration 956. What a CA said for LLP Form 8 or Form 11 of one year that the books and the partners'' record do not say.';

ALTER TABLE public.llp_form_papers ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "llp_form_papers_firm_isolation" ON public.llp_form_papers;
CREATE POLICY "llp_form_papers_firm_isolation" ON public.llp_form_papers
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "llp_form_papers_assignment_scope" ON public.llp_form_papers;
CREATE POLICY "llp_form_papers_assignment_scope" ON public.llp_form_papers
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "llp_form_papers_internal_partner_only" ON public.llp_form_papers;
CREATE POLICY "llp_form_papers_internal_partner_only" ON public.llp_form_papers
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "llp_form_papers_ro_insert" ON public.llp_form_papers;
CREATE POLICY "llp_form_papers_ro_insert" ON public.llp_form_papers
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "llp_form_papers_ro_update" ON public.llp_form_papers;
CREATE POLICY "llp_form_papers_ro_update" ON public.llp_form_papers
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "llp_form_papers_ro_delete" ON public.llp_form_papers;
CREATE POLICY "llp_form_papers_ro_delete" ON public.llp_form_papers
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.llp_form_papers FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.llp_form_papers TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.llp_form_papers');
    PERFORM public.guard_member_firm('public.llp_form_papers');
END $$;

-- The LLP's own number with the Registrar, which both forms begin with. Its shape is not checked: no text read says what it is.
ALTER TABLE public.client_statutory_identity ADD COLUMN IF NOT EXISTS llpin TEXT;
ALTER TABLE public.client_statutory_identity DROP CONSTRAINT IF EXISTS client_statutory_identity_llpin_check;
ALTER TABLE public.client_statutory_identity ADD CONSTRAINT client_statutory_identity_llpin_check CHECK (llpin IS NULL OR char_length(btrim(llpin)) BETWEEN 1 AND 20) NOT VALID;
ALTER TABLE public.client_statutory_identity VALIDATE CONSTRAINT client_statutory_identity_llpin_check;
COMMENT ON COLUMN public.client_statutory_identity.llpin IS 'Migration 956. The Limited Liability Partnership Identification Number of a client that is an LLP.';

COMMIT;
