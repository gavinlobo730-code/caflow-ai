-- Migration 911: three facts about a client's GST registrations that only the CA or the portal knows (POST-C-031, POST-A-850,
-- POST-A-851).
--
-- WHAT WAS WRONG
--
-- 1. The portal keeps two running statements per GSTIN beside the electronic credit ledger: the Electronic Credit Reversal and
--    Re-claimed Statement, and the RCM Liability/ITC Statement. A GSTR-3B that claims back more than the first holds, or claims more
--    reverse-charge credit than the second holds, is warned about and will be refused, and none can be filed while either balance is
--    negative (GSTN advisory 643 of 29-12-2025). The product could not check it: each statement opened with a balance the taxpayer
--    declared to the portal, and nothing here kept that figure.
-- 2. A quarterly filer may furnish the documents of the first two months of a quarter early (CGST Rule 59(2)), and those "shall not be
--    furnished in FORM GSTR-1 for the said quarter" (Rule 59(3)). Nothing recorded what was furnished, so the quarter's return carried
--    all three months and told the CA to take the two out by hand.
-- 3. A client's ADDITIONAL registrations can record the day they ended (client_gst_registrations.effective_to). The first, which is
--    kept on the client itself, could not, so the final return of a cancelled client with one GSTIN was refused.
--
-- WHAT THIS DOES
--
-- `gst_portal_statement_openings`: the opening balance of one of the two statements for one return window, as the CA read it off the
-- portal. SIGNED, unlike the credit ledger's (474): both statements can stand below zero, which is the case that stops a filing.
-- `gst_iff_furnished`: one row per month furnished through the facility, with the day and the documents. A month recorded by mistake
-- is retracted with a reason and stays; one live row per registration and month.
-- `clients.gst_registration_end_date`: the day the first registration ended. NULL is "not recorded as ended", never "ended".
--
-- Nothing here files, posts or locks anything. Both tables are the API's alone: no privilege is granted to `authenticated`, and the
-- row policies are kept as the second lock with the assignment scope every client table carries.

BEGIN;

CREATE TABLE IF NOT EXISTS public.gst_portal_statement_openings (
  id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id       UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  -- The two statements are kept per GSTIN, and a client may hold several (migration 390).
  gstin         TEXT        NOT NULL,
  -- 'credit_reclaim' is the Electronic Credit Reversal and Re-claimed Statement; 'reverse_charge' the RCM Liability/ITC Statement.
  statement     TEXT        NOT NULL,
  -- The first day of the return window this is the OPENING balance of (the credit ledger's own shape, migration 474).
  window_start  DATE        NOT NULL,
  igst_paise    BIGINT      NOT NULL,
  cgst_paise    BIGINT      NOT NULL,
  sgst_paise    BIGINT      NOT NULL,
  cess_paise    BIGINT      NOT NULL,
  note          TEXT,
  recorded_by   UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT gst_portal_statement_openings_gstin CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
  CONSTRAINT gst_portal_statement_openings_statement CHECK (statement IN ('credit_reclaim', 'reverse_charge')),
  CONSTRAINT gst_portal_statement_openings_month_start CHECK (EXTRACT(day FROM window_start) = 1),
  CONSTRAINT gst_portal_statement_openings_note CHECK (char_length(coalesce(note, '')) <= 500),
  CONSTRAINT gst_portal_statement_openings_one_per_window UNIQUE (client_id, gstin, statement, window_start)
);

COMMENT ON TABLE public.gst_portal_statement_openings IS
  'POST-C-031, migration 911. The opening balance of the Electronic Credit Reversal and Re-claimed Statement or of the RCM Liability/ITC '
  'Statement for one return window, as a CA read it off the portal. Signed: either can be negative, and a negative balance stops a '
  'GSTR-3B (GSTN advisory 643). An input to a check on the return; posts nothing.';

CREATE INDEX IF NOT EXISTS idx_gst_portal_statement_openings_client
  ON public.gst_portal_statement_openings (firm_id, client_id, gstin, statement, window_start);

ALTER TABLE public.gst_portal_statement_openings ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "gst_portal_statement_openings_firm_isolation" ON public.gst_portal_statement_openings;
CREATE POLICY "gst_portal_statement_openings_firm_isolation" ON public.gst_portal_statement_openings
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "gst_portal_statement_openings_assignment_scope" ON public.gst_portal_statement_openings;
CREATE POLICY "gst_portal_statement_openings_assignment_scope" ON public.gst_portal_statement_openings
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "gst_portal_statement_openings_internal_partner_only" ON public.gst_portal_statement_openings;
CREATE POLICY "gst_portal_statement_openings_internal_partner_only" ON public.gst_portal_statement_openings
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "gst_portal_statement_openings_ro_insert" ON public.gst_portal_statement_openings;
CREATE POLICY "gst_portal_statement_openings_ro_insert" ON public.gst_portal_statement_openings
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_portal_statement_openings_ro_update" ON public.gst_portal_statement_openings;
CREATE POLICY "gst_portal_statement_openings_ro_update" ON public.gst_portal_statement_openings
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_portal_statement_openings_ro_delete" ON public.gst_portal_statement_openings;
CREATE POLICY "gst_portal_statement_openings_ro_delete" ON public.gst_portal_statement_openings
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.gst_portal_statement_openings FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.gst_portal_statement_openings TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gst_portal_statement_openings');
    PERFORM public.guard_member_firm('public.gst_portal_statement_openings');
END $$;

CREATE TABLE IF NOT EXISTS public.gst_iff_furnished (
  id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id       UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  gstin              TEXT        NOT NULL,
  -- MMYYYY of the calendar month the documents were furnished for (not the quarter's key).
  period             TEXT        NOT NULL,
  furnished_on       DATE        NOT NULL,
  -- The portal's own reference, where the CA has it.
  arn                TEXT,
  -- What was furnished: one object per document (its kind, id, number, date, recipient and amounts), as the CA confirmed it that day.
  documents          JSONB       NOT NULL,
  note               TEXT,
  recorded_by        UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  retracted_at       TIMESTAMPTZ,
  retracted_by       UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  retraction_reason  TEXT,

  CONSTRAINT gst_iff_furnished_gstin CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
  CONSTRAINT gst_iff_furnished_period CHECK (period ~ '^(0[1-9]|1[0-2])20[0-9]{2}$'),
  -- The third month of a quarter has no facility (Rule 59(2)).
  CONSTRAINT gst_iff_furnished_month_of_the_quarter CHECK (left(period, 2) NOT IN ('03', '06', '09', '12')),
  -- From the 1st of the month after it (Rule 59(2)). CASE, so a period that is not one is refused by its own rule and not by a cast.
  CONSTRAINT gst_iff_furnished_after_the_month CHECK (
    CASE WHEN period ~ '^(0[1-9]|1[0-2])20[0-9]{2}$'
         THEN furnished_on >= (make_date(right(period, 4)::int, left(period, 2)::int, 1) + INTERVAL '1 month')::date
         ELSE false END),
  CONSTRAINT gst_iff_furnished_documents CHECK (
    jsonb_typeof(documents) = 'array' AND jsonb_array_length(documents) BETWEEN 1 AND 5000),
  CONSTRAINT gst_iff_furnished_arn CHECK (arn IS NULL OR char_length(btrim(arn)) BETWEEN 1 AND 50),
  CONSTRAINT gst_iff_furnished_note CHECK (char_length(coalesce(note, '')) <= 500),
  CONSTRAINT gst_iff_furnished_retraction_says_why CHECK (
    (retracted_at IS NULL AND retracted_by IS NULL AND retraction_reason IS NULL)
    OR (retracted_at IS NOT NULL AND btrim(coalesce(retraction_reason, '')) <> ''))
);

COMMENT ON TABLE public.gst_iff_furnished IS
  'POST-A-850, migration 911. A month a quarterly filer furnished through the Invoice Furnishing Facility (CGST Rule 59(2)), with its '
  'documents, recorded by the CA after doing it on the portal. The quarter''s GSTR-1 leaves these documents out (Rule 59(3)). '
  'Transmits nothing and locks nothing.';

CREATE UNIQUE INDEX IF NOT EXISTS uq_gst_iff_furnished_one_live_per_month
  ON public.gst_iff_furnished (client_id, gstin, period) WHERE retracted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_gst_iff_furnished_client
  ON public.gst_iff_furnished (firm_id, client_id, gstin, period);

ALTER TABLE public.gst_iff_furnished ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "gst_iff_furnished_firm_isolation" ON public.gst_iff_furnished;
CREATE POLICY "gst_iff_furnished_firm_isolation" ON public.gst_iff_furnished
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "gst_iff_furnished_assignment_scope" ON public.gst_iff_furnished;
CREATE POLICY "gst_iff_furnished_assignment_scope" ON public.gst_iff_furnished
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "gst_iff_furnished_internal_partner_only" ON public.gst_iff_furnished;
CREATE POLICY "gst_iff_furnished_internal_partner_only" ON public.gst_iff_furnished
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "gst_iff_furnished_ro_insert" ON public.gst_iff_furnished;
CREATE POLICY "gst_iff_furnished_ro_insert" ON public.gst_iff_furnished
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_iff_furnished_ro_update" ON public.gst_iff_furnished;
CREATE POLICY "gst_iff_furnished_ro_update" ON public.gst_iff_furnished
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_iff_furnished_ro_delete" ON public.gst_iff_furnished;
CREATE POLICY "gst_iff_furnished_ro_delete" ON public.gst_iff_furnished
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.gst_iff_furnished FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.gst_iff_furnished TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gst_iff_furnished');
    PERFORM public.guard_member_firm('public.gst_iff_furnished');
END $$;

ALTER TABLE public.clients ADD COLUMN IF NOT EXISTS gst_registration_end_date DATE;
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_gst_registration_ends_after_it_begins;
ALTER TABLE public.clients ADD CONSTRAINT clients_gst_registration_ends_after_it_begins CHECK (
  gst_registration_end_date IS NULL OR gst_registration_date IS NULL OR gst_registration_end_date >= gst_registration_date) NOT VALID;
ALTER TABLE public.clients VALIDATE CONSTRAINT clients_gst_registration_ends_after_it_begins;
COMMENT ON COLUMN public.clients.gst_registration_end_date IS
  'POST-A-851, migration 911. The day the client''s first GST registration (clients.gstin) was cancelled or surrendered. NULL is not '
  'recorded as ended. An additional registration keeps its own on client_gst_registrations.effective_to.';

COMMIT;
