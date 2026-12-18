-- Rollback of migration 848: the check lists migration 520's spellings again. It is re-created NOT VALID, so an account already
-- mapped in the statute's words is not refused by the rollback itself; such a row then reads as not a caption to the classifier of
-- that day, and should be mapped again in the older spelling.

BEGIN;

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
        'Cash & Cash Equivalents',
        'Cost of Materials Consumed',
        'Deferred Tax Liability',
        'Depreciation & Amortisation',
        'Employee Benefit Expense',
        'Employee Benefits Expense',
        'Finance Costs',
        'Fixed Assets',
        'Intangible Fixed Assets',
        'Inventories',
        'Long Term Borrowings',
        'Long Term Investments',
        'Long-term Borrowings',
        'Long-term Investments',
        'Other Current Assets',
        'Other Current Liabilities',
        'Other Expenses',
        'Other Income',
        'Reserves & Surplus',
        'Revenue from Operations',
        'Share Capital',
        'Short Term Borrowings',
        'Short Term Loans & Advances',
        'Short-term Borrowings',
        'Short-term Loans & Advances',
        'Tangible Fixed Assets',
        'Tax Expense',
        'Trade Payables',
        'Trade Receivables'
        )) NOT VALID;
END $$;

COMMIT;
