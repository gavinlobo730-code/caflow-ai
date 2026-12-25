-- Migration 900: the capital gains register takes a debt mutual fund, an unlisted share, gold and a crypto asset (POST-A-864).
--
-- WHAT WAS WRONG
--   The calculator works out all four and the register's check (migration 030) names none of them, so a CA who recorded one put it
--   under 'other'. The register then taxed a gain on a crypto asset or on a debt fund bought on or after 1 April 2023 at 12.5% after
--   twenty-four months, where IT Act 1961 s.115BBH charges 30% and s.50AA the slab rate however long the asset was held (both read
--   25-12-2026 in the stored Act; s.194(1), serial 4, and s.76 of the Income-tax Act 2025 from tax year 2026-27).
--
-- WHAT THIS DOES
--   Re-creates the check on capital_gains.asset_type with 'debt_mf', 'unlisted', 'vda' and 'gold' added and every word it took
--   before kept: domain.income_tax.capital_gains_engine.REGISTER_ASSET_TYPES exactly, pinned by a test. NOT VALID, because a
--   widening refuses no stored row. No row is read or changed; an entry already kept under 'other' stays as it is, because only the
--   CA knows what it is.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DO $$
BEGIN
    IF to_regclass('public.capital_gains') IS NULL THEN
        RETURN;
    END IF;
    ALTER TABLE public.capital_gains DROP CONSTRAINT IF EXISTS capital_gains_asset_type_check;
    ALTER TABLE public.capital_gains
        ADD CONSTRAINT capital_gains_asset_type_check
        CHECK (asset_type IN ('equity_shares', 'mutual_funds', 'property', 'bonds', 'other',
                              'debt_mf', 'unlisted', 'vda', 'gold')) NOT VALID;
END $$;

COMMIT;
