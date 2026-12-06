-- Rollback of migration 807: the rule that a filed return carries its acknowledgement number and filing date is removed. No data
-- is changed by either direction.
ALTER TABLE public.itr_filings DROP CONSTRAINT IF EXISTS itr_filings_filed_has_its_acknowledgement;
