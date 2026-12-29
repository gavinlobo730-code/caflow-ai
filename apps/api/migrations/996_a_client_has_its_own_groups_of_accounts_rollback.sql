-- Rollback of migration 996. The groups go; no account and no entry is touched.
BEGIN;
DROP TABLE IF EXISTS public.chart_group_accounts;
DROP TABLE IF EXISTS public.chart_groups;
COMMIT;
