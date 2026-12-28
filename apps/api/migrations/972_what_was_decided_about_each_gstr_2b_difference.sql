-- Migration 972: what the CA decided about each difference a GSTR-2B reconciliation found (POST-B-096).
--
-- WHAT WAS MISSING. A reconciliation says which bills the supplier has not filed, which documents have no bill and where the tax differs. Nothing recorded that
-- anybody looked at a difference, accepted it or sent it back, so a month's reconciliation could not be shown to have been reviewed.
--
-- WHAT THIS IS. One row for each decision, with the figures as they stood when it was made. A log: the server may add a row and read it, and nobody may change or remove
-- one, so a decision that turns out wrong is followed by another and both stand. It is evidence only. Nothing that works out a credit, a withholding or a return reads it.
--
-- WHAT A ROW POINTS AT. A GSTR-2B document by its own particulars (section, type, supplier, number), because an upload replaces the stored documents and their ids; a
-- bill nobody has filed by the bill. Each registration keeps its own reconciliation for a month (migration 794), so the row names the registration.
--
-- Additive and idempotent. Rollback: 972_..._rollback.sql.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.gstr2b_variance_reviews (
  id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id             UUID        NOT NULL REFERENCES public.firms(id)          ON DELETE CASCADE,
  client_id           UUID        NOT NULL REFERENCES public.clients(id)        ON DELETE CASCADE,
  -- The tax period, MMYYYY, as every GST table here writes it.
  return_period       TEXT        NOT NULL,
  registration_gstin  TEXT        NOT NULL,
  -- What kind of difference it was when the decision was made.
  match_status        TEXT        NOT NULL,
  section             TEXT,
  document_type       TEXT,
  supplier_gstin      TEXT,
  supplier_name       TEXT,
  document_number     TEXT,
  purchase_bill_id    UUID        REFERENCES public.purchase_bills(id) ON DELETE SET NULL,
  bill_no             TEXT,
  -- The figures decided on. NULL is a side that did not exist.
  book_taxable_paise    BIGINT,
  book_tax_paise        BIGINT,
  portal_taxable_paise  BIGINT,
  portal_tax_paise      BIGINT,
  decision            TEXT        NOT NULL,
  note                TEXT,
  decided_by          UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  decided_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT gstr2b_variance_reviews_period CHECK (return_period ~ '^(0[1-9]|1[0-2])20[0-9]{2}$'),
  CONSTRAINT gstr2b_variance_reviews_status CHECK (match_status IN ('amount_mismatch', 'missing_in_2b', 'missing_in_books')),
  CONSTRAINT gstr2b_variance_reviews_decision CHECK (decision IN ('accepted', 'with_supplier', 'correct_the_books', 'note')),
  CONSTRAINT gstr2b_variance_reviews_reason CHECK (decision NOT IN ('accepted', 'note') OR length(btrim(coalesce(note, ''))) > 0),
  CONSTRAINT gstr2b_variance_reviews_note CHECK (length(coalesce(note, '')) <= 1000),
  -- A document is known by its number and a bill by itself; a row naming neither points at nothing. A bill removed later leaves its number.
  CONSTRAINT gstr2b_variance_reviews_names_something CHECK (document_number IS NOT NULL OR bill_no IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_gstr2b_variance_reviews_client ON public.gstr2b_variance_reviews (firm_id, client_id, return_period);
COMMENT ON TABLE public.gstr2b_variance_reviews IS
  'POST-B-096, migration 972. A log of what was decided about each difference between the books and GSTR-2B. Evidence only: no credit and no return is worked from it. '
  'The server adds rows and never changes one.';

ALTER TABLE public.gstr2b_variance_reviews ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "gstr2b_variance_reviews_firm_isolation" ON public.gstr2b_variance_reviews;
CREATE POLICY "gstr2b_variance_reviews_firm_isolation" ON public.gstr2b_variance_reviews
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "gstr2b_variance_reviews_assignment_scope" ON public.gstr2b_variance_reviews;
CREATE POLICY "gstr2b_variance_reviews_assignment_scope" ON public.gstr2b_variance_reviews
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "gstr2b_variance_reviews_internal_partner_only" ON public.gstr2b_variance_reviews;
CREATE POLICY "gstr2b_variance_reviews_internal_partner_only" ON public.gstr2b_variance_reviews
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "gstr2b_variance_reviews_ro_insert" ON public.gstr2b_variance_reviews;
CREATE POLICY "gstr2b_variance_reviews_ro_insert" ON public.gstr2b_variance_reviews
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gstr2b_variance_reviews_ro_update" ON public.gstr2b_variance_reviews;
CREATE POLICY "gstr2b_variance_reviews_ro_update" ON public.gstr2b_variance_reviews
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gstr2b_variance_reviews_ro_delete" ON public.gstr2b_variance_reviews;
CREATE POLICY "gstr2b_variance_reviews_ro_delete" ON public.gstr2b_variance_reviews
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

-- The project grants everything on a new table to service_role by default: taken away first, so what follows is all it holds.
REVOKE ALL ON public.gstr2b_variance_reviews FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT ON public.gstr2b_variance_reviews TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gstr2b_variance_reviews');
    PERFORM public.guard_member_firm('public.gstr2b_variance_reviews');
END $$;

COMMIT;
