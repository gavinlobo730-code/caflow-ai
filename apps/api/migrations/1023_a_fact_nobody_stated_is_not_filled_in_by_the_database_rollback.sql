-- Rollback of migration 1023. A client, a registration, a fee engagement and an employee with no answer take the value the column used to give them, because those columns take no NULL again. The figures
-- nobody measured stay as they are: only the defaults return.
BEGIN;

UPDATE public.clients SET gst_registration_type = 'regular' WHERE gst_registration_type IS NULL;
ALTER TABLE public.clients ALTER COLUMN gst_registration_type SET DEFAULT 'regular';
ALTER TABLE public.clients ALTER COLUMN gst_registration_type SET NOT NULL;
UPDATE public.client_gst_registrations SET filing_frequency = 'monthly' WHERE filing_frequency IS NULL;
ALTER TABLE public.client_gst_registrations ALTER COLUMN filing_frequency SET DEFAULT 'monthly';
ALTER TABLE public.client_gst_registrations ALTER COLUMN filing_frequency SET NOT NULL;
UPDATE public.fee_engagements SET billing_cycle = 'Monthly' WHERE billing_cycle IS NULL;
ALTER TABLE public.fee_engagements ALTER COLUMN billing_cycle SET DEFAULT 'Monthly';
ALTER TABLE public.fee_engagements ALTER COLUMN billing_cycle SET NOT NULL;
UPDATE public.payroll_employees SET eps_eligible = true WHERE eps_eligible IS NULL;
UPDATE public.payroll_employees SET gratuity_act_covered = true WHERE gratuity_act_covered IS NULL;
UPDATE public.payroll_employees SET person_with_disability = false WHERE person_with_disability IS NULL;
ALTER TABLE public.payroll_employees
  ALTER COLUMN eps_eligible SET DEFAULT true, ALTER COLUMN eps_eligible SET NOT NULL,
  ALTER COLUMN gratuity_act_covered SET DEFAULT true, ALTER COLUMN gratuity_act_covered SET NOT NULL,
  ALTER COLUMN person_with_disability SET DEFAULT false, ALTER COLUMN person_with_disability SET NOT NULL;
COMMENT ON COLUMN public.payroll_employees.person_with_disability IS
  'POST-B-145: the CA has recorded that this employee is a person with disability (RPwD Act 2016 or the National Trust Act 1999), so the ESI wage limit asked of them is Rs 25,000 a month. FALSE: not recorded, never "is not".';
COMMENT ON COLUMN public.clients.gst_registration_type IS
  'What the PRIMARY registration (clients.gstin) is under CGST Act s.25 — the mirror of client_gst_registrations.registration_type for the one registration that lives on this table rather than in that one. Read by domain/gst/registrations.primary_of(). GST-25, migration 420.';
COMMENT ON COLUMN public.client_gst_registrations.filing_frequency IS NULL;
COMMENT ON COLUMN public.fee_engagements.billing_cycle IS NULL;

ALTER TABLE public.client_profiles
  ALTER COLUMN compliance_score SET DEFAULT 75, ALTER COLUMN portal_engagement SET DEFAULT 0,
  ALTER COLUMN doc_upload_reliability SET DEFAULT 0, ALTER COLUMN preferred_contact SET DEFAULT 'email';
ALTER TABLE public.firm_profiles
  ALTER COLUMN portfolio_compliance_score SET DEFAULT 75, ALTER COLUMN billing_recovery_rate SET DEFAULT 85,
  ALTER COLUMN avg_revenue_per_client_paise SET DEFAULT 0, ALTER COLUMN portfolio_health_trend SET DEFAULT 'stable',
  ALTER COLUMN revenue_growth_trend SET DEFAULT 'stable', ALTER COLUMN team_utilisation_trend SET DEFAULT 'stable';

ALTER TABLE public.tax_audit_checklists ALTER COLUMN financial_year SET DEFAULT '2025-26';
ALTER TABLE public.tax_planning_records ALTER COLUMN financial_year SET DEFAULT '2025-26', ALTER COLUMN regime SET DEFAULT 'new';
ALTER TABLE public.clients ALTER COLUMN payment_terms_days SET DEFAULT 30;
ALTER TABLE public.fixed_deposits ALTER COLUMN tds_applicable SET DEFAULT true;

ALTER TABLE public.mca_companies ALTER COLUMN company_category SET DEFAULT 'Private Limited';
ALTER TABLE public.mca_directors ALTER COLUMN designation SET DEFAULT 'Director';
ALTER TABLE public.dsc_records ALTER COLUMN dsc_type SET DEFAULT 'Class 3', ALTER COLUMN purpose SET DEFAULT 'Income Tax';
ALTER TABLE public.self_assessment_challans ALTER COLUMN major_head SET DEFAULT '0021', ALTER COLUMN minor_head SET DEFAULT '300';
ALTER TABLE public.party_refunds ALTER COLUMN payment_mode SET DEFAULT 'bank';

ALTER TABLE public.sales_quotation_lines ALTER COLUMN gst_rate_percent SET DEFAULT 18, ALTER COLUMN quantity SET DEFAULT 1;
ALTER TABLE public.sales_order_lines ALTER COLUMN gst_rate_percent SET DEFAULT 18, ALTER COLUMN quantity SET DEFAULT 1;
ALTER TABLE public.purchase_order_lines ALTER COLUMN gst_rate_percent SET DEFAULT 18, ALTER COLUMN quantity SET DEFAULT 1, ALTER COLUMN itc_eligible SET DEFAULT true;
ALTER TABLE public.recurring_invoice_template_lines ALTER COLUMN gst_rate_bps SET DEFAULT 1800, ALTER COLUMN quantity SET DEFAULT 1;
ALTER TABLE public.delivery_challan_lines ALTER COLUMN quantity SET DEFAULT 1;
ALTER TABLE public.goods_receipt_lines ALTER COLUMN quantity SET DEFAULT 1;

COMMIT;
