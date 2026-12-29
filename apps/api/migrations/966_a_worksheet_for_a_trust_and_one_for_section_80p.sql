-- Migration 966: a worksheet for a charitable trust's income, one for a co-operative society's section 80P, and the rates a society may choose
-- (ledger POST-C-104).
--
-- WHAT WAS MISSING. The computation refused a trust and a co-operative society by name: neither sections 11 to 13 with 115BBC and 115BBI, nor section 80P with
-- the society's own rates, was worked. A firm with such a client computed the whole return outside the product.
--
-- WHAT THIS DOES. Two closed lists take the values the API now writes, and nothing else changes:
--   * `income_tax_worksheets.worksheet_kind` (migrations 455 and 965) takes trust_income and section_80p. The inputs stay in the same column and the result is
--     worked out on every read.
--   * `tax_computation_snapshots.regime` (migration 427) takes cooperative_society, for one on its ordinary rates, and 115BAD and 115BAE for one that chose
--     twenty-two or fifteen per cent.
--
-- Idempotent. Reversible: 966_..._rollback.sql puts both lists back, and says there what it has to change to do so.

ALTER TABLE public.income_tax_worksheets
    DROP CONSTRAINT IF EXISTS income_tax_worksheets_worksheet_kind_check;
ALTER TABLE public.income_tax_worksheets
    ADD CONSTRAINT income_tax_worksheets_worksheet_kind_check
    CHECK (worksheet_kind IN ('house_property', 'salary', 'foreign_tax_credit', 'foreign_assets', 'trust_income', 'section_80p'));

COMMENT ON COLUMN public.income_tax_worksheets.worksheet_kind IS
    'Which worksheet the inputs belong to: house_property, salary, foreign_tax_credit (Schedules FSI and TR), foreign_assets (Schedule FA), trust_income '
    '(sections 11 to 13) or section_80p. Closed: the API dispatches on it (migrations 455, 965 and 966).';

ALTER TABLE public.tax_computation_snapshots
    DROP CONSTRAINT IF EXISTS tax_computation_snapshots_regime_check;
ALTER TABLE public.tax_computation_snapshots
    ADD CONSTRAINT tax_computation_snapshots_regime_check
    CHECK (regime IN ('new', 'old', 'normal', '115BAA', '115BAB', 'firm', 'llp', 'cooperative_society', '115BAD', '115BAE'))
    NOT VALID;
ALTER TABLE public.tax_computation_snapshots
    VALIDATE CONSTRAINT tax_computation_snapshots_regime_check;

COMMENT ON COLUMN public.tax_computation_snapshots.regime IS
    'How the assessee is taxed for this computation: new | old (IT Act s.115BAC: an individual, a HUF, an AOP, a BOI or a trust); normal | 115BAA | 115BAB '
    '(a domestic company); firm | llp (no choice); cooperative_society | 115BAD | 115BAE (a co-operative society). Migrations 427 and 966.';
