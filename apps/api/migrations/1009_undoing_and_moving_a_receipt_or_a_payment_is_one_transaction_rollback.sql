-- Rollback of migration 1009: the two functions and their helper go. What they recorded stays: a reversal, its rows of exchange difference and the allocations are ordinary rows.
-- It stops where a receipt or a payment was put against one document on two days: the rule it restores holds one row for the two, and joining them would lose one of the days.

BEGIN;

DROP FUNCTION IF EXISTS public.reallocate_settlement_atomic(jsonb, jsonb);
DROP FUNCTION IF EXISTS public.reverse_settlement_atomic(jsonb, jsonb, jsonb, jsonb);
DROP FUNCTION IF EXISTS public.settlement_status_of(boolean, bigint, bigint, bigint, text);

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.receipt_allocations WHERE applied_on IS NULL GROUP BY receipt_id, sales_invoice_id HAVING count(*) > 1)
     OR EXISTS (SELECT 1 FROM public.purchase_payment_allocations WHERE applied_on IS NULL GROUP BY purchase_payment_id, purchase_bill_id HAVING count(*) > 1) THEN
    RAISE EXCEPTION 'Rollback of 1009: a receipt or a payment has been put against one document on two days, and the older rule holds one row for the two';
  END IF;
END $$;
DROP INDEX IF EXISTS public.uq_receipt_allocations_with_the_receipt;
CREATE UNIQUE INDEX uq_receipt_allocations_with_the_receipt ON public.receipt_allocations (receipt_id, sales_invoice_id) WHERE applied_on IS NULL;
DROP INDEX IF EXISTS public.uq_purchase_payment_allocations_with_the_payment;
CREATE UNIQUE INDEX uq_purchase_payment_allocations_with_the_payment ON public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id) WHERE applied_on IS NULL;

COMMIT;
