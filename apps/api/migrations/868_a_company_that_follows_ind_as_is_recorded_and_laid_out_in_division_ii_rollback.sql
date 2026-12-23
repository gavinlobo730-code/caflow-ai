-- Rollback of migration 868. WHAT IS LOST: every client's stated framework and first Ind AS year, and every account's chosen Division II line.
-- Nothing else holds them, so copy them out first if any has been recorded. The API must be rolled back first: it reads the three columns.
BEGIN;
ALTER TABLE public.chart_of_accounts DROP CONSTRAINT IF EXISTS chart_of_accounts_ind_as_line_is_known;
ALTER TABLE public.chart_of_accounts DROP COLUMN IF EXISTS ind_as_line;
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_ind_as_year_goes_with_ind_as;
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_accounting_framework_is_known;
ALTER TABLE public.clients DROP COLUMN IF EXISTS ind_as_from_fy;
ALTER TABLE public.clients DROP COLUMN IF EXISTS accounting_framework;
COMMIT;
