-- Migration 1022: a customer's payment terms may be "not recorded" (POST-A-998).
--
-- WHAT WAS WRONG
--
-- `customers.credit_days` was NOT NULL DEFAULT 30 (migration 049), so a customer nobody had agreed any terms with owed in thirty days. Every invoice took its due date
-- from it, and the notes to Schedule III (MCA Notification G.S.R. 207(E) of 24-03-2021) age a receivable from the due date of payment, and from the date of the
-- transaction only "where no due date of payment is specified": a made-up date moved the disclosure by a month. A supplier's terms have taken "not recorded" since
-- migration 202.
--
-- WHAT THIS DOES
--
-- The column takes NULL and has no default. NO ROW IS CHANGED: which of the thirties already stored were agreed and which were the default cannot be told from the row,
-- so a person corrects them on the customer. The API that runs while this applies always sends a number, which the column still
-- takes; the one deployed after it sends NULL where nothing was said.

BEGIN;

ALTER TABLE public.customers ALTER COLUMN credit_days DROP NOT NULL;
ALTER TABLE public.customers ALTER COLUMN credit_days DROP DEFAULT;

COMMENT ON COLUMN public.customers.credit_days IS
  'Days this customer has to pay, from the invoice date. NULL: no terms are recorded, and its invoices have no due date unless one is typed. 0: due on receipt.';

COMMIT;
