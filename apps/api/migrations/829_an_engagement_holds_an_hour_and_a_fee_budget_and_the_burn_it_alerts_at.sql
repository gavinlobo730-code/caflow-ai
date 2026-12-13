-- POST-B-325 (decided by the owner on 29-11-2026): a fee engagement holds a budget of hours and of fee, and the burn at which the
-- product says so. Three nullable columns on public.fee_engagements; NULL is "no budget", never a zero budget. Each is checked
-- here for the shape it can hold; how much of a budget is used is worked out from the time entries (time_entries.engagement_id)
-- by the API on every read, never stored, so it cannot go stale. One transaction, as every migration is.

ALTER TABLE public.fee_engagements
    ADD COLUMN IF NOT EXISTS budget_minutes integer,
    ADD COLUMN IF NOT EXISTS budget_fee_paise bigint,
    ADD COLUMN IF NOT EXISTS budget_alert_percent smallint;

ALTER TABLE public.fee_engagements DROP CONSTRAINT IF EXISTS fee_engagements_budget_minutes_check;
ALTER TABLE public.fee_engagements
    ADD CONSTRAINT fee_engagements_budget_minutes_check CHECK (budget_minutes IS NULL OR budget_minutes > 0);
ALTER TABLE public.fee_engagements DROP CONSTRAINT IF EXISTS fee_engagements_budget_fee_paise_check;
ALTER TABLE public.fee_engagements
    ADD CONSTRAINT fee_engagements_budget_fee_paise_check CHECK (budget_fee_paise IS NULL OR budget_fee_paise > 0);
ALTER TABLE public.fee_engagements DROP CONSTRAINT IF EXISTS fee_engagements_budget_alert_percent_check;
ALTER TABLE public.fee_engagements
    ADD CONSTRAINT fee_engagements_budget_alert_percent_check
    CHECK (budget_alert_percent IS NULL OR budget_alert_percent BETWEEN 1 AND 100);

COMMENT ON COLUMN public.fee_engagements.budget_minutes IS
    'POST-B-325: the hours budgeted for this engagement, in minutes. NULL is no hour budget. Use is summed from time_entries on read.';
COMMENT ON COLUMN public.fee_engagements.budget_fee_paise IS
    'POST-B-325: the fee budgeted for this engagement, in paise. NULL is no fee budget. Use is the time entries valued at their rate.';
COMMENT ON COLUMN public.fee_engagements.budget_alert_percent IS
    'POST-B-325: the share of a budget, 1 to 100, at which the engagement is shown as nearing it. NULL is no alert.';
