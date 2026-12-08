-- Rollback of migration 819: the firm-wide keys come back and the per-view rules go.
-- WHAT IT CANNOT UNDO: if two clients have since been given accounts with the same code or name, re-adding a firm-wide key fails
-- and this rollback stops with the clash named; rename one of the two accounts first.
SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.chart_of_accounts ADD CONSTRAINT chart_of_accounts_firm_code_unique UNIQUE (firm_id, account_code);
ALTER TABLE public.chart_of_accounts ADD CONSTRAINT chart_of_accounts_firm_name_unique UNIQUE (firm_id, account_name);

DROP TRIGGER IF EXISTS chart_of_accounts_own_and_shared_do_not_clash ON public.chart_of_accounts;
DROP FUNCTION IF EXISTS public.chart_of_accounts_own_and_shared_do_not_clash();
DROP INDEX IF EXISTS public.chart_of_accounts_client_name_unique;
DROP INDEX IF EXISTS public.chart_of_accounts_shared_code_unique;
DROP INDEX IF EXISTS public.chart_of_accounts_shared_name_unique;
