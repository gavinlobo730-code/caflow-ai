-- Rollback of migration 871. WHAT IS LOST: every recorded year of a client's regime option with its Form 10-IEA acknowledgement, and every
-- earlier s.43B(h) disallowance stated on a carried-over bill. Nothing else holds them.
-- It REFUSES while a loss of either new type is on record: those rows have no last year, and the old table cannot hold one without it. Take
-- them off (or record them elsewhere) first. `max_carry_forward_years` is not put back: nothing read it and no row held it. The API must be rolled back before this: it reads all three.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.brought_forward_losses WHERE loss_type IN ('unabsorbed_depreciation', 'specified_business')) THEN
        RAISE EXCEPTION 'brought_forward_losses holds unabsorbed depreciation or a specified business loss, which the earlier table cannot hold. Remove those rows first.';
    END IF;
END $$;
DROP TABLE IF EXISTS public.regime_elections;
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_an_earlier_43b_h_disallowance_is_whole;
ALTER TABLE public.purchase_bills DROP COLUMN IF EXISTS disallowed_43b_h_paise;
ALTER TABLE public.brought_forward_losses DROP CONSTRAINT IF EXISTS brought_forward_losses_a_last_year_unless_there_is_none;
ALTER TABLE public.brought_forward_losses ALTER COLUMN expiry_assessment_year SET NOT NULL;
ALTER TABLE public.brought_forward_losses DROP CONSTRAINT IF EXISTS brought_forward_losses_loss_type_check;
ALTER TABLE public.brought_forward_losses ADD CONSTRAINT brought_forward_losses_loss_type_check CHECK (loss_type IN (
    'business', 'speculation', 'capital_short_term', 'capital_long_term', 'house_property', 'other'));
COMMIT;
