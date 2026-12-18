-- Migration 851: the capital gains register records whether a bond is a notified zero coupon bond (POST-A-741).
--
-- WHAT WAS WRONG
--   The engine and the calculator take the fact (IT Act 1961 s.2(48): a bond issued on or after 1-6-2005 by the bodies it names,
--   with nothing received before maturity, and notified by the Central Government; read 18-12-2026), the proviso to s.2(42A) gives it a twelve-month holding period, listed or not, and the proviso to s.112(1) caps the
--   tax on such a bond transferred before 23-07-2024 at 10% without indexation), but the register had no column for it. So a
--   register entry named the question as a gap, and the create door refused the field in words rather than compute with it once
--   and lose it on every later read.
--
-- WHAT THIS DOES
--   Adds a nullable BOOLEAN beside is_listed_security (migration 402), with the same three states: TRUE notified, FALSE not, NULL
--   not recorded (the engine then names the gap, as now). No default and no backfill: nothing recorded before this knew the fact,
--   so every existing row stays NOT RECORDED. RLS, grants and policies are unchanged.

BEGIN;

ALTER TABLE public.capital_gains
  ADD COLUMN IF NOT EXISTS is_zero_coupon_bond BOOLEAN;

COMMENT ON COLUMN public.capital_gains.is_zero_coupon_bond IS
  'Whether the transferred bond is a zero coupon bond as IT Act s.2(48) defines it (issued by the bodies it names, nothing '
  'received before maturity, notified by the Central Government). TRUE gives it the twelve-month holding '
  'period of the proviso to s.2(42A), listed or not, and the 10% cap of the proviso to s.112(1) for a transfer before '
  '23-07-2024. NULL means NOT RECORDED: domain/income_tax/capital_gains_engine.py names the question rather than guessing.';

COMMIT;
