-- Migration 848: a Schedule III mapping may be stored in the statute's own words (POST-A-595).
--
-- WHY
--   Schedule III Division I, as stored in docs/compliance/sources/companies-act/companies-act-2013-schedule-iii.txt (the Companies
--   Act 2013 consolidated to 1-9-2026, read 30-11-2026 and 18-12-2026), writes its captions "Share capital", "Reserves and
--   surplus", "Deferred tax liabilities (Net)", "Trade payables", "Property, Plant and Equipment", "Intangible assets", "Capital
--   work-in-progress", "Non-current investments", "Trade receivables", "Cash and cash equivalents", "Short-term loans and
--   advances", "Revenue from operations", "Depreciation and amortisation expense" and so on. The product's captions were the
--   spellings of 11-09-2026, chosen before the text was read, and the code that follows this migration moves them to the text's.
--   chart_of_accounts.schedule_iii_mapping carries a CHECK (migration 520) listing exactly the spellings the classifier reads, so
--   the statute's spellings must be accepted before the code offers them.
--
-- WHAT THIS DOES
--   Re-creates chart_of_accounts_schedule_iii_mapping_check with every spelling it accepted before AND the statute's. Additive:
--   every value stored today stays valid and keeps its meaning (the code reads each older spelling as an alias of the statute's),
--   and the list is pinned to domain.reporting.schedule_iii.accepted_stored_spellings() by
--   tests/test_the_chart_mapping_check_lists_what_the_classifier_reads.py. The migration merges alone; the code that writes the new
--   spellings ships after it has applied.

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
        'Cost of Materials Consumed',
        'Cost of materials consumed',
        'Deferred Tax Liability',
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
        'Non-current investments',
        'Other Current Assets',
        'Other Current Liabilities',
        'Other Expenses',
        'Other Income',
        'Other current assets',
        'Other current liabilities',
        'Other expenses',
        'Other income',
        'Property, Plant and Equipment',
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
