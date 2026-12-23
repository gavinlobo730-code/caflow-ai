-- Rollback of migration 861. It refuses while a row holds what only 861 allows, because the narrower checks could not be put back.
BEGIN;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.bonus_disqualifications WHERE ground = 'conviction_for_sexual_harassment')
     OR EXISTS (SELECT 1 FROM public.payroll_one_time_earnings WHERE kind = 'overtime')
     OR EXISTS (SELECT 1 FROM public.epfo_ecr_filings WHERE declared_kind IS NOT NULL OR status = 'pending') THEN
    RAISE EXCEPTION 'migration 861 is in use: a row holds a ground, a kind of payment or a declared month that the earlier checks refuse';
  END IF;
END $$;

ALTER TABLE public.epfo_ecr_filings DROP CONSTRAINT IF EXISTS epfo_ecr_filings_pending_is_declared;
ALTER TABLE public.epfo_ecr_filings DROP CONSTRAINT IF EXISTS epfo_ecr_filings_declared_kind_check;
ALTER TABLE public.epfo_ecr_filings DROP CONSTRAINT IF EXISTS epfo_ecr_filings_status_check;
ALTER TABLE public.epfo_ecr_filings ADD CONSTRAINT epfo_ecr_filings_status_check CHECK (status IN ('submitted', 'approved'));
ALTER TABLE public.epfo_ecr_filings ALTER COLUMN submitted_on SET NOT NULL;
ALTER TABLE public.epfo_ecr_filings DROP COLUMN IF EXISTS declared_kind;

ALTER TABLE public.payroll_one_time_earnings DROP CONSTRAINT IF EXISTS payroll_one_time_earning_kind_is_known;
ALTER TABLE public.payroll_one_time_earnings ADD CONSTRAINT payroll_one_time_earning_kind_is_known CHECK (
  kind IN ('incentive', 'bonus', 'ex_gratia', 'arrears', 'commission', 'reimbursement', 'other'));

ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_pf_wages_other_reading_check;
ALTER TABLE public.payroll_slips DROP COLUMN IF EXISTS pf_wages_other_reading_paise, DROP COLUMN IF EXISTS pf_wages_employer_pf_counted;
ALTER TABLE public.client_payroll_settings DROP COLUMN IF EXISTS employer_pf_in_half_test;

ALTER TABLE public.bonus_declarations DROP CONSTRAINT IF EXISTS bonus_declarations_governing_law_check;
ALTER TABLE public.bonus_declarations DROP COLUMN IF EXISTS governing_law;
ALTER TABLE public.bonus_disqualifications DROP CONSTRAINT IF EXISTS bonus_disqualifications_ground_check;
ALTER TABLE public.bonus_disqualifications ADD CONSTRAINT bonus_disqualifications_ground_check CHECK (
  ground IN ('fraud', 'riotous_or_violent_behaviour_on_the_premises', 'theft_of_establishment_property',
             'misappropriation_of_establishment_property', 'sabotage_of_establishment_property'));
COMMIT;
