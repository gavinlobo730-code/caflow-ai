-- Migration 872: receipt vouchers and refund vouchers, the two documents an advance from a customer carries (ledger POST-A-770).
--
-- WHY
--   CGST Act s.31(3)(d) makes a registered person issue a receipt voucher (Rule 50) on receiving an advance, and s.31(3)(e) lets it issue a
--   refund voucher (Rule 51) where no supply is made and no invoice issued. The product recorded the advance and declared it in GSTR-1 Table
--   11A, and made neither document, so rows 6 and 8 of Table 13 were named on every return as not looked for.
--
-- WHAT THIS DOES
--   `advance_vouchers`: one row for each voucher issued, hanging from the receipt it evidences, with its own number and the particulars as they
--   were issued. One of each kind for a receipt, because a refund voucher is "against such payment"; a refund voucher names the receipt voucher
--   it answers and states no more than it did; a number is used once in its kind's series.
--   A voucher is a document: nothing changes one after it is issued, and none is deleted by the API. A receipt that is reversed leaves its
--   voucher standing, and the return counts it as cancelled.
--
-- SECURITY
--   No signed-in session holds a privilege on the table: the API uses its privileged client, naming the firm and the client, after the route has
--   asked whether the caller may see the client. The policies are the second lock, and a trigger refuses a row that names another client's
--   receipt, customer or receipt voucher.
--
-- NO BACKFILL AND NO STORED ROW CHANGES. SAFE TO RE-RUN. Reversible: 872_..._rollback.sql.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.advance_vouchers (
  id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id             UUID        NOT NULL REFERENCES public.firms(id)     ON DELETE CASCADE,
  client_id           UUID        NOT NULL REFERENCES public.clients(id)   ON DELETE CASCADE,
  customer_id         UUID        NOT NULL REFERENCES public.customers(id) ON DELETE CASCADE,
  receipt_id          UUID        NOT NULL REFERENCES public.receipts(id)  ON DELETE CASCADE,
  kind                TEXT        NOT NULL,
  -- Rule 51(e): the receipt voucher a refund voucher answers.
  receipt_voucher_id  UUID        REFERENCES public.advance_vouchers(id) ON DELETE CASCADE,
  -- The registration the money was received under. NULL is the client's main one, as on the receipt.
  registration_gstin  TEXT,
  document_no         TEXT        NOT NULL,
  document_date       DATE        NOT NULL,
  -- The document as it was issued. It is printed from this and never worked out again.
  particulars_json    JSONB       NOT NULL,
  amount_paise        BIGINT      NOT NULL,
  taxable_paise       BIGINT      NOT NULL,
  cgst_paise          BIGINT      NOT NULL DEFAULT 0,
  sgst_paise          BIGINT      NOT NULL DEFAULT 0,
  igst_paise          BIGINT      NOT NULL DEFAULT 0,
  created_by          UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT advance_vouchers_kind_is_known CHECK (kind IN ('receipt_voucher', 'refund_voucher')),
  CONSTRAINT advance_vouchers_one_of_each_a_receipt UNIQUE (receipt_id, kind),
  CONSTRAINT advance_vouchers_number_is_used_once UNIQUE (firm_id, client_id, kind, document_no),
  CONSTRAINT advance_vouchers_a_refund_answers_a_receipt_voucher CHECK ((kind = 'refund_voucher') = (receipt_voucher_id IS NOT NULL)),
  -- Rules 50(b) and 51(b): not more than sixteen characters.
  CONSTRAINT advance_vouchers_number_fits CHECK (length(document_no) BETWEEN 1 AND 16),
  CONSTRAINT advance_vouchers_registration_is_a_gstin CHECK (
    registration_gstin IS NULL OR registration_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
  CONSTRAINT advance_vouchers_tax_is_inside_the_amount CHECK (
    amount_paise > 0 AND taxable_paise >= 0 AND cgst_paise >= 0 AND sgst_paise >= 0 AND igst_paise >= 0
    AND taxable_paise + cgst_paise + sgst_paise + igst_paise = amount_paise)
);

COMMENT ON TABLE public.advance_vouchers IS
  'POST-A-770, migration 872. Receipt vouchers (CGST Act s.31(3)(d), Rule 50) and refund vouchers (s.31(3)(e), Rule 51) issued for an advance from a '
  'customer. Declared by number in GSTR-1 Table 13. Read and written by the API''s privileged client alone.';

CREATE INDEX IF NOT EXISTS idx_advance_vouchers_client_date ON public.advance_vouchers (firm_id, client_id, document_date);
CREATE INDEX IF NOT EXISTS idx_advance_vouchers_customer ON public.advance_vouchers (customer_id);
CREATE INDEX IF NOT EXISTS idx_advance_vouchers_receipt_voucher ON public.advance_vouchers (receipt_voucher_id);

ALTER TABLE public.advance_vouchers ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "advance_vouchers_firm_isolation" ON public.advance_vouchers;
CREATE POLICY "advance_vouchers_firm_isolation" ON public.advance_vouchers
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "advance_vouchers_assignment_scope" ON public.advance_vouchers;
CREATE POLICY "advance_vouchers_assignment_scope" ON public.advance_vouchers
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "advance_vouchers_internal_partner_only" ON public.advance_vouchers;
CREATE POLICY "advance_vouchers_internal_partner_only" ON public.advance_vouchers
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

-- A member made read-only on a client writes nothing in it (797), as on every table that asks the assignment scope.
DROP POLICY IF EXISTS "advance_vouchers_ro_insert" ON public.advance_vouchers;
CREATE POLICY "advance_vouchers_ro_insert" ON public.advance_vouchers
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "advance_vouchers_ro_update" ON public.advance_vouchers;
CREATE POLICY "advance_vouchers_ro_update" ON public.advance_vouchers
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "advance_vouchers_ro_delete" ON public.advance_vouchers;
CREATE POLICY "advance_vouchers_ro_delete" ON public.advance_vouchers
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.advance_vouchers FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.advance_vouchers TO service_role;

CREATE OR REPLACE FUNCTION public.advance_voucher_is_one_clients()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_catalog
AS $fn$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.receipts r
                    WHERE r.id = NEW.receipt_id AND r.firm_id = NEW.firm_id AND r.client_id = NEW.client_id
                      AND r.customer_id = NEW.customer_id) THEN
        RAISE EXCEPTION 'The receipt is not this client''s, or is not from this customer.' USING ERRCODE = '23514';
    END IF;
    IF NEW.receipt_voucher_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.advance_vouchers v
         WHERE v.id = NEW.receipt_voucher_id AND v.receipt_id = NEW.receipt_id AND v.kind = 'receipt_voucher'
           AND v.amount_paise >= NEW.amount_paise) THEN
        RAISE EXCEPTION 'A refund voucher answers the receipt voucher of the same receipt, and states no more than it did.' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$fn$;

DROP TRIGGER IF EXISTS trg_advance_voucher_is_one_clients ON public.advance_vouchers;
CREATE TRIGGER trg_advance_voucher_is_one_clients
    BEFORE INSERT OR UPDATE ON public.advance_vouchers
    FOR EACH ROW EXECUTE FUNCTION public.advance_voucher_is_one_clients();

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.advance_vouchers');
    PERFORM public.guard_member_firm('public.advance_vouchers');
END $$;

COMMIT;
