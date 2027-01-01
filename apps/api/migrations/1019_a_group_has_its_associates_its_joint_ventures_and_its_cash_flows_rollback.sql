-- Rollback of migration 1019. It is refused while anything only 1019 allows is recorded, so nothing stated is thrown away.

BEGIN;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.consolidation_members WHERE kind IN ('associate', 'joint_venture') OR holding_changes <> '[]'::jsonb)
     OR EXISTS (SELECT 1 FROM public.consolidation_member_years WHERE cash_flow IS NOT NULL OR consideration_paise IS NOT NULL)
     OR EXISTS (SELECT 1 FROM public.consolidation_adjustments WHERE kind = 'cash') THEN
    RAISE EXCEPTION 'An associate, a joint venture, a change in a holding or a cash flow is recorded, and migration 1015 has no place for it.';
  END IF;
END $$;

ALTER TABLE public.consolidation_adjustments DROP CONSTRAINT IF EXISTS consolidation_adjustments_kind;
ALTER TABLE public.consolidation_adjustments ADD CONSTRAINT consolidation_adjustments_kind
  CHECK (kind IN ('balance', 'transaction', 'unrealised_profit', 'dividend', 'policy', 'other'));
ALTER TABLE public.consolidation_member_years DROP CONSTRAINT IF EXISTS consolidation_member_years_consideration;
ALTER TABLE public.consolidation_member_years DROP CONSTRAINT IF EXISTS consolidation_member_years_cash_flow;
ALTER TABLE public.consolidation_member_years DROP COLUMN IF EXISTS consideration_cash_paise;
ALTER TABLE public.consolidation_member_years DROP COLUMN IF EXISTS consideration_paise;
ALTER TABLE public.consolidation_member_years DROP COLUMN IF EXISTS cash_flow;
COMMENT ON COLUMN public.consolidation_member_years.absorbed_before_paise IS NULL;
ALTER TABLE public.consolidation_members DROP CONSTRAINT IF EXISTS consolidation_members_holding_changes;
ALTER TABLE public.consolidation_members DROP CONSTRAINT IF EXISTS consolidation_members_outside_owners;
ALTER TABLE public.consolidation_members DROP COLUMN IF EXISTS holding_changes;
ALTER TABLE public.consolidation_members DROP CONSTRAINT IF EXISTS consolidation_members_left_out;
ALTER TABLE public.consolidation_members ADD CONSTRAINT consolidation_members_left_out CHECK ((left_out IS NULL AND left_out_reason IS NULL)
  OR (left_out IS NOT NULL AND left_out_reason IS NOT NULL AND left_out IN ('temporary', 'restricted') AND char_length(btrim(left_out_reason)) > 0
      AND kind = 'subsidiary'));
ALTER TABLE public.consolidation_members DROP CONSTRAINT IF EXISTS consolidation_members_holding;
ALTER TABLE public.consolidation_members ADD CONSTRAINT consolidation_members_holding
  CHECK (holding_bps BETWEEN 1 AND 10000 AND (kind = 'subsidiary' OR holding_bps = 10000));
ALTER TABLE public.consolidation_members DROP CONSTRAINT IF EXISTS consolidation_members_kind;
ALTER TABLE public.consolidation_members ADD CONSTRAINT consolidation_members_kind CHECK (kind IN ('subsidiary', 'branch'));

COMMIT;
