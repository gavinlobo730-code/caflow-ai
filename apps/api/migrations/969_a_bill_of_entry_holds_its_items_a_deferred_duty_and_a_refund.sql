-- 969: a Bill of Entry holds its items, a duty paid later than the goods were cleared, and a refund of duty (POST-B-197, POST-B-198).
--
-- WHAT WAS MISSING. A Bill of Entry (migration 389) held the customs assessment as one row of totals. The duty nobody can recover therefore reached the cost of
-- the goods as one charge spread over the supplier's bill, though Customs assesses every item apart. A duty deferred under the proviso to Customs Act s.47(1)
-- could only be recorded as paid, and a refund under s.27 had no place at all.
--
-- WHAT THIS ADDS.
--   1. `bill_of_entry_lines`: the items as Customs assessed them, each able to name its own line of the supplier's bill. The API refuses to post a document whose
--      items do not add up to its header.
--   2. `purchase_bill_landed_costs.bill_of_entry_line_id`: an item's own duty, carried to its own line of the bill. What names no item stays one spread charge.
--   3. The deferral on `bills_of_entry`: the permission, the day it was returned for payment, the due date where the rules do not give it, the account the tax
--      waits in, and the payment when it is made.
--   4. `customs_duty_refunds`: a claim, and how it ended.
--
-- AND ONE THING PUT RIGHT. `bills_of_entry_posted_rows_are_complete` asked every posted row for a duty account, while the rule in the API asks for one only where
-- there is duty. An import on which only integrated tax was paid posted its journal and was then refused here, which left a journal with no document behind it.
--
-- THE TWO NEW TABLES ARE THE API'S ALONE. The policies are the second lock.
--
-- Idempotent. Reversible: the rollback refuses while a row uses any of it.

BEGIN;

ALTER TABLE public.bills_of_entry
  ADD COLUMN IF NOT EXISTS is_deferred               BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS deferral_class            TEXT,
  ADD COLUMN IF NOT EXISTS returned_for_payment_on   DATE,
  ADD COLUMN IF NOT EXISTS duty_due_on               DATE,
  ADD COLUMN IF NOT EXISTS tax_waiting_account_id    UUID REFERENCES public.chart_of_accounts(id),
  ADD COLUMN IF NOT EXISTS duty_paid_on              DATE,
  ADD COLUMN IF NOT EXISTS duty_paid_from_account_id UUID REFERENCES public.chart_of_accounts(id),
  ADD COLUMN IF NOT EXISTS duty_interest_paise       BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS duty_interest_account_id  UUID REFERENCES public.chart_of_accounts(id),
  ADD COLUMN IF NOT EXISTS duty_payment_reference    TEXT,
  ADD COLUMN IF NOT EXISTS duty_payment_journal_id   UUID REFERENCES public.journal_entries(id);

ALTER TABLE public.bills_of_entry DROP CONSTRAINT IF EXISTS bills_of_entry_posted_rows_are_complete;
ALTER TABLE public.bills_of_entry ADD CONSTRAINT bills_of_entry_posted_rows_are_complete CHECK (
  status <> 'posted' OR (
    journal_entry_id IS NOT NULL AND payment_account_id IS NOT NULL
    AND (duty_expense_account_id IS NOT NULL
         OR basic_customs_duty_paise + social_welfare_surcharge_paise + other_duty_paise + ineligible_igst_paise + ineligible_cess_paise = 0)
    AND (NOT is_deferred OR (deferral_class IS NOT NULL AND returned_for_payment_on IS NOT NULL)))) NOT VALID;
ALTER TABLE public.bills_of_entry VALIDATE CONSTRAINT bills_of_entry_posted_rows_are_complete;

ALTER TABLE public.bills_of_entry DROP CONSTRAINT IF EXISTS bills_of_entry_deferral;
ALTER TABLE public.bills_of_entry ADD CONSTRAINT bills_of_entry_deferral CHECK (
  (deferral_class IS NULL OR deferral_class IN ('aeo_tier_two', 'aeo_tier_three', 'manufacturer_importer'))
  AND duty_interest_paise >= 0
  AND (duty_paid_on IS NULL OR (is_deferred AND status = 'posted' AND duty_paid_from_account_id IS NOT NULL AND duty_payment_journal_id IS NOT NULL))
  AND (duty_interest_paise = 0 OR (duty_paid_on IS NOT NULL AND duty_interest_account_id IS NOT NULL))) NOT VALID;
ALTER TABLE public.bills_of_entry VALIDATE CONSTRAINT bills_of_entry_deferral;

COMMENT ON COLUMN public.bills_of_entry.is_deferred IS
  'Migration 969. The duty is paid after clearance (proviso to Customs Act s.47(1)). payment_account_id is then the account it is OWED in, and the tax is not '
  'credit until duty_paid_on (CGST Act s.16(2)(c)).';
COMMENT ON COLUMN public.bills_of_entry.duty_due_on IS
  'Migration 969. Typed only where the due date is not worked out: a Bill of Entry returned for payment before 1 March 2026 (Notification 13/2026-Customs (N.T.)).';
COMMENT ON COLUMN public.bills_of_entry.basic_customs_duty_paise IS
  'NOT creditable. AS-2 paragraph 6 puts a duty recoverable from nobody in the cost of purchase. Posted to duty_expense_account_id, and carried into the cost of '
  'the goods on the supplier''s bill this document names: item by item where items are recorded (migration 969), spread over that bill where not (migration 396).';

CREATE TABLE IF NOT EXISTS public.bill_of_entry_lines (
  id                             UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id                        UUID          NOT NULL REFERENCES public.firms(id)          ON DELETE CASCADE,
  client_id                      UUID          NOT NULL REFERENCES public.clients(id)        ON DELETE CASCADE,
  bill_of_entry_id               UUID          NOT NULL REFERENCES public.bills_of_entry(id) ON DELETE CASCADE,
  position                       INTEGER       NOT NULL,
  -- The two serial numbers Customs gives an item: its invoice's and its own.
  invoice_serial_no              INTEGER,
  item_serial_no                 INTEGER,
  description                    TEXT,
  hsn_code                       TEXT,
  quantity                       NUMERIC(10,3),
  uqc                            TEXT,
  assessable_value_paise         BIGINT        NOT NULL DEFAULT 0,
  basic_customs_duty_paise       BIGINT        NOT NULL DEFAULT 0,
  social_welfare_surcharge_paise BIGINT        NOT NULL DEFAULT 0,
  other_duty_paise               BIGINT        NOT NULL DEFAULT 0,
  igst_paise                     BIGINT        NOT NULL DEFAULT 0,
  cess_paise                     BIGINT        NOT NULL DEFAULT 0,
  ineligible_igst_paise          BIGINT        NOT NULL DEFAULT 0,
  ineligible_cess_paise          BIGINT        NOT NULL DEFAULT 0,
  -- The line of the supplier's bill these goods are on. A bill whose lines are rewritten takes the link away, and the duty is then spread over the bill.
  purchase_bill_line_id          UUID          REFERENCES public.purchase_bill_lines(id) ON DELETE SET NULL,
  created_at                     TIMESTAMPTZ   NOT NULL DEFAULT now(),

  CONSTRAINT bill_of_entry_lines_amounts CHECK (
    assessable_value_paise >= 0 AND basic_customs_duty_paise >= 0 AND social_welfare_surcharge_paise >= 0 AND other_duty_paise >= 0 AND igst_paise >= 0
    AND cess_paise >= 0 AND ineligible_igst_paise BETWEEN 0 AND igst_paise AND ineligible_cess_paise BETWEEN 0 AND cess_paise),
  CONSTRAINT bill_of_entry_lines_tariff_item CHECK (hsn_code IS NULL OR hsn_code ~ '^[0-9]{8}$'),
  CONSTRAINT bill_of_entry_lines_quantity CHECK (quantity IS NULL OR quantity > 0),
  CONSTRAINT bill_of_entry_lines_words CHECK (length(coalesce(description, '')) <= 500 AND length(coalesce(uqc, '')) <= 10)
);
CREATE INDEX IF NOT EXISTS idx_bill_of_entry_lines_document ON public.bill_of_entry_lines (bill_of_entry_id, position);
CREATE INDEX IF NOT EXISTS idx_bill_of_entry_lines_client ON public.bill_of_entry_lines (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_bill_of_entry_lines_bill_line ON public.bill_of_entry_lines (purchase_bill_line_id) WHERE purchase_bill_line_id IS NOT NULL;

COMMENT ON TABLE public.bill_of_entry_lines IS
  'POST-B-197, migration 969. The items of a Bill of Entry as Customs assessed them. Their sum is the header''s, head by head, before the document can be posted.';

ALTER TABLE public.bill_of_entry_lines ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "bill_of_entry_lines_firm_isolation" ON public.bill_of_entry_lines;
CREATE POLICY "bill_of_entry_lines_firm_isolation" ON public.bill_of_entry_lines
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "bill_of_entry_lines_assignment_scope" ON public.bill_of_entry_lines;
CREATE POLICY "bill_of_entry_lines_assignment_scope" ON public.bill_of_entry_lines
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "bill_of_entry_lines_internal_partner_only" ON public.bill_of_entry_lines;
CREATE POLICY "bill_of_entry_lines_internal_partner_only" ON public.bill_of_entry_lines
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "bill_of_entry_lines_ro_insert" ON public.bill_of_entry_lines;
CREATE POLICY "bill_of_entry_lines_ro_insert" ON public.bill_of_entry_lines
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "bill_of_entry_lines_ro_update" ON public.bill_of_entry_lines;
CREATE POLICY "bill_of_entry_lines_ro_update" ON public.bill_of_entry_lines
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "bill_of_entry_lines_ro_delete" ON public.bill_of_entry_lines;
CREATE POLICY "bill_of_entry_lines_ro_delete" ON public.bill_of_entry_lines
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.bill_of_entry_lines FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.bill_of_entry_lines TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.bill_of_entry_lines');
    PERFORM public.guard_member_firm('public.bill_of_entry_lines');
END $$;

ALTER TABLE public.purchase_bill_landed_costs
  ADD COLUMN IF NOT EXISTS bill_of_entry_line_id UUID REFERENCES public.bill_of_entry_lines(id);
ALTER TABLE public.purchase_bill_landed_costs DROP CONSTRAINT IF EXISTS purchase_bill_landed_costs_one_row_per_boe;
CREATE UNIQUE INDEX IF NOT EXISTS uq_purchase_bill_landed_costs_spread_per_boe
  ON public.purchase_bill_landed_costs (bill_id, bill_of_entry_id) WHERE bill_of_entry_id IS NOT NULL AND bill_of_entry_line_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_purchase_bill_landed_costs_per_boe_line
  ON public.purchase_bill_landed_costs (bill_of_entry_line_id) WHERE bill_of_entry_line_id IS NOT NULL;
ALTER TABLE public.purchase_bill_landed_costs DROP CONSTRAINT IF EXISTS purchase_bill_landed_costs_line_is_of_a_boe;
ALTER TABLE public.purchase_bill_landed_costs ADD CONSTRAINT purchase_bill_landed_costs_line_is_of_a_boe
  CHECK (bill_of_entry_line_id IS NULL OR bill_of_entry_id IS NOT NULL);
COMMENT ON COLUMN public.purchase_bill_landed_costs.bill_of_entry_line_id IS
  'Migration 969. The item of the Bill of Entry this duty was charged on. It goes whole to the bill line that item names; NULL is a charge spread over the bill.';

CREATE TABLE IF NOT EXISTS public.customs_duty_refunds (
  id                    UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id               UUID        NOT NULL REFERENCES public.firms(id)          ON DELETE CASCADE,
  client_id             UUID        NOT NULL REFERENCES public.clients(id)        ON DELETE CASCADE,
  bill_of_entry_id      UUID        NOT NULL REFERENCES public.bills_of_entry(id) ON DELETE CASCADE,
  applied_on            DATE        NOT NULL,
  application_reference TEXT,
  amount_paise          BIGINT      NOT NULL,
  basis                 TEXT        NOT NULL,
  -- The day the year runs from, where it is not the payment (s.27(1B)).
  basis_date            DATE,
  reason                TEXT        NOT NULL,
  -- NULL: nobody has said whether the duty was passed on to buyers (s.28D presumes it was).
  passed_on             BOOLEAN,
  decided_on            DATE,
  received_on           DATE,
  received_paise        BIGINT      NOT NULL DEFAULT 0,
  to_the_fund_paise     BIGINT      NOT NULL DEFAULT 0,
  interest_paise        BIGINT      NOT NULL DEFAULT 0,
  received_in_account_id UUID       REFERENCES public.chart_of_accounts(id),
  credit_account_id     UUID        REFERENCES public.chart_of_accounts(id),
  interest_account_id   UUID        REFERENCES public.chart_of_accounts(id),
  journal_entry_id      UUID        REFERENCES public.journal_entries(id),
  created_by            UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
  decided_by            UUID        REFERENCES public.users(id) ON DELETE SET NULL,

  -- Customs Act s.27(1), third proviso: a refund of less than a hundred rupees is not paid.
  CONSTRAINT customs_duty_refunds_amount CHECK (amount_paise >= 10000),
  CONSTRAINT customs_duty_refunds_basis CHECK (basis IN ('payment', 'under_protest', 'exemption_order', 'appeal', 'provisional')),
  CONSTRAINT customs_duty_refunds_reason CHECK (length(btrim(reason)) BETWEEN 1 AND 500),
  CONSTRAINT customs_duty_refunds_outcome CHECK (
    received_paise >= 0 AND to_the_fund_paise >= 0 AND interest_paise >= 0 AND received_paise + to_the_fund_paise <= amount_paise
    AND (decided_on IS NOT NULL OR (received_paise = 0 AND to_the_fund_paise = 0 AND interest_paise = 0 AND received_on IS NULL))
    AND (received_paise + interest_paise > 0) = (journal_entry_id IS NOT NULL)
    AND (journal_entry_id IS NULL OR (received_on IS NOT NULL AND received_in_account_id IS NOT NULL)))
);
CREATE INDEX IF NOT EXISTS idx_customs_duty_refunds_document ON public.customs_duty_refunds (bill_of_entry_id);
CREATE INDEX IF NOT EXISTS idx_customs_duty_refunds_client ON public.customs_duty_refunds (firm_id, client_id);

COMMENT ON TABLE public.customs_duty_refunds IS
  'POST-B-198, migration 969. A claim for a refund of customs duty (Customs Act s.27) and how it ended: money received, money sent to the Fund, or neither.';

ALTER TABLE public.customs_duty_refunds ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "customs_duty_refunds_firm_isolation" ON public.customs_duty_refunds;
CREATE POLICY "customs_duty_refunds_firm_isolation" ON public.customs_duty_refunds
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "customs_duty_refunds_assignment_scope" ON public.customs_duty_refunds;
CREATE POLICY "customs_duty_refunds_assignment_scope" ON public.customs_duty_refunds
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "customs_duty_refunds_internal_partner_only" ON public.customs_duty_refunds;
CREATE POLICY "customs_duty_refunds_internal_partner_only" ON public.customs_duty_refunds
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "customs_duty_refunds_ro_insert" ON public.customs_duty_refunds;
CREATE POLICY "customs_duty_refunds_ro_insert" ON public.customs_duty_refunds
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "customs_duty_refunds_ro_update" ON public.customs_duty_refunds;
CREATE POLICY "customs_duty_refunds_ro_update" ON public.customs_duty_refunds
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "customs_duty_refunds_ro_delete" ON public.customs_duty_refunds;
CREATE POLICY "customs_duty_refunds_ro_delete" ON public.customs_duty_refunds
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.customs_duty_refunds FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.customs_duty_refunds TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.customs_duty_refunds');
    PERFORM public.guard_member_firm('public.customs_duty_refunds');
    -- Each ledger account named here is one of the row's own client (migration 570).
    PERFORM public.guard_ledger_account('public.bills_of_entry', 'tax_waiting_account_id');
    PERFORM public.guard_ledger_account('public.bills_of_entry', 'duty_paid_from_account_id');
    PERFORM public.guard_ledger_account('public.bills_of_entry', 'duty_interest_account_id');
    PERFORM public.guard_ledger_account('public.customs_duty_refunds', 'received_in_account_id');
    PERFORM public.guard_ledger_account('public.customs_duty_refunds', 'credit_account_id');
    PERFORM public.guard_ledger_account('public.customs_duty_refunds', 'interest_account_id');
END $$;

-- An undone Tally import asks what names an account before it takes the account away (migration 943, its body carried whole). The accounts a deferred duty
-- and a refund name are asked too.
CREATE OR REPLACE FUNCTION public.accounts_named_elsewhere(p_firm_id uuid, p_account_ids uuid[])
RETURNS TABLE (account_id uuid, named_by text)
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $$
  WITH a AS (
    SELECT c.id FROM public.chart_of_accounts c WHERE c.firm_id = p_firm_id AND c.id = ANY (p_account_ids)
  ), said (account_id, named_by) AS (
    SELECT a.id, 'entries' FROM a WHERE EXISTS (
      SELECT 1 FROM public.journal_lines l JOIN public.journal_entries je ON je.id = l.journal_entry_id
       WHERE l.account_id = a.id AND je.deleted_at IS NULL AND COALESCE(je.source_type, '') <> 'TrialBalance')
    UNION ALL SELECT a.id, 'opening_entries' FROM a WHERE EXISTS (
      SELECT 1 FROM public.journal_lines l JOIN public.journal_entries je ON je.id = l.journal_entry_id
       WHERE l.account_id = a.id AND (je.deleted_at IS NOT NULL OR COALESCE(je.source_type, '') = 'TrialBalance'))
    UNION ALL SELECT a.id, 'bank_account' FROM a JOIN public.bank_accounts x ON x.coa_account_id = a.id
    UNION ALL SELECT a.id, 'bank_lines' FROM a JOIN public.bank_transactions x ON a.id IN (x.account_id, x.draft_account_id)
    UNION ALL SELECT a.id, 'bank_lines' FROM a JOIN public.bank_transaction_splits x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'bank_rule' FROM a JOIN public.bank_matching_rules x ON x.suggested_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_bill_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_order_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_bill_landed_costs x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.bills_of_entry x ON a.id IN (x.duty_expense_account_id, x.payment_account_id, x.tax_waiting_account_id, x.duty_paid_from_account_id, x.duty_interest_account_id)
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.customs_duty_refunds x ON a.id IN (x.received_in_account_id, x.credit_account_id, x.interest_account_id)
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.client_sales_invoice_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.credit_note_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.sales_debit_note_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'stock_item' FROM a JOIN public.service_catalogue x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'fixed_asset' FROM a JOIN public.fixed_assets x ON x.accumulated_account_id = a.id
    UNION ALL SELECT a.id, 'schedule' FROM a JOIN public.recurring_journal_template_lines x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'schedule' FROM a JOIN public.recurring_purchase_bill_template_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'production' FROM a JOIN public.manufacturing_ledgers x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'production' FROM a JOIN public.production_voucher_costs x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'year_end' FROM a JOIN public.year_end_adjustments x ON a.id IN (x.debit_account_id, x.credit_account_id)
    UNION ALL SELECT a.id, 'year_end' FROM a JOIN public.account_group_mappings x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'budget' FROM a JOIN public.account_budgets x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'account_under_it' FROM a JOIN public.chart_of_accounts x ON x.parent_id = a.id
  )
  SELECT DISTINCT said.account_id, said.named_by FROM said;
$$;

REVOKE ALL ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) TO service_role;

COMMIT;
