-- Migration 1015: a parent, its subsidiaries and its branches abroad, for the group's own statements (POST-B-191).
--
-- WHAT WAS WRONG
--
-- A client's books gave the client's statements and nothing above them. A company with a subsidiary owes consolidated statements too (Companies Act 2013,
-- s. 129 (3)), and an enterprise with a branch or a company abroad has to bring its statements into rupees first. Both were worked in a spreadsheet.
--
-- WHAT THIS DOES
--
-- 1. `consolidation_members`: each subsidiary or branch of a client, with what decides how it is added: the holding, the day control began, what its owners'
--    interest was that day, what the investment stands at in the parent's books, and for one abroad its currency and which kind of operation it is.
-- 2. `consolidation_member_years`: what is stated for a member for one year: the two exchange rates, and the statement itself where its books are not kept here.
-- 3. `consolidation_adjustments`: what is taken out between members for a year, each a debit and a credit of one amount.
--
-- Nothing here is a ledger entry and no figure of a group is kept: the statements are worked out from the books and these facts each time they are asked for.
--
-- `clients` gains the pair (id, firm_id) as a key, so a member that is another client can only be one of the same firm.
--
-- WHO MAY TOUCH THE TABLES: the API alone, which asks the person's accounting permission, the parent and the member's own client.

BEGIN;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'clients_id_firm') THEN
    ALTER TABLE public.clients ADD CONSTRAINT clients_id_firm UNIQUE (id, firm_id);
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS public.consolidation_members (
  id                    UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id               UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id             UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,   -- the parent
  name                  TEXT        NOT NULL,
  kind                  TEXT        NOT NULL,
  -- The client of this firm whose books these are; NULL where they are kept elsewhere and a statement is stated for each year.
  member_client_id      UUID,
  country               TEXT        NOT NULL DEFAULT 'India',
  currency              TEXT        NOT NULL DEFAULT 'INR' REFERENCES public.currencies(code),
  -- AS 11, paragraphs 17 to 20: the CA's judgement, asked only of books in another currency.
  operation             TEXT,
  holding_bps           INTEGER     NOT NULL,
  voting_bps            INTEGER,
  -- AS 21, paragraph 29 (b)(i): what the control rests on, where it is not more than half of the voting power.
  control_nature        TEXT,
  control_from          DATE        NOT NULL,
  control_to            DATE,
  -- What the investment stands at in the parent's books, and where. No figure means the whole balance of the account named.
  investment_account_id UUID        REFERENCES public.chart_of_accounts(id) ON DELETE SET NULL,
  investment_paise      BIGINT,
  -- The owners' interest on the day control began, in the member's own currency and its smallest unit.
  capital_at_control    BIGINT      NOT NULL DEFAULT 0,
  reserves_at_control   BIGINT      NOT NULL DEFAULT 0,
  preference_at_control BIGINT      NOT NULL DEFAULT 0,
  rate_at_control       NUMERIC(18,8),
  minority_bears_losses BOOLEAN     NOT NULL DEFAULT false,
  -- AS 21, paragraph 11: why a subsidiary is not consolidated.
  left_out              TEXT,
  left_out_reason       TEXT,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_by            UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT consolidation_members_id_client UNIQUE (id, client_id),
  CONSTRAINT consolidation_members_name CHECK (char_length(btrim(name)) BETWEEN 1 AND 200),
  CONSTRAINT consolidation_members_kind CHECK (kind IN ('subsidiary', 'branch')),
  CONSTRAINT consolidation_members_not_itself CHECK (member_client_id IS NULL OR member_client_id <> client_id),
  -- The books kept here are in rupees, and only an operation in another currency is integral or not.
  CONSTRAINT consolidation_members_books_here_in_rupees CHECK (member_client_id IS NULL OR currency = 'INR'),
  CONSTRAINT consolidation_members_operation CHECK (operation IS NULL OR (currency <> 'INR' AND operation IN ('integral', 'non_integral'))),
  CONSTRAINT consolidation_members_holding CHECK (holding_bps BETWEEN 1 AND 10000 AND (kind = 'subsidiary' OR holding_bps = 10000)),
  CONSTRAINT consolidation_members_voting CHECK (voting_bps IS NULL OR voting_bps BETWEEN 0 AND 10000),
  CONSTRAINT consolidation_members_control CHECK (control_to IS NULL OR control_to >= control_from),
  CONSTRAINT consolidation_members_investment CHECK (investment_paise IS NULL OR investment_paise >= 0),
  CONSTRAINT consolidation_members_preference CHECK (preference_at_control >= 0),
  CONSTRAINT consolidation_members_rate CHECK (rate_at_control IS NULL OR rate_at_control > 0),
  CONSTRAINT consolidation_members_left_out CHECK ((left_out IS NULL AND left_out_reason IS NULL)
    OR (left_out IS NOT NULL AND left_out_reason IS NOT NULL AND left_out IN ('temporary', 'restricted') AND char_length(btrim(left_out_reason)) > 0
        AND kind = 'subsidiary'))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_consolidation_members_one_client_once
  ON public.consolidation_members (client_id, member_client_id) WHERE member_client_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_consolidation_members_one_name ON public.consolidation_members (client_id, lower(btrim(name)));
CREATE INDEX IF NOT EXISTS idx_consolidation_members_client ON public.consolidation_members (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_consolidation_members_member_client ON public.consolidation_members (member_client_id);
CREATE INDEX IF NOT EXISTS idx_consolidation_members_account ON public.consolidation_members (investment_account_id);

CREATE TABLE IF NOT EXISTS public.consolidation_member_years (
  id                        UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id                   UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id                 UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  member_id                 UUID        NOT NULL,
  financial_year            TEXT        NOT NULL,
  closing_rate              NUMERIC(18,8),
  average_rate              NUMERIC(18,8),
  rate_source               TEXT,
  -- {"balance_sheet": {line: amount}, "profit_and_loss": {line: amount}} in the member's own currency and its smallest unit.
  statement                 JSONB,
  -- The day its statement is drawn up to, where that is not the parent's year end (AS 21, paragraph 18: not more than six months apart).
  statement_to              DATE,
  brought_forward_paise     BIGINT,
  other_movement_paise      BIGINT,
  stated_figures            JSONB       NOT NULL DEFAULT '{}'::jsonb,
  -- AS 21, paragraph 27, in the member's own currency: what outside preference shareholders are owed of the net assets, and their dividend for the year.
  preference_amount         BIGINT      NOT NULL DEFAULT 0,
  preference_dividend       BIGINT      NOT NULL DEFAULT 0,
  absorbed_before_paise     BIGINT,
  -- AS 21, paragraph 20: what is not on the group's own accounting policies, and what it reaches.
  policy_note               TEXT,
  updated_by                UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_at                TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT consolidation_member_years_once UNIQUE (member_id, financial_year),
  CONSTRAINT consolidation_member_years_own_client FOREIGN KEY (member_id, client_id)
    REFERENCES public.consolidation_members (id, client_id) ON DELETE CASCADE,
  CONSTRAINT consolidation_member_years_year CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT consolidation_member_years_rates CHECK ((closing_rate IS NULL OR closing_rate > 0) AND (average_rate IS NULL OR average_rate > 0)),
  CONSTRAINT consolidation_member_years_statement CHECK (statement IS NULL OR jsonb_typeof(statement) = 'object'),
  CONSTRAINT consolidation_member_years_stated CHECK (jsonb_typeof(stated_figures) = 'object'),
  CONSTRAINT consolidation_member_years_preference CHECK (preference_amount >= 0 AND preference_dividend >= 0),
  CONSTRAINT consolidation_member_years_absorbed CHECK (absorbed_before_paise IS NULL OR absorbed_before_paise >= 0)
);
CREATE INDEX IF NOT EXISTS idx_consolidation_member_years_client ON public.consolidation_member_years (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_consolidation_member_years_member ON public.consolidation_member_years (member_id, client_id);

CREATE TABLE IF NOT EXISTS public.consolidation_adjustments (
  id                 UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id            UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id          UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  financial_year     TEXT        NOT NULL,
  kind               TEXT        NOT NULL,
  debit              TEXT        NOT NULL,
  credit             TEXT        NOT NULL,
  amount_paise       BIGINT      NOT NULL,
  words              TEXT        NOT NULL,
  -- The member whose outside owners bear their part of what this does to the profit, where the CA says so.
  shared_by          UUID,
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_by         UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT consolidation_adjustments_member FOREIGN KEY (shared_by, client_id)
    REFERENCES public.consolidation_members (id, client_id) ON DELETE SET NULL (shared_by),
  CONSTRAINT consolidation_adjustments_year CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT consolidation_adjustments_kind CHECK (kind IN ('balance', 'transaction', 'unrealised_profit', 'dividend', 'policy', 'other')),
  CONSTRAINT consolidation_adjustments_two_lines CHECK (debit <> credit),
  CONSTRAINT consolidation_adjustments_amount CHECK (amount_paise > 0),
  CONSTRAINT consolidation_adjustments_words CHECK (char_length(btrim(words)) BETWEEN 1 AND 500)
);
CREATE INDEX IF NOT EXISTS idx_consolidation_adjustments_client ON public.consolidation_adjustments (firm_id, client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_consolidation_adjustments_member ON public.consolidation_adjustments (shared_by, client_id);

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'consolidation_members_same_firm') THEN
    ALTER TABLE public.consolidation_members
      ADD CONSTRAINT consolidation_members_same_firm FOREIGN KEY (member_client_id, firm_id) REFERENCES public.clients (id, firm_id)
      ON DELETE SET NULL (member_client_id);
  END IF;
END $$;

COMMENT ON TABLE public.consolidation_members IS 'POST-B-191, migration 1015. A client''s subsidiaries and branches abroad, with what decides how each is added to the group''s statements.';
COMMENT ON TABLE public.consolidation_member_years IS 'POST-B-191, migration 1015. What is stated for one member for one year: exchange rates, and its statement where its books are not kept here.';
COMMENT ON TABLE public.consolidation_adjustments IS 'POST-B-191, migration 1015. What is taken out between members of a group for a year. Not a ledger entry.';

ALTER TABLE public.consolidation_members ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "consolidation_members_firm_isolation" ON public.consolidation_members;
CREATE POLICY "consolidation_members_firm_isolation" ON public.consolidation_members
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "consolidation_members_assignment_scope" ON public.consolidation_members;
CREATE POLICY "consolidation_members_assignment_scope" ON public.consolidation_members
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "consolidation_members_internal_partner_only" ON public.consolidation_members;
CREATE POLICY "consolidation_members_internal_partner_only" ON public.consolidation_members
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "consolidation_members_ro_insert" ON public.consolidation_members;
CREATE POLICY "consolidation_members_ro_insert" ON public.consolidation_members
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "consolidation_members_ro_update" ON public.consolidation_members;
CREATE POLICY "consolidation_members_ro_update" ON public.consolidation_members
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "consolidation_members_ro_delete" ON public.consolidation_members;
CREATE POLICY "consolidation_members_ro_delete" ON public.consolidation_members
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.consolidation_members FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.consolidation_members TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.consolidation_members');
    PERFORM public.guard_member_firm('public.consolidation_members');
END $$;

ALTER TABLE public.consolidation_member_years ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "consolidation_member_years_firm_isolation" ON public.consolidation_member_years;
CREATE POLICY "consolidation_member_years_firm_isolation" ON public.consolidation_member_years
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "consolidation_member_years_assignment_scope" ON public.consolidation_member_years;
CREATE POLICY "consolidation_member_years_assignment_scope" ON public.consolidation_member_years
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "consolidation_member_years_internal_partner_only" ON public.consolidation_member_years;
CREATE POLICY "consolidation_member_years_internal_partner_only" ON public.consolidation_member_years
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "consolidation_member_years_ro_insert" ON public.consolidation_member_years;
CREATE POLICY "consolidation_member_years_ro_insert" ON public.consolidation_member_years
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "consolidation_member_years_ro_update" ON public.consolidation_member_years;
CREATE POLICY "consolidation_member_years_ro_update" ON public.consolidation_member_years
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "consolidation_member_years_ro_delete" ON public.consolidation_member_years;
CREATE POLICY "consolidation_member_years_ro_delete" ON public.consolidation_member_years
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.consolidation_member_years FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.consolidation_member_years TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.consolidation_member_years');
    PERFORM public.guard_member_firm('public.consolidation_member_years');
END $$;

ALTER TABLE public.consolidation_adjustments ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "consolidation_adjustments_firm_isolation" ON public.consolidation_adjustments;
CREATE POLICY "consolidation_adjustments_firm_isolation" ON public.consolidation_adjustments
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "consolidation_adjustments_assignment_scope" ON public.consolidation_adjustments;
CREATE POLICY "consolidation_adjustments_assignment_scope" ON public.consolidation_adjustments
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "consolidation_adjustments_internal_partner_only" ON public.consolidation_adjustments;
CREATE POLICY "consolidation_adjustments_internal_partner_only" ON public.consolidation_adjustments
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "consolidation_adjustments_ro_insert" ON public.consolidation_adjustments;
CREATE POLICY "consolidation_adjustments_ro_insert" ON public.consolidation_adjustments
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "consolidation_adjustments_ro_update" ON public.consolidation_adjustments;
CREATE POLICY "consolidation_adjustments_ro_update" ON public.consolidation_adjustments
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "consolidation_adjustments_ro_delete" ON public.consolidation_adjustments;
CREATE POLICY "consolidation_adjustments_ro_delete" ON public.consolidation_adjustments
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.consolidation_adjustments FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.consolidation_adjustments TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.consolidation_adjustments');
    PERFORM public.guard_member_firm('public.consolidation_adjustments');
END $$;

DO $$
BEGIN
    PERFORM public.guard_ledger_account('public.consolidation_members', 'investment_account_id');
END $$;

-- What names an account (last stated by migration 1013) counts the investment a member stands at, so undoing a Tally import does not take the account away under it.
CREATE OR REPLACE FUNCTION public.accounts_named_elsewhere(p_firm_id uuid, p_account_ids uuid[])
 RETURNS TABLE(account_id uuid, named_by text)
 LANGUAGE sql
 STABLE
 SET search_path TO 'public', 'pg_temp'
AS $function$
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
    UNION ALL SELECT a.id, 'budget' FROM a JOIN public.account_budgets x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'budget' FROM a JOIN public.cost_centre_budgets x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'cost_centre_rule' FROM a JOIN public.cost_centre_split_rules x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.goods_accrual_lines x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'loan' FROM a JOIN public.loan_schedules x ON a.id IN (x.principal_account_id, x.interest_account_id)
    UNION ALL SELECT a.id, 'group_accounts' FROM a JOIN public.consolidation_members x ON x.investment_account_id = a.id
    UNION ALL SELECT a.id, 'account_under_it' FROM a JOIN public.chart_of_accounts x ON x.parent_id = a.id
  )
  SELECT DISTINCT said.account_id, said.named_by FROM said;
$function$;

COMMIT;
