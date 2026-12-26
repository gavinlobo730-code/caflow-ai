-- Migration 915: exceptional items, and the share count earnings per share needs (POST-C-151).
--
-- WHAT WAS WRONG
--
-- The Division I statement of profit and loss (Companies Act 2013, Schedule III, Part II) shows "Exceptional items" below the profit
-- before them, and "Earnings per equity share: (1) Basic (2) Diluted" at its foot. A CA had no caption to put an exceptional item on,
-- so it stayed inside other expenses or other income, and nothing held the number of shares, so no per-share figure was shown.
--
-- WHAT THIS DOES
--
-- 1. 'Exceptional items' joins the captions an account may be mapped to (the list of migration 867, one name longer).
-- 2. `client_equity_shares`: one row per company per financial year with the figures Accounting Standard 20 divides by and takes off,
--    as the CA states them: the weighted average number of equity shares (paragraph 15), their nominal value, the preference dividend
--    and any tax on it (paragraphs 11 and 13), and what potential equity shares would add (paragraphs 26 and 27). Whether there are any
--    is asked and NULL is "not said", never "none". Last year's count as restated for a bonus issue or a split (paragraph 44) is kept on
--    this year's row, so last year's own statement does not move.
--
-- WHO MAY TOUCH THE TABLE: the API alone; the row policies are the second lock.

BEGIN;
SELECT set_config('lock_timeout', '15s', true);

DO $$
BEGIN
    IF to_regclass('public.chart_of_accounts') IS NULL THEN
        RETURN;
    END IF;
    ALTER TABLE public.chart_of_accounts DROP CONSTRAINT IF EXISTS chart_of_accounts_schedule_iii_mapping_check;
    ALTER TABLE public.chart_of_accounts
        ADD CONSTRAINT chart_of_accounts_schedule_iii_mapping_check
        CHECK (schedule_iii_mapping IS NULL OR schedule_iii_mapping IN (
        'Capital Work-in-Progress',
        'Capital work-in-progress',
        'Cash & Cash Equivalents',
        'Cash and cash equivalents',
        'Changes in inventories of finished goods, work-in-progress and Stock-in-Trade',
        'Cost of Materials Consumed',
        'Cost of materials consumed',
        'Current investments',
        'Deferred Tax Liability',
        'Deferred tax assets (net)',
        'Deferred tax liabilities (Net)',
        'Depreciation & Amortisation',
        'Depreciation and amortisation expense',
        'Employee Benefit Expense',
        'Employee Benefits Expense',
        'Employee benefits expense',
        'Exceptional items',
        'Finance Costs',
        'Finance costs',
        'Fixed Assets',
        'Intangible Fixed Assets',
        'Intangible assets',
        'Intangible assets under development',
        'Inventories',
        'Long Term Borrowings',
        'Long Term Investments',
        'Long-term Borrowings',
        'Long-term Investments',
        'Long-term borrowings',
        'Long-term loans and advances',
        'Long-term provisions',
        'Money received against share warrants',
        'Non-current investments',
        'Other Current Assets',
        'Other Current Liabilities',
        'Other Expenses',
        'Other Income',
        'Other Long-term liabilities',
        'Other current assets',
        'Other current liabilities',
        'Other expenses',
        'Other income',
        'Other non-current assets',
        'Property, Plant and Equipment',
        'Purchases of Stock-in-Trade',
        'Reserves & Surplus',
        'Reserves and surplus',
        'Revenue from Operations',
        'Revenue from operations',
        'Share Capital',
        'Share application money pending allotment',
        'Share capital',
        'Short Term Borrowings',
        'Short Term Loans & Advances',
        'Short-term Borrowings',
        'Short-term Loans & Advances',
        'Short-term borrowings',
        'Short-term loans and advances',
        'Short-term provisions',
        'Tangible Fixed Assets',
        'Tax Expense',
        'Tax expense',
        'Trade Payables',
        'Trade Receivables',
        'Trade payables',
        'Trade receivables'
        )) NOT VALID;
    BEGIN
        ALTER TABLE public.chart_of_accounts VALIDATE CONSTRAINT chart_of_accounts_schedule_iii_mapping_check;
    EXCEPTION WHEN check_violation THEN
        RAISE NOTICE 'chart_of_accounts_schedule_iii_mapping_check left NOT VALID: an older account holds a mapping that is not a caption';
    END;
END $$;

CREATE TABLE IF NOT EXISTS public.client_equity_shares (
  id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id       UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  financial_year                  TEXT        NOT NULL,
  weighted_average_shares         BIGINT      NOT NULL,
  nominal_value_paise             BIGINT      NOT NULL,
  preference_dividend_paise       BIGINT      NOT NULL,
  has_potential_shares            BOOLEAN,
  potential_shares                BIGINT,
  potential_shares_earnings_paise BIGINT,
  prior_weighted_average_shares   BIGINT,
  prior_potential_shares          BIGINT,
  note                            TEXT,
  recorded_by                     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at                      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at                      TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT client_equity_shares_fy_label CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT client_equity_shares_counts CHECK (
    weighted_average_shares > 0 AND nominal_value_paise > 0 AND preference_dividend_paise >= 0
    AND coalesce(prior_weighted_average_shares, 1) > 0 AND coalesce(prior_potential_shares, 0) >= 0),
  CONSTRAINT client_equity_shares_potential_shares CHECK (
    CASE WHEN has_potential_shares THEN coalesce(potential_shares, 0) > 0 AND potential_shares_earnings_paise IS NOT NULL
         ELSE num_nonnulls(potential_shares, potential_shares_earnings_paise) = 0 END),
  CONSTRAINT client_equity_shares_note CHECK (char_length(coalesce(note, '')) <= 500),
  CONSTRAINT client_equity_shares_one_per_year UNIQUE (client_id, financial_year)
);

COMMENT ON TABLE public.client_equity_shares IS
  'POST-C-151, migration 915. What a company states for its earnings per share for one financial year (Accounting Standard 20; Schedule III, '
  'Part II). potential_shares_earnings_paise is signed: what conversion would add to the year''s earnings after tax. '
  'prior_* are last year''s counts as restated for this year''s statement, where a bonus issue or a split changed them.';

CREATE INDEX IF NOT EXISTS idx_client_equity_shares_client
  ON public.client_equity_shares (firm_id, client_id, financial_year);

ALTER TABLE public.client_equity_shares ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "client_equity_shares_firm_isolation" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_firm_isolation" ON public.client_equity_shares
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "client_equity_shares_assignment_scope" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_assignment_scope" ON public.client_equity_shares
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "client_equity_shares_internal_partner_only" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_internal_partner_only" ON public.client_equity_shares
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "client_equity_shares_ro_insert" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_ro_insert" ON public.client_equity_shares
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_equity_shares_ro_update" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_ro_update" ON public.client_equity_shares
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_equity_shares_ro_delete" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_ro_delete" ON public.client_equity_shares
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.client_equity_shares FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.client_equity_shares TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.client_equity_shares');
    PERFORM public.guard_member_firm('public.client_equity_shares');
END $$;

COMMIT;
