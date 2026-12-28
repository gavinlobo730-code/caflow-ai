-- Migration 950: every ledger the product posts to by itself carries its key where one account is the answer (POST-B-174).
--
-- WHAT WAS WRONG
--   Migration 827 gave keys to eleven ledgers (what customers owe, what suppliers are owed, sales, stock and so on). Every other ledger a
--   posting needs was still looked for by its name alone: rename "Purchases" and every bill was refused; and the bank had no key on an
--   existing chart, because "%Bank%" also finds "Bank Charges". Two ledgers were never given to a firm that came after the migration that
--   made them: the two for exchange gains and losses (149). And stock lost or damaged was posted to the first ledger called a loss, which
--   on the standard chart is Loss on Asset Disposal, the loss on selling a machine.
--
-- WHAT THIS DOES
--   1. A firm-level chart with no exchange ledger, or no ledger for stock written off, is given it, at the lowest free code from the
--      standard chart's. Rows only; no balance moves.
--   2. Each ledger of `domain/accounting/control_accounts.ALL` is keyed on the account the kernel's own choice gives
--      (`domain/accounting/ledger_choice.py`): active, firm-level, of a type that could be that ledger, matching its name and none of the
--      words that say it is another's; one of its own type before another, and of several the one that carries the standard name exactly.
--      Where that leaves two, or where the same account is the answer to two questions, nothing is keyed and the product asks the CA
--      (Accounting, Account Groups). An account that has a key, and a key that has an account, are left alone.
--   A test holds the list below equal to the vocabulary, and holds that each key lands on the account the name found.
--
-- One transaction, data only. The rollback is a no-op and says why.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

WITH ledger(key, name, subtype, pattern, from_code, to_code) AS (
  VALUES ('stock_written_off', 'Stock Write-offs', 'Other Expense', '%Write%off%', 5421, 5499),
         ('fx_realized', 'Foreign Exchange Gain/Loss (Realized)', 'Finance Costs', '%Foreign Exchange%', 9910, 9919),
         ('fx_unrealized', 'Foreign Exchange Gain/Loss (Unrealized)', 'Finance Costs', '%Foreign Exchange%', 9920, 9929)
),
charted AS (
  SELECT DISTINCT firm_id FROM public.chart_of_accounts WHERE client_id IS NULL
),
missing AS (
  SELECT f.firm_id, l.*
    FROM charted f CROSS JOIN ledger l
   WHERE NOT EXISTS (SELECT 1 FROM public.chart_of_accounts c
                      WHERE c.firm_id = f.firm_id AND c.client_id IS NULL AND c.is_active
                        AND (c.system_account_key = l.key OR (c.system_account_key IS NULL AND c.account_name ILIKE l.pattern
                                                              AND c.account_type IN ('Revenue', 'Expense'))))
),
coded AS (
  SELECT m.*, (SELECT min(g)::text FROM generate_series(m.from_code, m.to_code) AS g
                WHERE NOT EXISTS (SELECT 1 FROM public.chart_of_accounts x WHERE x.firm_id = m.firm_id AND x.account_code = g::text)) AS code
    FROM missing m
)
INSERT INTO public.chart_of_accounts (firm_id, client_id, account_code, account_name, account_type, account_subtype, is_active, system_account_key)
SELECT firm_id, NULL::uuid, code, name, 'Expense', subtype, TRUE, key FROM coded WHERE code IS NOT NULL
ON CONFLICT DO NOTHING;

WITH ledger(key, pattern, name, kind, also, never) AS (
  VALUES ('ar', '%Trade Receivable%', 'Trade Receivables', 'Asset', ARRAY[]::text[], ARRAY[]::text[]),
         ('ap', '%Trade Payable%', 'Trade Payables', 'Liability', ARRAY[]::text[], ARRAY[]::text[]),
         ('bank', '%Bank%', 'Bank Account', 'Asset', ARRAY[]::text[], ARRAY[]::text[]),
         ('gst_input', '%GST Input%', 'GST Input Tax Credit', 'Asset', ARRAY[]::text[], ARRAY['%cgst%', '%sgst%', '%igst%']::text[]),
         ('gst_cess_input', '%Compensation Cess Input%', 'Compensation Cess Input Credit', 'Asset', ARRAY[]::text[], ARRAY[]::text[]),
         ('gst_cess_output', '%Compensation Cess Payable%', 'Compensation Cess Payable', 'Liability', ARRAY[]::text[], ARRAY[]::text[]),
         ('tds_receivable', '%TDS Receivable%', 'TDS Receivable', 'Asset', ARRAY[]::text[], ARRAY[]::text[]),
         ('inventory', '%Inventor%', 'Inventory', 'Asset', ARRAY[]::text[], ARRAY[]::text[]),
         ('cogs', '%Cost of Goods Sold%', 'Cost of Goods Sold', 'Expense', ARRAY[]::text[], ARRAY[]::text[]),
         ('revenue', '%Sales%', 'Sales Revenue', 'Revenue', ARRAY[]::text[], ARRAY['%return%']::text[]),
         ('round_off', '%Round Off%', 'Round Off', 'Expense', ARRAY[]::text[], ARRAY[]::text[]),
         ('gst_output', '%GST Output%', 'GST Output Tax Payable', 'Liability', ARRAY[]::text[], ARRAY['%cgst%', '%sgst%', '%igst%']::text[]),
         ('tds_payable', '%TDS Payable%', 'TDS Payable', 'Liability', ARRAY[]::text[], ARRAY['%salary%']::text[]),
         ('cash', '%Cash in Hand%', 'Cash in Hand', 'Asset', ARRAY[]::text[], ARRAY[]::text[]),
         ('opening_balance_equity', '%Opening Balance Equity%', 'Opening Balance Equity', 'Equity', ARRAY[]::text[], ARRAY[]::text[]),
         ('purchases', '%Purchase%', 'Purchases', 'Expense', ARRAY[]::text[], ARRAY['%return%']::text[]),
         ('general_expenses', '%Expense%', 'General Expenses', 'Expense', ARRAY[]::text[], ARRAY[]::text[]),
         ('depreciation_expense', '%Depreciation Expense%', 'Depreciation Expense', 'Expense', ARRAY[]::text[], ARRAY[]::text[]),
         ('bank_charges', '%Bank Charge%', 'Bank Charges', 'Expense', ARRAY[]::text[], ARRAY[]::text[]),
         ('bad_debts', '%Bad Debts%', 'Bad Debts', 'Expense', ARRAY[]::text[], ARRAY[]::text[]),
         ('discount_allowed', '%Discount Allowed%', 'Discount Allowed', 'Expense', ARRAY[]::text[], ARRAY[]::text[]),
         ('discount_received', '%Discount Received%', 'Discount Received', 'Revenue', ARRAY[]::text[], ARRAY[]::text[]),
         ('stock_written_off', '%Write%off%', 'Stock Write-offs', 'Expense', ARRAY[]::text[], ARRAY[]::text[]),
         ('other_income', '%Other Income%', 'Other Income', 'Revenue', ARRAY[]::text[], ARRAY[]::text[]),
         ('asset_disposal_profit', '%Profit on Asset Disposal%', 'Profit on Asset Disposal', 'Revenue', ARRAY[]::text[], ARRAY[]::text[]),
         ('asset_disposal_loss', '%Loss on Asset Disposal%', 'Loss on Asset Disposal', 'Expense', ARRAY[]::text[], ARRAY[]::text[]),
         ('asset_plant', '%Plant & Machinery%', 'Plant & Machinery', 'Asset', ARRAY[]::text[], ARRAY['%depreciation%', '%amortis%']::text[]),
         ('asset_furniture', '%Furniture & Fixtures%', 'Furniture & Fixtures', 'Asset', ARRAY[]::text[], ARRAY['%depreciation%', '%amortis%']::text[]),
         ('asset_computers', '%Computers & Software%', 'Computers & Software', 'Asset', ARRAY[]::text[], ARRAY['%depreciation%', '%amortis%']::text[]),
         ('asset_vehicles', '%Vehicles%', 'Vehicles', 'Asset', ARRAY[]::text[], ARRAY['%depreciation%', '%amortis%']::text[]),
         ('asset_building', '%Land & Building%', 'Land & Building', 'Asset', ARRAY[]::text[], ARRAY['%depreciation%', '%amortis%']::text[]),
         ('asset_intangible', '%Intangible Assets%', 'Intangible Assets', 'Asset', ARRAY[]::text[], ARRAY['%depreciation%', '%amortis%']::text[]),
         ('asset_office', '%Office Equipment%', 'Office Equipment', 'Asset', ARRAY[]::text[], ARRAY['%depreciation%', '%amortis%']::text[]),
         ('cwip', '%Capital Work-in-Progress%', 'Capital Work-in-Progress', 'Asset', ARRAY[]::text[], ARRAY[]::text[]),
         ('accumulated_depreciation', '%Accumulated Depreciation%', 'Accumulated Depreciation', 'Asset', ARRAY['Liability']::text[], ARRAY[]::text[]),
         ('accumulated_amortisation', '%Accumulated Amortisation%', 'Accumulated Amortisation', 'Asset', ARRAY['Liability']::text[], ARRAY[]::text[]),
         ('fx_realized', '%Foreign Exchange%', 'Foreign Exchange Gain/Loss (Realized)', 'Expense', ARRAY[]::text[], ARRAY[]::text[]),
         ('fx_unrealized', '%Foreign Exchange%', 'Foreign Exchange Gain/Loss (Unrealized)', 'Expense', ARRAY[]::text[], ARRAY[]::text[])
),
could_be AS (
  SELECT c.id, c.firm_id, l.key, lower(btrim(c.account_name)) = lower(l.name) AS named_so,
         (CASE WHEN c.account_type = 'Income' THEN 'Revenue' ELSE c.account_type END) = l.kind AS own_type
    FROM public.chart_of_accounts c
    JOIN ledger l ON c.account_name ILIKE l.pattern AND NOT (c.account_name ILIKE ANY (l.never))
                 AND (c.account_type = l.kind OR c.account_type = ANY (l.also)
                      OR (l.kind IN ('Revenue', 'Expense') AND c.account_type IN ('Revenue', 'Income', 'Expense')))
   WHERE c.is_active AND c.client_id IS NULL
),
of_type AS (
  SELECT b.* FROM could_be b
   WHERE b.own_type OR NOT EXISTS (SELECT 1 FROM could_be o WHERE o.firm_id = b.firm_id AND o.key = b.key AND o.own_type)
),
chosen AS (
  SELECT t.firm_id, t.key, CASE WHEN count(*) = 1 THEN min(t.id::text) WHEN count(*) FILTER (WHERE t.named_so) = 1
                                THEN min(t.id::text) FILTER (WHERE t.named_so) END::uuid AS id,
         bool_or(t.named_so) AS named_so
    FROM of_type t GROUP BY t.firm_id, t.key
)
UPDATE public.chart_of_accounts c
   SET system_account_key = h.key
  FROM chosen h
 WHERE c.id = h.id
   AND c.system_account_key IS NULL
   AND (h.named_so OR (SELECT count(*) FROM chosen o WHERE o.id = h.id) = 1)
   AND NOT EXISTS (SELECT 1 FROM chosen o WHERE o.id = h.id AND o.key <> h.key AND o.named_so)
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts k
                    WHERE k.firm_id = h.firm_id AND k.client_id IS NULL AND k.is_active AND k.system_account_key = h.key);

COMMIT;
