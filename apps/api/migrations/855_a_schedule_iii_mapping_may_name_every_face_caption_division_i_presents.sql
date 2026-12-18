-- Migration 855: a Schedule III mapping may name every face caption Division I presents (POST-A-595).
--
-- WHAT THE LAW SAYS (read 18-12-2026 IST in the stored Schedule III, docs/compliance/sources/companies-act/
-- companies-act-2013-schedule-iii.txt, Division I, Part I and Part II)
--   The balance sheet presents, besides the captions migration 848 accepts, "Other Long-term liabilities" and "Long-term
--   provisions" under Non-current liabilities, "Short-term provisions" under Current liabilities, "Deferred tax assets (net)",
--   "Long-term loans and advances" and "Other non-current assets" under Non-current assets, and "Current investments" under
--   Current assets; the statement of profit and loss presents "Purchases of Stock-in-Trade" and "Changes in inventories of finished
--   goods, work-in-progress and Stock-in-Trade" among the expenses. The engine did not present them, so a CA could not map an
--   account to them and their balances sat on an "Other" line.
--
-- WHAT THIS DOES
--   Re-creates the check on chart_of_accounts.schedule_iii_mapping with the nine captions added, every spelling 848 accepts kept.
--   The list is domain.reporting.schedule_iii.accepted_stored_spellings() exactly, pinned by
--   tests/test_the_chart_mapping_check_lists_what_the_classifier_reads.py. NOT VALID, as 848: a widening refuses no stored row.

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
        'Finance Costs',
        'Finance costs',
        'Fixed Assets',
        'Intangible Fixed Assets',
        'Intangible assets',
        'Inventories',
        'Long Term Borrowings',
        'Long Term Investments',
        'Long-term Borrowings',
        'Long-term Investments',
        'Long-term borrowings',
        'Long-term loans and advances',
        'Long-term provisions',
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
    -- And validated where every stored row already satisfies it, as 848 does: a clean database ends with the constraint VALID
    -- (test_520's clean-database check), and an older row that does not leaves it NOT VALID and still binding new values.
    BEGIN
        ALTER TABLE public.chart_of_accounts VALIDATE CONSTRAINT chart_of_accounts_schedule_iii_mapping_check;
    EXCEPTION WHEN check_violation THEN
        RAISE NOTICE 'chart_of_accounts_schedule_iii_mapping_check left NOT VALID: an older account holds a mapping that is not a caption';
    END;
END $$;

COMMIT;
