-- Rollback of migration 900. The check goes back to migration 030's five words; NOT VALID, so an entry already kept under one of the
-- four stays readable and only a new write of one is refused.
BEGIN;
DO $$
BEGIN
    IF to_regclass('public.capital_gains') IS NULL THEN
        RETURN;
    END IF;
    ALTER TABLE public.capital_gains DROP CONSTRAINT IF EXISTS capital_gains_asset_type_check;
    ALTER TABLE public.capital_gains
        ADD CONSTRAINT capital_gains_asset_type_check
        CHECK (asset_type IN ('equity_shares', 'mutual_funds', 'property', 'bonds', 'other')) NOT VALID;
END $$;
COMMIT;
