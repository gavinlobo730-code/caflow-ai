-- Migration 868: a company that follows Ind AS is recorded as one, and an account's place in Schedule III Division II can be chosen
-- (ledger POST-B-342; the owner's decision of 30-11-2026).
--
-- WHAT WAS MISSING
--   Schedule III prints two forms of a company's statements: Division I for the Accounting Standards and Division II for Ind AS (inserted by
--   G.S.R. 404(E) of 6-4-2016). The product knew only the first and recorded nowhere which a client follows, so an Ind AS company got the
--   wrong form, and the return's Part A was laid out in the boxes the portal closes to it (ITR-6 validation rules 13 and 14, AY 2026-27).
--
-- WHAT THIS DOES
--   (1) `clients.accounting_framework`: 'as' or 'ind_as', a fact the CA states. NULL is nobody has said, and is shown as Division I with
--       that said. Which companies MUST follow Ind AS turns on net worth, listing and group, which are not held, so nothing infers it.
--   (2) `clients.ind_as_from_fy`: the first financial year whose statements follow Ind AS ('2024-25'). Earlier years keep Division I. Present
--       if, and only if, the framework is Ind AS.
--   (3) `chart_of_accounts.ind_as_line`: which Division II line this account is shown on, where the CA has chosen one. NULL means the rule in
--       `domain/reporting/ind_as.py` decides or says that it cannot. The list below is that module's, and a test holds the two equal.
--   `schedule_iii_mapping` (Division I) is untouched: a company moving to Ind AS keeps both.
--
-- NO BACKFILL AND NO STORED ROW CHANGES. SAFE TO RE-RUN. Reversible: 868_..._rollback.sql.

BEGIN;

ALTER TABLE public.clients
    ADD COLUMN IF NOT EXISTS accounting_framework text,
    ADD COLUMN IF NOT EXISTS ind_as_from_fy       text;

ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_accounting_framework_is_known;
ALTER TABLE public.clients ADD CONSTRAINT clients_accounting_framework_is_known CHECK (
    accounting_framework IS NULL OR accounting_framework IN ('as', 'ind_as'));

-- The second half of the label must follow the first: '2026-28' has the shape of a financial year and is not one.
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_ind_as_year_goes_with_ind_as;
ALTER TABLE public.clients ADD CONSTRAINT clients_ind_as_year_goes_with_ind_as CHECK (
    CASE
        WHEN accounting_framework IS DISTINCT FROM 'ind_as' THEN ind_as_from_fy IS NULL
        -- A CASE and not an AND: the digits are read as numbers only once the shape is known to be right.
        WHEN ind_as_from_fy ~ '^20[0-9]{2}-[0-9]{2}$'
            THEN substr(ind_as_from_fy, 6, 2)::int = (substr(ind_as_from_fy, 1, 4)::int + 1) % 100
        ELSE false
    END);

COMMENT ON COLUMN public.clients.accounting_framework IS
    'Which standards this company''s statements follow, as its CA states: as (Accounting Standards, Schedule III Division I) or ind_as (Ind AS, Division II). NULL: not stated. Never inferred.';
COMMENT ON COLUMN public.clients.ind_as_from_fy IS
    'The first financial year whose statements follow Ind AS, for example 2024-25. Present only where accounting_framework is ind_as.';

ALTER TABLE public.chart_of_accounts ADD COLUMN IF NOT EXISTS ind_as_line text;

ALTER TABLE public.chart_of_accounts DROP CONSTRAINT IF EXISTS chart_of_accounts_ind_as_line_is_known;
ALTER TABLE public.chart_of_accounts ADD CONSTRAINT chart_of_accounts_ind_as_line_is_known CHECK (
    ind_as_line IS NULL OR ind_as_line IN (
        'property_plant_and_equipment', 'capital_work_in_progress', 'investment_property', 'goodwill',
        'other_intangible_assets', 'intangible_assets_under_development', 'biological_assets', 'non_current_investments',
        'non_current_trade_receivables', 'non_current_loans', 'other_non_current_financial_assets', 'deferred_tax_assets',
        'other_non_current_assets', 'inventories', 'current_investments', 'trade_receivables',
        'cash_and_cash_equivalents', 'other_bank_balances', 'current_loans', 'other_current_financial_assets',
        'current_tax_assets', 'other_current_assets', 'equity_share_capital', 'other_equity',
        'non_current_borrowings', 'non_current_lease_liabilities', 'non_current_trade_payables', 'other_non_current_financial_liabilities',
        'non_current_provisions', 'deferred_tax_liabilities', 'other_non_current_liabilities', 'current_borrowings',
        'current_lease_liabilities', 'trade_payables', 'other_current_financial_liabilities', 'other_current_liabilities',
        'current_provisions', 'current_tax_liabilities', 'revenue_from_operations', 'other_income',
        'cost_of_materials_consumed', 'purchases_of_stock_in_trade', 'changes_in_inventories', 'employee_benefits_expense',
        'finance_costs', 'depreciation_and_amortization', 'other_expenses', 'exceptional_items',
        'current_tax', 'deferred_tax', 'discontinued_operations', 'discontinued_operations_tax',
        'oci_not_reclassified', 'oci_not_reclassified_tax', 'oci_reclassified', 'oci_reclassified_tax'
    ));

COMMENT ON COLUMN public.chart_of_accounts.ind_as_line IS
    'The Schedule III Division II line this account is shown on where the CA has chosen one (codes of domain/reporting/ind_as.py). NULL: the rule decides, or says it cannot.';

COMMIT;
