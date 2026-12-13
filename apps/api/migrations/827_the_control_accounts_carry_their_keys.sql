-- Migration 827: the control accounts carry their keys where exactly one account is the answer (POST-B-174).
--
-- WHAT WAS WRONG
--   The posting kernel finds the receivable, payable, bank, GST, stock and sales ledgers by `system_account_key` first and by a name
--   pattern only for a chart nobody has keyed (services/phase2_journal_service._find_account). The standard chart a firm gets when it
--   onboards seeded only the payroll keys, and migration 092 stamped only some accounts, so for most firms every posting fell back
--   to the name: a CA who renamed "Trade Receivables" stopped every sale.
--
-- WHAT THIS DOES
--   Stamps each control key (domain/accounting/control_accounts.py is the vocabulary, and a test holds this list equal to it) on an
--   account ONLY where exactly one ACTIVE FIRM-LEVEL account of the firm matches the pattern the kernel has always searched with
--   and it is of the key's own account type, no active client-level account of the firm matches it, the account carries no key yet, it
--   matches no other control pattern, and no account of the firm already carries that key. That is migration 640's rule for the
--   payroll ledgers. On those terms the key finds exactly the account the name already found, so no firm is moved onto a different
--   ledger; anything less certain is left unkeyed and found by its name as before.
--
-- One transaction, data only. No table, function, policy, grant or index. The rollback is deliberately a no-op (it says why).

BEGIN;

WITH ledger(key, pattern, kind) AS (
  VALUES ('ar',              '%Trade Receivable%',          'Asset'),
         ('ap',              '%Trade Payable%',             'Liability'),
         ('bank',            '%Bank%',                      'Asset'),
         ('gst_input',       '%GST Input%',                 'Asset'),
         ('gst_cess_input',  '%Compensation Cess Input%',   'Asset'),
         ('gst_cess_output', '%Compensation Cess Payable%', 'Liability'),
         ('tds_receivable',  '%TDS Receivable%',            'Asset'),
         ('inventory',       '%Inventor%',                  'Asset'),
         ('cogs',            '%Cost of Goods Sold%',        'Expense'),
         ('revenue',         '%Sales%',                     'Revenue'),
         ('round_off',       '%Round Off%',                 'Expense')
),
-- Matched by the pattern alone, whatever the account's type, because the kernel's name lookup does not ask the type: the one
-- match must then also be of the key's own type, or nothing is stamped (a "Trade Receivables Written Off" expense beside the
-- receivable is two matches, and stays unkeyed).
matches AS (
  SELECT c.id, c.firm_id, c.client_id, c.account_type, l.key, l.kind
    FROM public.chart_of_accounts c
    JOIN ledger l ON c.account_name ILIKE l.pattern
   WHERE c.is_active
),
sole AS (
  SELECT m.firm_id, m.key, min(m.id::text)::uuid AS id
    FROM matches m
   GROUP BY m.firm_id, m.key
  HAVING count(*) FILTER (WHERE m.client_id IS NULL) = 1
     AND count(*) FILTER (WHERE m.client_id IS NOT NULL) = 0
     AND bool_and(m.account_type = m.kind)
)
UPDATE public.chart_of_accounts c
     SET system_account_key = s.key
    FROM sole s
   WHERE c.id = s.id
     AND c.client_id IS NULL
     AND c.system_account_key IS NULL
     AND (SELECT count(*) FROM matches m WHERE m.id = c.id) = 1
     AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts k
                      WHERE k.firm_id = s.firm_id AND k.system_account_key = s.key);

COMMIT;
