-- Rolls back migration 990. Refuses while a month's page was sent or is on a client's portal: what a client was told is kept nowhere else.
BEGIN;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public.client_month_summary_sends) OR EXISTS (SELECT 1 FROM public.client_month_summaries)
     OR EXISTS (SELECT 1 FROM public.shared_reports WHERE report_type = 'month_summary') THEN
    RAISE EXCEPTION 'migration 990 is not rolled back: a client''s monthly page is recorded';
  END IF;
EXCEPTION WHEN undefined_table THEN NULL;
END $$;
DROP TABLE IF EXISTS public.client_month_summary_sends;
DROP TABLE IF EXISTS public.client_month_summaries;
ALTER TABLE public.shared_reports DROP CONSTRAINT IF EXISTS shared_reports_report_type_check;
ALTER TABLE public.shared_reports ADD CONSTRAINT shared_reports_report_type_check
  CHECK (report_type = ANY (ARRAY['pl'::text, 'balance_sheet'::text, 'trial_balance'::text, 'gst_summary'::text, 'tds_summary'::text]));
COMMIT;
