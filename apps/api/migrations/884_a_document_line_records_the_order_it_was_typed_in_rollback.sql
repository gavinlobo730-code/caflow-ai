-- Rollback for migration 884. The numbers already on the lines of the four older tables stay: they say the order the lines are in, and every
-- reader that sorts on the column reads them as before. The two tables that had no column lose it.

BEGIN;

ALTER TABLE public.client_sales_invoice_lines ALTER COLUMN sort_order SET DEFAULT 0;
ALTER TABLE public.purchase_bill_lines        ALTER COLUMN sort_order SET DEFAULT 0;
ALTER TABLE public.credit_note_lines          ALTER COLUMN sort_order SET DEFAULT 0;
ALTER TABLE public.sales_debit_note_lines     ALTER COLUMN sort_order SET DEFAULT 0;
ALTER TABLE public.debit_note_lines           DROP COLUMN IF EXISTS sort_order;
ALTER TABLE public.purchase_credit_note_lines DROP COLUMN IF EXISTS sort_order;
DROP SEQUENCE IF EXISTS public.document_line_order_seq;

COMMIT;
