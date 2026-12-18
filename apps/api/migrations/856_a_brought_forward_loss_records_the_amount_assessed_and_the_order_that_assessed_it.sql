-- Migration 856: a brought-forward loss records the amount assessed and the order that assessed it (POST-A-367 item (1)).
--
-- WHAT THE FORM AND THE GUIDANCE NOTE SAY (read 18-12-2026 IST in the stored texts)
--   * Form 3CD clause 32(a) (Income-tax Rules 1962, as substituted by the IT (Eighth Amdt.) Rules 2021): details of brought forward
--     loss or depreciation allowance, with the columns (4) "Amount as returned", (5) losses or allowances not allowed under section
--     115BAA/115BAC/115BAD/115BAE, (6) the amount as adjusted by withdrawal of additional depreciation on opting for those sections,
--     (7) "Amounts as assessed (give reference to relevant order)" and (8) remarks.
--   * The ICAI Guidance Note on Tax Audit (Revised 2023), para 62.1, has the clause quantify each loss "as per return and assessment
--     orders read with appellate orders" (cited by paragraph, not reproduced).
--   The loss record holds the amount as returned (original_amount_paise) and nothing about an assessment, so column (7) could only
--   be typed into the report by hand every year.
--
-- WHAT THIS DOES
--   Two nullable columns. NULL means no assessment is recorded, which is not the same as an assessment that allowed the whole loss;
--   the report says which. Columns (5) and (6) are not added: the report names them as not held here.

BEGIN;

ALTER TABLE public.brought_forward_losses
  ADD COLUMN IF NOT EXISTS assessed_amount_paise BIGINT,
  ADD COLUMN IF NOT EXISTS assessment_order_reference TEXT;

ALTER TABLE public.brought_forward_losses
  DROP CONSTRAINT IF EXISTS brought_forward_losses_assessed_amount_check;
ALTER TABLE public.brought_forward_losses
  ADD CONSTRAINT brought_forward_losses_assessed_amount_check
  CHECK (assessed_amount_paise IS NULL OR assessed_amount_paise >= 0) NOT VALID;
ALTER TABLE public.brought_forward_losses
  VALIDATE CONSTRAINT brought_forward_losses_assessed_amount_check;

-- An assessed amount is quoted with the order that assessed it (column (7): "give reference to relevant order"), and a reference is
-- not stored without the amount it is the reference for.
ALTER TABLE public.brought_forward_losses
  DROP CONSTRAINT IF EXISTS brought_forward_losses_assessment_order_check;
ALTER TABLE public.brought_forward_losses
  ADD CONSTRAINT brought_forward_losses_assessment_order_check
  CHECK ((assessed_amount_paise IS NULL) = (assessment_order_reference IS NULL)
         AND (assessment_order_reference IS NULL OR length(btrim(assessment_order_reference)) BETWEEN 1 AND 200)) NOT VALID;
ALTER TABLE public.brought_forward_losses
  VALIDATE CONSTRAINT brought_forward_losses_assessment_order_check;

COMMENT ON COLUMN public.brought_forward_losses.assessed_amount_paise IS
  'The loss as assessed, in paise: Form 3CD clause 32(a) column (7). NULL = no assessment recorded (not "allowed in full"). '
  'Migration 856, POST-A-367.';
COMMENT ON COLUMN public.brought_forward_losses.assessment_order_reference IS
  'The order that assessed the loss (its section, number and date, as the CA writes it): column (7) "give reference to relevant '
  'order". Held exactly when assessed_amount_paise is. Migration 856, POST-A-367.';

COMMIT;
