-- Migration 857: a bank line that carries GST records whether its credit is blocked under section 17(5), and, for money received,
-- where the supply went and to whom (POST-A-615).
--
-- WHAT THE LAW AND THE FORM SAY (read 18-12-2026 IST in the stored texts)
--   * CGST Act s.17(5) (docs/compliance/sources/gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt): "input tax credit shall not
--     be available in respect of" the supplies in clauses (a), (aa), (ab), (b)(i), (b)(ii), (b)(iii) and (c) to (i), each with its
--     own exceptions. Migration 382 let a CA say a bank line contains tax at a rate, and the posting then debits the tax to GST Input
--     and the return claims it in Table 4(A)(5); nothing let the CA say the credit is blocked, so blocked credit on an expense paid
--     straight from the bank was claimed and never reversed. Table 4(B)(1) takes reversals "absolute in nature", s.17(5) among them
--     (Notification 14/2022-Central Tax, as the GSTR-3B builder already applies it to a purchase bill's blocked lines).
--   * Form GSTR-3B Table 3.2: "of the supplies shown in 3.1(a)", the inter-State supplies made to unregistered persons,
--     composition taxable persons and UIN holders, by place of supply. A bank receipt carries neither the place of supply nor the
--     recipient's class, so it reached Table 3.1(a) and never 3.2.
--
-- WHAT THIS DOES
--   Three nullable columns on bank_transactions. NULL means nobody said, and changes nothing anyone computes.
--   * gst_credit_blocked_clause: the clause of s.17(5) the CA says blocks the credit, only on money paid out with a GST rate.
--   * gst_place_of_supply: the two-digit state code of the place of supply, only on money received with a GST rate.
--   * gst_recipient_class: unregistered, composition or uin, only on money received with a GST rate.
--   No code reads them until the change that ships after this one.

BEGIN;

ALTER TABLE public.bank_transactions
  ADD COLUMN IF NOT EXISTS gst_credit_blocked_clause TEXT,
  ADD COLUMN IF NOT EXISTS gst_place_of_supply TEXT,
  ADD COLUMN IF NOT EXISTS gst_recipient_class TEXT;

ALTER TABLE public.bank_transactions
  DROP CONSTRAINT IF EXISTS bank_transactions_gst_credit_blocked_clause_check;
ALTER TABLE public.bank_transactions
  ADD CONSTRAINT bank_transactions_gst_credit_blocked_clause_check
  CHECK (gst_credit_blocked_clause IS NULL OR (
    gst_credit_blocked_clause IN ('a', 'aa', 'ab', 'b_i', 'b_ii', 'b_iii', 'c', 'd', 'e', 'f', 'g', 'h', 'i')
    AND coalesce(gst_rate_bps, 0) > 0 AND coalesce(debit_paise, 0) > 0)) NOT VALID;
ALTER TABLE public.bank_transactions
  VALIDATE CONSTRAINT bank_transactions_gst_credit_blocked_clause_check;

ALTER TABLE public.bank_transactions
  DROP CONSTRAINT IF EXISTS bank_transactions_gst_place_of_supply_check;
ALTER TABLE public.bank_transactions
  ADD CONSTRAINT bank_transactions_gst_place_of_supply_check
  CHECK (gst_place_of_supply IS NULL OR (
    gst_place_of_supply ~ '^[0-9]{2}$' AND coalesce(gst_rate_bps, 0) > 0 AND coalesce(credit_paise, 0) > 0)) NOT VALID;
ALTER TABLE public.bank_transactions
  VALIDATE CONSTRAINT bank_transactions_gst_place_of_supply_check;

ALTER TABLE public.bank_transactions
  DROP CONSTRAINT IF EXISTS bank_transactions_gst_recipient_class_check;
ALTER TABLE public.bank_transactions
  ADD CONSTRAINT bank_transactions_gst_recipient_class_check
  CHECK (gst_recipient_class IS NULL OR (
    gst_recipient_class IN ('unregistered', 'composition', 'uin') AND coalesce(gst_rate_bps, 0) > 0
    AND coalesce(credit_paise, 0) > 0)) NOT VALID;
ALTER TABLE public.bank_transactions
  VALIDATE CONSTRAINT bank_transactions_gst_recipient_class_check;

COMMENT ON COLUMN public.bank_transactions.gst_credit_blocked_clause IS
  'The clause of CGST Act s.17(5) the CA says blocks the credit on this payment (a, aa, ab, b_i, b_ii, b_iii, c to i); NULL = nobody '
  'said. Only on money paid out with a GST rate. Migration 857, POST-A-615.';
COMMENT ON COLUMN public.bank_transactions.gst_place_of_supply IS
  'The two-digit state code of the place of supply of a supply received into the bank: GSTR-3B Table 3.2. NULL = nobody said. '
  'Migration 857, POST-A-615.';
COMMENT ON COLUMN public.bank_transactions.gst_recipient_class IS
  'Whom a supply received into the bank was made to, for GSTR-3B Table 3.2: unregistered, composition or uin. NULL = nobody said '
  '(the supply stays in Table 3.1(a) only). Migration 857, POST-A-615.';

COMMIT;
