-- Migration 916: an account may be mapped to "Exceptional items" (POST-C-151).
--
-- The Division I statement of profit and loss (Companies Act 2013, Schedule III, Part II) shows "Exceptional items" below the profit
-- before them. A CA had no caption to put one on, so it stayed inside other expenses or other income. The caption joins the list of
-- migration 867, one name longer. It ships with the code that reads it: this list and the classifier's are held to be the same.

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

COMMIT;
