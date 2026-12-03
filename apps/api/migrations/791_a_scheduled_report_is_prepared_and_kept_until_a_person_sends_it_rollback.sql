-- Rollback of migration 791. Drops the run table (the record of every prepared, missed and sent scheduled report is lost; the files
-- in Storage are not removed by this and are orphaned), the counting_since column and its trigger, and the (id, firm_id) key, and puts
-- back migration 031's five-name CHECK. That CHECK is refused, and says so, while a schedule holds one of the four names 791 added:
-- change or delete those schedules first.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DROP TABLE IF EXISTS public.scheduled_report_runs;

DROP TRIGGER IF EXISTS scheduled_reports_counting_since ON public.scheduled_reports;
DROP FUNCTION IF EXISTS public.scheduled_report_counts_from_now();
ALTER TABLE public.scheduled_reports DROP COLUMN IF EXISTS counting_since;
ALTER TABLE public.scheduled_reports DROP CONSTRAINT IF EXISTS scheduled_reports_id_firm;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.scheduled_reports
                WHERE report_type NOT IN ('pl', 'balance_sheet', 'gst_summary', 'tds_summary', 'payroll_summary')) THEN
        RAISE EXCEPTION 'rollback of 791: a schedule holds a report name migration 031 did not allow; change or delete it first';
    END IF;
END $$;

ALTER TABLE public.scheduled_reports DROP CONSTRAINT IF EXISTS scheduled_reports_report_type_check;
ALTER TABLE public.scheduled_reports ADD CONSTRAINT scheduled_reports_report_type_check
  CHECK (report_type IN ('pl', 'balance_sheet', 'gst_summary', 'tds_summary', 'payroll_summary'));

COMMIT;
