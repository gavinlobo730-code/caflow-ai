-- 990_a_clients_month_on_one_page_is_kept_as_it_was_sent.sql
--
-- WHAT IS WRONG
--     Nothing told a client in one page what was done for them in a month. The figures are all in the books (what was filed, what was deposited, where the money went, what
--     customers owe) and a CA had to copy them into a letter by hand.
--
-- WHAT THIS DOES
--   1. `client_month_summaries`: what the CA chose to say about one month, up to three things to fix and a few words of their own. One row a client and month. No figure is
--      kept here: the page is worked out from the books each time it is opened.
--   2. `client_month_summary_sends`: the page AS IT WAS SENT, with who it reached. Kept because the books move afterwards and the question "what did we tell them" does not.
--      Only one send of a month runs at a time (a partial unique index), so two presses are one mail.
--   3. `shared_reports.report_type` also takes 'month_summary', for a page that is put on the client's portal too.
--
-- Written and read by the API alone, after it has asked who is calling. Nothing here sends anything by itself.

BEGIN;

CREATE TABLE IF NOT EXISTS public.client_month_summaries (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id     UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id   UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  month_start DATE        NOT NULL,
  points      JSONB       NOT NULL DEFAULT '[]'::jsonb,
  note        TEXT,
  updated_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT client_month_summaries_one_a_month UNIQUE (client_id, month_start),
  CONSTRAINT client_month_summaries_first_day CHECK (extract(day FROM month_start) = 1),
  CONSTRAINT client_month_summaries_points CHECK (jsonb_typeof(points) = 'array' AND jsonb_array_length(points) <= 3),
  CONSTRAINT client_month_summaries_note CHECK (length(coalesce(note, '')) <= 500)
);
CREATE INDEX IF NOT EXISTS idx_client_month_summaries_firm ON public.client_month_summaries (firm_id);

ALTER TABLE public.client_month_summaries ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "client_month_summaries_firm_isolation" ON public.client_month_summaries;
CREATE POLICY "client_month_summaries_firm_isolation" ON public.client_month_summaries
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "client_month_summaries_assignment_scope" ON public.client_month_summaries;
CREATE POLICY "client_month_summaries_assignment_scope" ON public.client_month_summaries
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "client_month_summaries_internal_partner_only" ON public.client_month_summaries;
CREATE POLICY "client_month_summaries_internal_partner_only" ON public.client_month_summaries
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "client_month_summaries_ro_insert" ON public.client_month_summaries;
CREATE POLICY "client_month_summaries_ro_insert" ON public.client_month_summaries
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_month_summaries_ro_update" ON public.client_month_summaries;
CREATE POLICY "client_month_summaries_ro_update" ON public.client_month_summaries
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_month_summaries_ro_delete" ON public.client_month_summaries;
CREATE POLICY "client_month_summaries_ro_delete" ON public.client_month_summaries
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.client_month_summaries FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.client_month_summaries TO service_role;

CREATE TABLE IF NOT EXISTS public.client_month_summary_sends (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id     UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id   UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  month_start DATE        NOT NULL,
  -- Written before the mail goes and settled after it, so a send that dies part way is seen as one that never finished.
  status      TEXT        NOT NULL DEFAULT 'sending',
  page        JSONB       NOT NULL,
  sent_to     TEXT[]      NOT NULL DEFAULT '{}',
  not_reached TEXT[]      NOT NULL DEFAULT '{}',
  on_portal   BOOLEAN     NOT NULL DEFAULT false,
  sent_by     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at TIMESTAMPTZ,

  CONSTRAINT client_month_summary_sends_first_day CHECK (extract(day FROM month_start) = 1),
  CONSTRAINT client_month_summary_sends_status CHECK (status IN ('sending', 'sent', 'failed'))
);
CREATE INDEX IF NOT EXISTS idx_client_month_summary_sends_firm ON public.client_month_summary_sends (firm_id);
CREATE INDEX IF NOT EXISTS idx_client_month_summary_sends_month ON public.client_month_summary_sends (client_id, month_start, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_client_month_summary_sends_one_at_a_time ON public.client_month_summary_sends (client_id, month_start) WHERE status = 'sending';

ALTER TABLE public.client_month_summary_sends ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "client_month_summary_sends_firm_isolation" ON public.client_month_summary_sends;
CREATE POLICY "client_month_summary_sends_firm_isolation" ON public.client_month_summary_sends
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "client_month_summary_sends_assignment_scope" ON public.client_month_summary_sends;
CREATE POLICY "client_month_summary_sends_assignment_scope" ON public.client_month_summary_sends
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "client_month_summary_sends_internal_partner_only" ON public.client_month_summary_sends;
CREATE POLICY "client_month_summary_sends_internal_partner_only" ON public.client_month_summary_sends
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "client_month_summary_sends_ro_insert" ON public.client_month_summary_sends;
CREATE POLICY "client_month_summary_sends_ro_insert" ON public.client_month_summary_sends
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_month_summary_sends_ro_update" ON public.client_month_summary_sends;
CREATE POLICY "client_month_summary_sends_ro_update" ON public.client_month_summary_sends
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_month_summary_sends_ro_delete" ON public.client_month_summary_sends;
CREATE POLICY "client_month_summary_sends_ro_delete" ON public.client_month_summary_sends
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.client_month_summary_sends FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.client_month_summary_sends TO service_role;

ALTER TABLE public.shared_reports DROP CONSTRAINT IF EXISTS shared_reports_report_type_check;
ALTER TABLE public.shared_reports ADD CONSTRAINT shared_reports_report_type_check
  CHECK (report_type = ANY (ARRAY['pl'::text, 'balance_sheet'::text, 'trial_balance'::text, 'gst_summary'::text, 'tds_summary'::text, 'month_summary'::text]));

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.client_month_summaries');
    PERFORM public.guard_member_firm('public.client_month_summaries');
    PERFORM public.guard_client_firm('public.client_month_summary_sends');
    PERFORM public.guard_member_firm('public.client_month_summary_sends');
END $$;

COMMIT;
