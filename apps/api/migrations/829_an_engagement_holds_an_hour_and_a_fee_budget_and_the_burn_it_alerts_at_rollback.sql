-- Rollback of migration 829: the three budget columns and their checks go; nothing else read them.
ALTER TABLE public.fee_engagements DROP CONSTRAINT IF EXISTS fee_engagements_budget_alert_percent_check;
ALTER TABLE public.fee_engagements DROP CONSTRAINT IF EXISTS fee_engagements_budget_fee_paise_check;
ALTER TABLE public.fee_engagements DROP CONSTRAINT IF EXISTS fee_engagements_budget_minutes_check;
ALTER TABLE public.fee_engagements
    DROP COLUMN IF EXISTS budget_alert_percent,
    DROP COLUMN IF EXISTS budget_fee_paise,
    DROP COLUMN IF EXISTS budget_minutes;
