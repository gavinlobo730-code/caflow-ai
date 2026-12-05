-- Rollback of migration 806: gives `authenticated` back SELECT, INSERT, UPDATE and DELETE on the five tables, which is what a
-- database built from the migrations held before 806.
-- THIS RE-OPENS THE HOLE: a member with their own sign-in can again read and write, over PostgREST and not through the API,
-- whatever the row policies let them of the firm's report schedules (their recipients included), tax-audit rows, loans,
-- deposits and tax plans. No code depends on the revoke being there: the API reads and writes the five on its service client.
-- It does NOT restore TRUNCATE, which no migration granted (it came from the hosting platform's defaults), nor anything for
-- `anon`, which held nothing on them.

BEGIN;

GRANT SELECT, INSERT, UPDATE, DELETE ON public.scheduled_reports, public.tax_audits, public.loans, public.fixed_deposits,
    public.tax_planning_records TO authenticated;

COMMIT;
