-- Migration 1019: associates, jointly controlled companies, a holding that changed, and the cash flows of a group (POST-A-982).
--
-- WHAT WAS WRONG
--
-- A client's consolidated accounts took its subsidiaries and its branches (migration 1015) and said of the rest that it was not there: an associate (AS 23), a
-- jointly controlled company (AS 27), shares bought or sold while control went on (AS 21, paragraphs 15 and 22) and the consolidated cash flow statement a parent
-- that presents one of its own owes (AS 21, paragraph 6).
--
-- WHAT THIS DOES
--
-- 1. `consolidation_members.kind` takes 'associate' and 'joint_venture'. Either may be left out for the reasons a subsidiary may (AS 23, paragraph 7; AS 27, paragraph 28).
-- 2. `consolidation_members.holding_changes`: the steps a holding was built up or sold down in, each {"changed_on", "bps", "equity", "profit_before"}: shares bought are
--    above nil, and a figure left empty is read from the books where they are kept here. Of a subsidiary or an associate whose books are in rupees.
-- 3. `consolidation_member_years`: `cash_flow`, the cash a company whose books are not kept here had come in and go out, and what was paid or got for one that came into
--    the group or left it in the year (AS 3, paragraphs 37 and 38).
-- 4. `consolidation_adjustments.kind` takes 'cash': an amount that went from one company to another, debited to the line it came in on and credited to the one it went out on.
--
-- `holding_bps` keeps its meaning, what is held on the day control began, and a member with no steps is worked as before. No row is changed.
--
-- WHO MAY TOUCH THE TABLES: as before, the API alone.

BEGIN;

ALTER TABLE public.consolidation_members ADD COLUMN IF NOT EXISTS holding_changes JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.consolidation_member_years ADD COLUMN IF NOT EXISTS cash_flow JSONB;
ALTER TABLE public.consolidation_member_years ADD COLUMN IF NOT EXISTS consideration_paise BIGINT;
ALTER TABLE public.consolidation_member_years ADD COLUMN IF NOT EXISTS consideration_cash_paise BIGINT;

ALTER TABLE public.consolidation_members DROP CONSTRAINT IF EXISTS consolidation_members_kind;
ALTER TABLE public.consolidation_members ADD CONSTRAINT consolidation_members_kind CHECK (kind IN ('subsidiary', 'branch', 'associate', 'joint_venture'));
ALTER TABLE public.consolidation_members DROP CONSTRAINT IF EXISTS consolidation_members_holding;
ALTER TABLE public.consolidation_members ADD CONSTRAINT consolidation_members_holding
  CHECK (holding_bps BETWEEN 1 AND 10000 AND (kind <> 'branch' OR holding_bps = 10000));
ALTER TABLE public.consolidation_members DROP CONSTRAINT IF EXISTS consolidation_members_left_out;
ALTER TABLE public.consolidation_members ADD CONSTRAINT consolidation_members_left_out CHECK ((left_out IS NULL AND left_out_reason IS NULL)
  OR (left_out IS NOT NULL AND left_out_reason IS NOT NULL AND left_out IN ('temporary', 'restricted') AND char_length(btrim(left_out_reason)) > 0
      AND kind <> 'branch'));
ALTER TABLE public.consolidation_members DROP CONSTRAINT IF EXISTS consolidation_members_outside_owners;
ALTER TABLE public.consolidation_members ADD CONSTRAINT consolidation_members_outside_owners CHECK (kind = 'subsidiary' OR NOT minority_bears_losses);
ALTER TABLE public.consolidation_members DROP CONSTRAINT IF EXISTS consolidation_members_holding_changes;
ALTER TABLE public.consolidation_members ADD CONSTRAINT consolidation_members_holding_changes CHECK (jsonb_typeof(holding_changes) = 'array'
  AND (holding_changes = '[]'::jsonb OR (kind IN ('subsidiary', 'associate') AND currency = 'INR')));

ALTER TABLE public.consolidation_member_years DROP CONSTRAINT IF EXISTS consolidation_member_years_cash_flow;
ALTER TABLE public.consolidation_member_years ADD CONSTRAINT consolidation_member_years_cash_flow CHECK (cash_flow IS NULL OR jsonb_typeof(cash_flow) = 'object');
ALTER TABLE public.consolidation_member_years DROP CONSTRAINT IF EXISTS consolidation_member_years_consideration;
ALTER TABLE public.consolidation_member_years ADD CONSTRAINT consolidation_member_years_consideration CHECK (
  (consideration_paise IS NULL AND consideration_cash_paise IS NULL)
  OR (consideration_paise IS NOT NULL AND consideration_cash_paise IS NOT NULL AND consideration_cash_paise BETWEEN 0 AND consideration_paise));

ALTER TABLE public.consolidation_adjustments DROP CONSTRAINT IF EXISTS consolidation_adjustments_kind;
ALTER TABLE public.consolidation_adjustments ADD CONSTRAINT consolidation_adjustments_kind
  CHECK (kind IN ('balance', 'transaction', 'unrealised_profit', 'dividend', 'policy', 'other', 'cash'));

COMMENT ON COLUMN public.consolidation_members.holding_changes IS 'POST-A-982, migration 1019. Shares bought or sold on other days than the one control began, each {changed_on, bps, equity, profit_before}.';
COMMENT ON COLUMN public.consolidation_member_years.cash_flow IS 'POST-A-982, migration 1019. The year''s cash of a company whose books are not kept here, by the lines of the group''s cash flow statement, in its own currency.';
COMMENT ON COLUMN public.consolidation_member_years.consideration_paise IS 'POST-A-982, migration 1019. What was paid for a company that came into the group in the year, or got for one that left it, in rupees; the part in cash is beside it.';
COMMENT ON COLUMN public.consolidation_member_years.absorbed_before_paise IS 'Losses of the outside owners the majority had taken by the end of the year before (AS 21, paragraph 26). Of an associate, losses not taken by then (AS 23, paragraph 18).';

COMMIT;
