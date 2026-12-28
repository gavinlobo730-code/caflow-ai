-- Rollback of 953. The heads a CA chose are lost: take a copy of (id, itr_head) first if any are recorded.
BEGIN;
ALTER TABLE public.chart_of_accounts DROP CONSTRAINT IF EXISTS chart_of_accounts_itr_head_is_a_key;
ALTER TABLE public.chart_of_accounts DROP COLUMN IF EXISTS itr_head;
COMMIT;
