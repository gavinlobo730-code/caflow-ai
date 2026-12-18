-- Rollback for 856.
--
-- Dropping the columns loses the assessed amount and the order the CA recorded for a loss, which nothing else holds. So it is
-- refused while any loss carries one; export brought_forward_losses(id, assessed_amount_paise, assessment_order_reference) WHERE
-- assessed_amount_paise IS NOT NULL and clear both columns first. Form 3CD clause 32 then says no assessment is recorded.

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'brought_forward_losses' AND column_name = 'assessed_amount_paise')
     AND EXISTS (SELECT 1 FROM public.brought_forward_losses WHERE assessed_amount_paise IS NOT NULL) THEN
    RAISE EXCEPTION 'An assessed amount is held: export and clear brought_forward_losses.assessed_amount_paise and assessment_order_reference before rolling back 856.';
  END IF;
END
$$;

ALTER TABLE public.brought_forward_losses
  DROP CONSTRAINT IF EXISTS brought_forward_losses_assessment_order_check,
  DROP CONSTRAINT IF EXISTS brought_forward_losses_assessed_amount_check;

ALTER TABLE public.brought_forward_losses
  DROP COLUMN IF EXISTS assessment_order_reference,
  DROP COLUMN IF EXISTS assessed_amount_paise;
