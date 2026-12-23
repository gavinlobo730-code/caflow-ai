-- Migration 861: payroll records what the employer decides under the Labour Codes, and a wage month run elsewhere (POST-A-666,
-- POST-A-768, POST-B-165).
--
-- WHAT WAS WRONG, FROM THE STORED TEXTS (docs/compliance/sources/labour-codes/)
--   1. BONUS. The Code on Wages, 2019 s.29(d) adds a fourth ground of disqualification to the 1965 Act's: dismissal for "conviction
--      for sexual harassment". The ground is a CHECK, so it could not be recorded. And the Code took the 1965 Act's place on
--      21-11-2025, inside the accounting year 2025-26: s.2(a) makes the accounting year the year from 1 April and nothing held says
--      whether the Act or the Code governs that year's bonus, so which one the employer follows is theirs to record.
--   2. THE ONE-HALF TEST. The first proviso to s.2(88) of the Code on Social Security (s.2(y) of the Code on Wages) speaks of
--      "payments made by the employer to the employee"; an employer's provident-fund contribution is paid to the fund. The Ministry's
--      Additional FAQs of 16-03-2026 (question 1) count it. Two readings, two wages, and the employer decides which to follow.
--      Overtime (sub-clause (h)) counts toward the one-half and had no kind of its own to be entered as.
--   3. MONTHS RUN ELSEWHERE. EPFO files wage months in order (FAQs of 08-10-2025, question 25), and a month run on paper or with an
--      earlier provider was invisible here. A month with no employees has no return at all: its administrative charge goes through
--      "Direct Challan Entry" (question 21).
--
-- WHAT THIS DOES
--   1. `bonus_disqualifications.ground` takes 'conviction_for_sexual_harassment', for a dismissal from 21-11-2025 only.
--      `bonus_declarations.governing_law` holds the employer's answer for 2025-26 and no other year; NULL is not recorded.
--   2. `client_payroll_settings.employer_pf_in_half_test`: NULL not recorded, false left out, true counted. On a payslip,
--      `pf_wages_employer_pf_counted` is the reading its wage was worked on and `pf_wages_other_reading_paise` the wage on the other,
--      NULL where the two cannot differ. `payroll_one_time_earnings.kind` takes 'overtime'.
--   3. `epfo_ecr_filings.declared_kind`: 'run_elsewhere' or 'no_employees', a month the CA declares. It carries no run and no
--      members, and its new status 'pending' (not filed yet) is the one state with no submission date.
--   Nothing stored changes, and every column is NULL until somebody answers.

BEGIN;

ALTER TABLE public.bonus_disqualifications DROP CONSTRAINT IF EXISTS bonus_disqualifications_ground_check;
ALTER TABLE public.bonus_disqualifications ADD CONSTRAINT bonus_disqualifications_ground_check CHECK (
  ground IN ('fraud', 'riotous_or_violent_behaviour_on_the_premises', 'theft_of_establishment_property',
             'misappropriation_of_establishment_property', 'sabotage_of_establishment_property')
  OR (ground = 'conviction_for_sexual_harassment' AND dismissed_on >= DATE '2025-11-21'));

ALTER TABLE public.bonus_declarations ADD COLUMN IF NOT EXISTS governing_law TEXT;
ALTER TABLE public.bonus_declarations DROP CONSTRAINT IF EXISTS bonus_declarations_governing_law_check;
ALTER TABLE public.bonus_declarations ADD CONSTRAINT bonus_declarations_governing_law_check CHECK (
  governing_law IS NULL OR (governing_law IN ('payment_of_bonus_act_1965', 'code_on_wages_2019') AND accounting_year = '2025-26'));

ALTER TABLE public.client_payroll_settings ADD COLUMN IF NOT EXISTS employer_pf_in_half_test BOOLEAN;

ALTER TABLE public.payroll_slips
  ADD COLUMN IF NOT EXISTS pf_wages_employer_pf_counted BOOLEAN,
  ADD COLUMN IF NOT EXISTS pf_wages_other_reading_paise BIGINT;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_pf_wages_other_reading_check;
ALTER TABLE public.payroll_slips ADD CONSTRAINT payroll_slips_pf_wages_other_reading_check CHECK (
  pf_wages_other_reading_paise IS NULL OR (pf_wages_other_reading_paise >= 0 AND pf_wages_employer_pf_counted IS NOT NULL)) NOT VALID;
ALTER TABLE public.payroll_slips VALIDATE CONSTRAINT payroll_slips_pf_wages_other_reading_check;

ALTER TABLE public.payroll_one_time_earnings DROP CONSTRAINT IF EXISTS payroll_one_time_earning_kind_is_known;
ALTER TABLE public.payroll_one_time_earnings ADD CONSTRAINT payroll_one_time_earning_kind_is_known CHECK (
  kind IN ('incentive', 'bonus', 'ex_gratia', 'arrears', 'commission', 'reimbursement', 'overtime', 'other'));

ALTER TABLE public.epfo_ecr_filings ADD COLUMN IF NOT EXISTS declared_kind TEXT;
ALTER TABLE public.epfo_ecr_filings ALTER COLUMN submitted_on DROP NOT NULL;
ALTER TABLE public.epfo_ecr_filings DROP CONSTRAINT IF EXISTS epfo_ecr_filings_status_check;
ALTER TABLE public.epfo_ecr_filings ADD CONSTRAINT epfo_ecr_filings_status_check CHECK (status IN ('submitted', 'approved', 'pending'));
ALTER TABLE public.epfo_ecr_filings DROP CONSTRAINT IF EXISTS epfo_ecr_filings_declared_kind_check;
ALTER TABLE public.epfo_ecr_filings ADD CONSTRAINT epfo_ecr_filings_declared_kind_check CHECK (
  declared_kind IS NULL OR (declared_kind IN ('run_elsewhere', 'no_employees') AND return_type = 'regular'
                            AND run_id IS NULL AND members = '[]'::jsonb AND status IN ('approved', 'pending')));
ALTER TABLE public.epfo_ecr_filings DROP CONSTRAINT IF EXISTS epfo_ecr_filings_pending_is_declared;
ALTER TABLE public.epfo_ecr_filings ADD CONSTRAINT epfo_ecr_filings_pending_is_declared CHECK (
  CASE WHEN status = 'pending' THEN declared_kind IS NOT NULL AND submitted_on IS NULL AND approved_on IS NULL
       ELSE submitted_on IS NOT NULL END);

COMMENT ON COLUMN public.bonus_declarations.governing_law IS
  'Which law the employer follows for the bonus of accounting year 2025-26, inside which the Code on Wages took the 1965 Act''s place '
  '(21-11-2025). NULL = not recorded, and the register shows both. Migration 861, POST-A-666.';
COMMENT ON COLUMN public.client_payroll_settings.employer_pf_in_half_test IS
  'Whether the employer''s own provident-fund contribution counts toward the one-half in the wage definition: false on the Code''s '
  'text, true on the Ministry''s FAQ of 16-03-2026. NULL = not recorded (left out, and named). Migration 861, POST-A-768.';
COMMENT ON COLUMN public.payroll_slips.pf_wages_other_reading_paise IS
  'The month''s wage had the employer''s provident-fund contribution been treated the other way in the one-half test. NULL where the two '
  'readings cannot differ. Migration 861, POST-A-768.';
COMMENT ON COLUMN public.epfo_ecr_filings.declared_kind IS
  'A wage month declared by the CA and not run here: run_elsewhere (on paper, or with another provider) or no_employees (its charge '
  'goes through Direct Challan Entry). NULL = a return prepared here. Migration 861, POST-B-165.';

COMMIT;
