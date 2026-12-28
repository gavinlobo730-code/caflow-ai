-- Migration 965: a worksheet for the credit for tax paid abroad, and one for the foreign assets a return lists (ledger POST-C-103).
--
-- WHAT WAS MISSING. A resident who paid tax in another country is allowed a credit for it (sections 90, 90A and 91 with rule 128; sections 159 and 160 of the
-- 2025 Act with rule 76), and one who holds anything abroad has to list it in Schedule FA. The computation had nowhere to take the credit, so it overstated what
-- was left to pay by the whole of it, and neither Schedule FSI, Schedule TR nor Schedule FA was worked or kept.
--
-- WHAT THIS DOES. `income_tax_worksheets.worksheet_kind` is a closed list the API dispatches on (migration 455). Two kinds join it. Nothing else changes: the
-- inputs are kept in the same column, the result is worked out on every read, and the table stays written by the API alone.
--
-- Idempotent. Reversible: 965_..._rollback.sql puts the list back, and has to delete what was typed into the two new worksheets to do so.

ALTER TABLE public.income_tax_worksheets
    DROP CONSTRAINT IF EXISTS income_tax_worksheets_worksheet_kind_check;
ALTER TABLE public.income_tax_worksheets
    ADD CONSTRAINT income_tax_worksheets_worksheet_kind_check
    CHECK (worksheet_kind IN ('house_property', 'salary', 'foreign_tax_credit', 'foreign_assets'));

COMMENT ON COLUMN public.income_tax_worksheets.worksheet_kind IS
    'Which worksheet the inputs belong to: house_property, salary, foreign_tax_credit (Schedules FSI and TR) or foreign_assets (Schedule FA). Closed: the API '
    'dispatches on it (migrations 455 and 965).';
