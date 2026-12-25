-- Migration 908: a bank line, and a part of one split across ledgers, can name clause (fa) of section 17(5) as what blocks its credit
-- (POST-A-886).
--
-- WHY. Section 139 of the Finance Act 2023 inserted clause (fa) in CGST Act section 17(5): "goods or services or both received by a taxable
-- person, which are used or intended to be used for activities relating to his obligations under corporate social responsibility referred to
-- in section 135 of the Companies Act, 2013". Notification 28/2023-Central Tax brought it into force on 1-10-2023 (both stored under
-- docs/compliance/sources/). The two lists below were written from a consolidation that stops at 2022, so a CA could not record it on a
-- payment straight from the bank and the credit was claimed.
--
-- WHAT. 'fa' joins the clauses both CHECKs allow. Every other clause and every other condition is as migrations 857 and 875 wrote it. That
-- the payment is dated on or after 1-10-2023 is asked by the API, which knows why it is asking. No code sends 'fa' until the change that
-- ships after this one.

ALTER TABLE public.bank_transactions DROP CONSTRAINT IF EXISTS bank_transactions_gst_credit_blocked_clause_check;
ALTER TABLE public.bank_transactions ADD CONSTRAINT bank_transactions_gst_credit_blocked_clause_check
  CHECK (gst_credit_blocked_clause IS NULL OR (
    gst_credit_blocked_clause IN ('a', 'aa', 'ab', 'b_i', 'b_ii', 'b_iii', 'c', 'd', 'e', 'f', 'fa', 'g', 'h', 'i')
    AND coalesce(gst_rate_bps, 0) > 0 AND coalesce(debit_paise, 0) > 0)) NOT VALID;
ALTER TABLE public.bank_transactions VALIDATE CONSTRAINT bank_transactions_gst_credit_blocked_clause_check;

ALTER TABLE public.bank_transaction_splits DROP CONSTRAINT IF EXISTS bank_transaction_splits_gst_credit_blocked_clause_check;
ALTER TABLE public.bank_transaction_splits ADD CONSTRAINT bank_transaction_splits_gst_credit_blocked_clause_check
  CHECK (gst_credit_blocked_clause IS NULL OR (
    gst_credit_blocked_clause IN ('a', 'aa', 'ab', 'b_i', 'b_ii', 'b_iii', 'c', 'd', 'e', 'f', 'fa', 'g', 'h', 'i')
    AND coalesce(gst_rate_bps, 0) > 0));

COMMENT ON COLUMN public.bank_transactions.gst_credit_blocked_clause IS
  'The clause of CGST Act s.17(5) the CA says blocks the credit on this payment (a, aa, ab, b_i, b_ii, b_iii, c to f, fa, g to i); NULL = '
  'nobody said. Only on money paid out with a GST rate. Migrations 857 and 908, POST-A-615 and POST-A-886.';
