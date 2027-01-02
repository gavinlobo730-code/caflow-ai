-- Migration 1023: a fact nobody stated is not filled in by the database (POST-A-998).
--
-- WHAT WAS WRONG
--
-- A column default answers for the writer who said nothing. A client with a GSTIN and no registration type was stored as 'regular', so nothing could tell a client who
-- files GSTR-1 and GSTR-3B from one nobody had asked about: a composition dealer's calendar carried returns it must not file (CGST s.37(1) and s.39(1) leave a person
-- paying under s.10 out of both), and the sentence the calendar has for an unrecorded type could never be reached. Every additional registration was stored as filing
-- monthly, the ones that file neither return included. A client's profile began at a compliance score of 75, and a practice's at 75, a billing recovery of 85 and
-- "stable" three times over. A fee engagement made from a signed letter was stored as charged every month, which the letter does not say, and the practice's yearly
-- income counted it twelve times. The tax planner's and the tax audit checklist's rows began in financial year 2025-26, whatever the year.
--
-- WHAT THIS DOES
--
-- 1. clients.gst_registration_type, client_gst_registrations.filing_frequency and fee_engagements.billing_cycle take NULL: not recorded, or not a question of that
--    kind of registration.
--    So do three facts of an employee: whether they are in the Pension Scheme, whether the gratuity law reaches their employer, and whether they are a person with
--    disability (the ESI limit of Rs 25,000 in place of Rs 21,000).
-- 2. The defaults below go. Where the column is NOT NULL, a writer that leaves the fact out is now refused; every writer in the API states each of them
--    (tests/production_types.py holds them to it in every test that writes).
--
-- ONE STORED ANSWER IS TAKEN BACK. An unticked "person with a disability" meant "not recorded" and never "is not" (migration 883 and the form said so), and it was stored as
-- false. Those rows take NULL, so a payroll run can ask it of somebody whose ESI wage is between the two limits. In every other column
-- NO ROW IS CHANGED: which of the values already stored were said and which were the default cannot be told from the row. The API that runs while this applies omits
-- `gst_registration_type` where nobody stated one, `filing_frequency` where it was not asked and `billing_cycle` for a signed letter; each is then NULL, which it
-- reads as it read the default.

BEGIN;

ALTER TABLE public.clients ALTER COLUMN gst_registration_type DROP NOT NULL;
ALTER TABLE public.clients ALTER COLUMN gst_registration_type DROP DEFAULT;
ALTER TABLE public.client_gst_registrations ALTER COLUMN filing_frequency DROP NOT NULL;
ALTER TABLE public.client_gst_registrations ALTER COLUMN filing_frequency DROP DEFAULT;
ALTER TABLE public.fee_engagements ALTER COLUMN billing_cycle DROP NOT NULL;
ALTER TABLE public.fee_engagements ALTER COLUMN billing_cycle DROP DEFAULT;

COMMENT ON COLUMN public.clients.gst_registration_type IS
  'What the PRIMARY registration (clients.gstin) is under CGST Act s.25 — the mirror of client_gst_registrations.registration_type for the one registration that lives on this table rather than in that one. Read by domain/gst/registrations.primary_of(). GST-25, migration 420. NULL: not recorded (or no GSTIN); the returns and the calendar say so and never take it for a regular one (migration 1023).';
COMMENT ON COLUMN public.client_gst_registrations.filing_frequency IS
  'monthly or quarterly, for a registration that files GSTR-1 and GSTR-3B (CGST s.39(1), Rule 61A). NULL for one that files neither.';
COMMENT ON COLUMN public.fee_engagements.billing_cycle IS
  'How often the fee is charged. NULL: not recorded, as for an engagement made from a signed letter whose fee carries no period.';

ALTER TABLE public.payroll_employees
  ALTER COLUMN eps_eligible DROP NOT NULL, ALTER COLUMN eps_eligible DROP DEFAULT,
  ALTER COLUMN gratuity_act_covered DROP NOT NULL, ALTER COLUMN gratuity_act_covered DROP DEFAULT,
  ALTER COLUMN person_with_disability DROP NOT NULL;
-- Once, while the column still answers for everybody: a "no" somebody records afterwards is an answer, and a second run leaves it alone.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'payroll_employees' AND column_name = 'person_with_disability' AND column_default IS NOT NULL) THEN
    UPDATE public.payroll_employees SET person_with_disability = NULL WHERE person_with_disability = false;
  END IF;
END $$;
ALTER TABLE public.payroll_employees ALTER COLUMN person_with_disability DROP DEFAULT;
COMMENT ON COLUMN public.payroll_employees.person_with_disability IS
  'POST-B-145: whether this employee is a person with disability (RPwD Act 2016 or the National Trust Act 1999), for whom ESIC''s page gives a wage limit of Rs 25,000 a month. NULL: not recorded (POST-A-998), and a run asks where the month''s ESI wage is between the two limits.';

-- Figures nobody measured.
ALTER TABLE public.client_profiles
  ALTER COLUMN compliance_score DROP DEFAULT, ALTER COLUMN portal_engagement DROP DEFAULT,
  ALTER COLUMN doc_upload_reliability DROP DEFAULT, ALTER COLUMN preferred_contact DROP DEFAULT;
ALTER TABLE public.firm_profiles
  ALTER COLUMN portfolio_compliance_score DROP DEFAULT, ALTER COLUMN billing_recovery_rate DROP DEFAULT,
  ALTER COLUMN avg_revenue_per_client_paise DROP DEFAULT, ALTER COLUMN portfolio_health_trend DROP DEFAULT,
  ALTER COLUMN revenue_growth_trend DROP DEFAULT, ALTER COLUMN team_utilisation_trend DROP DEFAULT;

-- A year, a regime and terms nobody chose.
ALTER TABLE public.tax_audit_checklists ALTER COLUMN financial_year DROP DEFAULT;
ALTER TABLE public.tax_planning_records ALTER COLUMN financial_year DROP DEFAULT, ALTER COLUMN regime DROP DEFAULT;
ALTER TABLE public.clients ALTER COLUMN payment_terms_days DROP DEFAULT;
ALTER TABLE public.fixed_deposits ALTER COLUMN tds_applicable DROP DEFAULT;

-- What a record is, where its own form asks.
ALTER TABLE public.mca_companies ALTER COLUMN company_category DROP DEFAULT;
ALTER TABLE public.mca_directors ALTER COLUMN designation DROP DEFAULT;
ALTER TABLE public.dsc_records ALTER COLUMN dsc_type DROP DEFAULT, ALTER COLUMN purpose DROP DEFAULT;
ALTER TABLE public.self_assessment_challans ALTER COLUMN major_head DROP DEFAULT, ALTER COLUMN minor_head DROP DEFAULT;
ALTER TABLE public.party_refunds ALTER COLUMN payment_mode DROP DEFAULT;

-- The rate and the quantity of a line.
ALTER TABLE public.sales_quotation_lines ALTER COLUMN gst_rate_percent DROP DEFAULT, ALTER COLUMN quantity DROP DEFAULT;
ALTER TABLE public.sales_order_lines ALTER COLUMN gst_rate_percent DROP DEFAULT, ALTER COLUMN quantity DROP DEFAULT;
ALTER TABLE public.purchase_order_lines ALTER COLUMN gst_rate_percent DROP DEFAULT, ALTER COLUMN quantity DROP DEFAULT, ALTER COLUMN itc_eligible DROP DEFAULT;
ALTER TABLE public.recurring_invoice_template_lines ALTER COLUMN gst_rate_bps DROP DEFAULT, ALTER COLUMN quantity DROP DEFAULT;
ALTER TABLE public.delivery_challan_lines ALTER COLUMN quantity DROP DEFAULT;
ALTER TABLE public.goods_receipt_lines ALTER COLUMN quantity DROP DEFAULT;

COMMIT;
