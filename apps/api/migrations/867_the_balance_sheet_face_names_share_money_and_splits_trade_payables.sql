-- Migration 867: the balance sheet's face names share money and intangibles under development, and splits trade payables (POST-A-595).
--
-- WHAT THE LAW SAYS (read 23-12-2026 IST in the stored Schedule III, docs/compliance/sources/companies-act/
-- companies-act-2013-schedule-iii.txt, Division I, Part I)
--   * Under Shareholders' funds, "(c) Money received against share warrants"; then a heading of its own, "(2) Share application money
--     pending allotment"; and under Property, Plant and Equipment and Intangible assets, "(iv) Intangible assets under development".
--     The engine presented none of the three, so a CA could not map a ledger to them.
--   * "(b) Trade payables (A) total outstanding dues of micro enterprises and small enterprises; and (B) total outstanding dues of
--     creditors other than micro enterprises and small enterprises" (substituted by G.S.R. 679(E) of 4-9-2015). The statement showed
--     one figure.
--
-- WHAT THIS DOES
--   1. Re-creates the check on chart_of_accounts.schedule_iii_mapping with the three captions added and every spelling 855 accepts
--      kept. The list is domain.reporting.schedule_iii.accepted_stored_spellings() exactly, pinned by
--      tests/test_the_chart_mapping_check_lists_what_the_classifier_reads.py. A widening refuses no stored row.
--   2. `trade_payables_by_supplier_class(firm, client, dates)`: for each day asked for, what the client's bills dated on or before it
--      were still owed at the end of it, in three sums by the supplier's recorded MSMED class: micro or small, any other recorded
--      class, and no class recorded (with how many suppliers those are).
--   3. Calls the cash received for shares not yet issued a financing flow in `cash_flow_report`, however its ledger is typed (AS 3
--      paragraph 17(a)).
--
-- HOW A PAST DAY IS ANSWERED. A bill's `outstanding_paise` (migration 278) is what it is owed today. Everything that has settled it or
-- added to it since then carries a date, so the balance on an earlier day is today's with those later movements taken out again:
--      a payment                      its payment_date (against several bills by its allocations, or against one on its own row, where a
--                                     foreign payment relieved the bill at the rate it was booked at: amount + fx_adjustments)
--      a payment since reversed       off on its payment_date, back on the day its reversing entry is dated
--      a debit note to the supplier   debit_note_date, off the bill
--      a credit note from the supplier credit_note_date, on to the bill
--      a supplier's credit applied    the Indian day it was applied, off the bill
--   A bill's balance is never counted below nil: a bill settled beyond its amount is an advance, which is not a trade payable.
--   A draft or cancelled bill is not counted, and neither is an advance to a supplier. What the ledger holds beyond the bills is
--   named by the caller, which compares the two.
--
-- SECURITY INVOKER, and EXECUTE is revoked from PUBLIC, anon and authenticated and given to service_role alone: the API calls it with
-- its privileged client after asking whether the caller may see the client, and names the firm and the client itself. No table or
-- column changes and nothing is backfilled.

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
    -- And validated where every stored row already satisfies it, as 848 and 855 do: a clean database ends with the constraint VALID,
    -- and an older row that does not leaves it NOT VALID and still binding new values.
    BEGIN
        ALTER TABLE public.chart_of_accounts VALIDATE CONSTRAINT chart_of_accounts_schedule_iii_mapping_check;
    EXCEPTION WHEN check_violation THEN
        RAISE NOTICE 'chart_of_accounts_schedule_iii_mapping_check left NOT VALID: an older account holds a mapping that is not a caption';
    END;
END $$;

CREATE OR REPLACE FUNCTION public.trade_payables_by_supplier_class(
    p_firm   uuid,
    p_client uuid,
    p_dates  date[]
) RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, pg_catalog
AS $fn$
    WITH days AS (
        SELECT DISTINCT d AS as_of FROM unnest(p_dates) AS d WHERE d IS NOT NULL
    ), bills AS (
        SELECT b.id, b.bill_date, b.vendor_id, COALESCE(b.outstanding_paise, 0) AS owed_now,
               CASE WHEN v.msme_status IN ('micro', 'small') THEN 'msme'
                    WHEN v.msme_status IS NULL THEN 'unclassified'
                    ELSE 'others' END AS supplier_class
          FROM public.purchase_bills b
          LEFT JOIN public.vendors v ON v.id = b.vendor_id AND v.firm_id = p_firm AND v.client_id = p_client
         WHERE b.firm_id = p_firm AND b.client_id = p_client
           AND b.deleted_at IS NULL AND b.status NOT IN ('draft', 'cancelled')
    ), payments AS (
        SELECT p.id, p.payment_date, p.purchase_bill_id, p.amount_paise, COALESCE(p.is_reversed, false) AS is_reversed,
               CASE WHEN p.is_reversed THEN
                   (SELECT min(r.entry_date) FROM public.journal_entries r
                     WHERE r.reversal_of = p.journal_entry_id AND r.firm_id = p_firm AND r.client_id = p_client
                       AND r.is_posted AND r.deleted_at IS NULL) END AS reversed_on
          FROM public.purchase_payments p
         WHERE p.firm_id = p_firm AND p.client_id = p_client
    ), paid AS (
        -- What each payment took off each bill, in the two shapes a payment is recorded in.
        SELECT a.purchase_bill_id AS bill_id, p.payment_date, p.is_reversed, p.reversed_on, a.allocated_paise AS off_paise
          FROM payments p
          JOIN public.purchase_payment_allocations a ON a.purchase_payment_id = p.id
         WHERE p.is_reversed OR NOT COALESCE(a.is_voided, false)
        UNION ALL
        SELECT p.purchase_bill_id, p.payment_date, p.is_reversed, p.reversed_on,
               p.amount_paise + COALESCE((SELECT sum(x.base_delta_paise) FROM public.fx_adjustments x
                                           WHERE x.firm_id = p_firm AND x.client_id = p_client
                                             AND x.document_type = 'purchase_payment' AND x.document_id = p.id), 0)
          FROM payments p
         WHERE p.purchase_bill_id IS NOT NULL
    ), moved AS (
        -- Each dated movement of a bill's balance; `off_paise` is what it took OFF, so an addition is negative.
        SELECT bill_id, payment_date AS on_date, off_paise FROM paid WHERE NOT is_reversed OR reversed_on IS NOT NULL
        UNION ALL
        SELECT bill_id, reversed_on, -off_paise FROM paid WHERE is_reversed AND reversed_on IS NOT NULL
        UNION ALL
        SELECT a.purchase_bill_id, n.debit_note_date, a.allocated_paise
          FROM public.debit_note_allocations a
          JOIN public.debit_notes n ON n.id = a.debit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        SELECT a.purchase_bill_id, n.credit_note_date, -a.allocated_paise
          FROM public.purchase_credit_note_allocations a
          JOIN public.purchase_credit_notes n ON n.id = a.credit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        SELECT l.applied_to_id, (l.created_at AT TIME ZONE 'Asia/Kolkata')::date, -l.amount_paise
          FROM public.party_credit_ledger l
         WHERE l.firm_id = p_firm AND l.client_id = p_client
           AND l.kind = 'application' AND l.applied_to_type = 'purchase_bill'
    ), owed AS (
        SELECT d.as_of, b.supplier_class, b.vendor_id,
               GREATEST(b.owed_now + COALESCE(sum(m.off_paise) FILTER (WHERE m.on_date > d.as_of), 0), 0) AS owed_paise
          FROM days d
          JOIN bills b ON b.bill_date <= d.as_of
          LEFT JOIN moved m ON m.bill_id = b.id
         GROUP BY d.as_of, b.id, b.supplier_class, b.vendor_id, b.owed_now
    )
    SELECT COALESCE(jsonb_object_agg(as_of, answer), '{}'::jsonb)
      FROM (SELECT d.as_of, jsonb_build_object(
                       'msme_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'msme'), 0),
                       'others_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'others'), 0),
                       'unclassified_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'unclassified'), 0),
                       'unclassified_suppliers', count(DISTINCT o.vendor_id)
                                                 FILTER (WHERE o.supplier_class = 'unclassified' AND o.owed_paise > 0)) AS answer
              FROM days d LEFT JOIN owed o ON o.as_of = d.as_of
             GROUP BY d.as_of) AS each_day;
$fn$;

COMMENT ON FUNCTION public.trade_payables_by_supplier_class(uuid, uuid, date[]) IS
  'For each day: what a client''s bills were still owed at the end of it, by the supplier''s recorded MSMED class. Schedule III, '
  'Division I, Trade payables (A) and (B) (POST-A-595, migration 867).';

REVOKE ALL ON FUNCTION public.trade_payables_by_supplier_class(uuid, uuid, date[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.trade_payables_by_supplier_class(uuid, uuid, date[]) TO service_role;

-- The cash flow statement: money received for shares not yet issued is FINANCING, whichever side of the balance sheet its ledger is typed on.
-- AS 3 paragraph 17(a): "cash proceeds from issuing shares or other similar instruments" (stored, accounting-standards/
-- as-3-15-18-23-from-the-2021-rules.txt). An Equity ledger always was; a Liability one, which is how such a ledger is usually typed, was
-- operating. The body is 858's, the last to define the function, with those three words added to its one list and nothing else changed.
CREATE OR REPLACE FUNCTION public.cash_flow_report(
    p_firm   uuid,
    p_client uuid,
    p_start  date,
    p_end    date
) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = public, pg_catalog
AS $fn$
DECLARE
    v_my_firm  uuid;
    v_internal uuid;
    v_out      jsonb;
BEGIN
    -- Restates the RLS that SECURITY DEFINER bypasses. Transcribed from
    -- post_journal_atomic (migration 271) so the two cannot drift in what they
    -- consider an authorised caller.
    IF auth.uid() IS NOT NULL THEN
        v_my_firm := public.get_my_firm_id();

        IF v_my_firm IS NULL THEN
            RAISE EXCEPTION 'cash_flow_report: caller has no user record in this database'
                USING ERRCODE = '42501';
        END IF;

        IF p_firm IS DISTINCT FROM v_my_firm THEN
            RAISE EXCEPTION 'cash_flow_report: firm % is not the caller''s firm', p_firm
                USING ERRCODE = '42501';
        END IF;

        IF NOT public.can_access_client(p_client::text) THEN
            RAISE EXCEPTION 'cash_flow_report: client % is not assigned to the caller', p_client
                USING ERRCODE = '42501';
        END IF;

        -- The firm's own internal client is Partner-only (migration 073's pattern).
        v_internal := public.my_internal_client_id();
        IF v_internal IS NOT NULL
           AND p_client = v_internal
           AND COALESCE(public.get_my_role(), '') <> 'Partner' THEN
            RAISE EXCEPTION 'cash_flow_report: only a Partner may read the firm''s internal client'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    SELECT (
    WITH acct AS (
        -- Scoped exactly as sources._accounts: the firm's accounts, plus any shared
        -- account with a NULL client_id.
        SELECT c.id,
               COALESCE(c.account_code, '') AS code,
               COALESCE(c.account_name, '') AS name,
               COALESCE(c.account_type, '') AS type,
               c.account_subtype            AS subtype,
               c.system_account_key         AS system_key
          FROM public.chart_of_accounts c
         WHERE c.firm_id = p_firm
           AND (c.client_id = p_client OR c.client_id IS NULL)
    ),
    keyed_bank AS (SELECT 1 FROM acct WHERE system_key = 'bank' LIMIT 1),
    cls AS (
        SELECT a.*,
               (a.type IN ('Revenue', 'Income')) AS is_income,
               (a.type = 'Expense')              AS is_expense,
               (a.type = 'Expense'
                AND lower(btrim(COALESCE(a.subtype, ''))) = 'depreciation') AS is_depreciation,
               -- resolver._resolve_bank: the system key wins outright; the
               -- name/subtype fallback applies ONLY when no account carries the key.
               (a.system_key = 'bank'
                OR (NOT EXISTS (SELECT 1 FROM keyed_bank)
                    AND a.type = 'Asset'
                    AND lower(a.name || ' ' || COALESCE(a.subtype, '')) ~ 'bank|cash')
               ) AS is_bank,
               -- builders._classify_activity, in its own order.
               CASE
                 WHEN a.system_key IN ('ar', 'ap', 'gst_input', 'gst_output', 'gst_cgst',
                                       'gst_sgst', 'gst_igst', 'tds_payable', 'tds_receivable',
                                       'advance_customer', 'advance_vendor')
                   THEN 'operating'
                 WHEN a.type = 'Asset' THEN
                   CASE WHEN lower(COALESCE(a.subtype, '')) ~ 'fixed|investment|non-current|non current|intangible|goodwill|software|capital work|cwip|under construction|tangible|plant|machinery|furniture|building|vehicle'
                        THEN 'investing' ELSE 'operating' END
                 WHEN a.type = 'Equity' THEN 'financing'
                 WHEN a.type = 'Liability' THEN
                   CASE WHEN lower(COALESCE(a.subtype, '')) ~ 'loan|borrow|long-term|long term|non-current|non current|share application|application money|share warrant'
                        THEN 'financing' ELSE 'operating' END
                 ELSE 'operating'
               END AS activity
          FROM acct a
    ),
    ln AS (
        -- LEFT JOIN on lines: builders iterates ENTRIES, so an entry with no lines
        -- is still an entry with zero cash and still counts as non-cash excluded.
        --
        -- An OPENING entry (entry_type = 'Opening', or the auto-maintained
        -- family's own source_type = 'Opening' — services/opening_balance_
        -- service.py) is a POSITION, not a period FLOW, and is excluded here —
        -- whole, before any classification runs, never just an equity leg. See
        -- `opening_fold` below for where its bank legs go instead.
        SELECT je.id                             AS entry_id,
               jl.account_id,
               COALESCE(jl.debit_paise, 0)       AS debit_paise,
               COALESCE(jl.credit_paise, 0)      AS credit_paise,
               COALESCE(c.is_bank, false)        AS is_bank,
               COALESCE(c.activity, 'operating') AS activity,
               COALESCE(c.is_income, false)      AS is_income,
               COALESCE(c.is_expense, false)     AS is_expense,
               c.type                            AS acct_type,
               COALESCE(c.is_depreciation, false) AS is_depreciation,
               (jl.id IS NOT NULL)               AS is_line
          FROM public.journal_entries je
          LEFT JOIN public.journal_lines jl ON jl.journal_entry_id = je.id
          LEFT JOIN cls c ON c.id = jl.account_id
         WHERE je.firm_id = p_firm
           AND je.client_id = p_client
           AND je.is_posted
           AND je.deleted_at IS NULL
           AND je.entry_date BETWEEN p_start AND p_end
           AND je.entry_type <> 'Opening'
           AND COALESCE(je.source_type, '') <> 'Opening'
    ),
    ent AS (
        -- ONE pass over the lines, and everything later that is a sum comes from this one row per entry. Until migration 858
        -- `nonop` and `recon` each joined the lines back to their entries, which was two more passes over the whole ledger.
        SELECT l.entry_id,
               COALESCE(SUM(CASE WHEN l.is_bank THEN l.debit_paise - l.credit_paise END), 0)::bigint AS cash,
               COALESCE(bool_or(l.is_line AND NOT l.is_bank AND l.activity = 'investing'), false) AS has_investing,
               COALESCE(bool_or(l.is_line AND NOT l.is_bank AND l.activity = 'financing'), false) AS has_financing,
               COALESCE(bool_or(l.is_line AND NOT l.is_bank AND l.acct_type = 'Equity'), false)   AS has_equity,
               COALESCE(SUM(CASE WHEN l.is_line AND NOT l.is_bank AND (l.is_income OR l.is_expense)
                                 THEN l.credit_paise - l.debit_paise END), 0)::bigint AS profit,
               COALESCE(SUM(CASE WHEN l.is_line AND NOT l.is_bank AND l.is_depreciation
                                 THEN l.debit_paise - l.credit_paise END), 0)::bigint AS depreciation,
               COALESCE(SUM(CASE WHEN l.is_line AND NOT l.is_bank AND NOT (l.is_income OR l.is_expense)
                                  AND l.activity = 'operating'
                                 THEN l.credit_paise - l.debit_paise END), 0)::bigint AS working_capital
          FROM ln l
         GROUP BY l.entry_id
    ),
    ent2 AS (
        -- builders._activity_of_entry: investing beats financing beats operating,
        -- so disposal proceeds land in investing in full and the gain is not shown
        -- as operating cash. NULL where the entry moved no cash.
        SELECT e.*,
               CASE WHEN e.cash = 0      THEN NULL
                    WHEN e.has_investing THEN 'investing'
                    WHEN e.has_financing THEN 'financing'
                    ELSE 'operating' END AS activity
          FROM ent e
    ),
    totals AS (
        SELECT COALESCE(SUM(cash), 0)                                          AS total_cash,
               COALESCE(SUM(cash) FILTER (WHERE activity = 'operating'), 0)    AS operating_cash,
               COALESCE(SUM(cash) FILTER (WHERE activity = 'investing'), 0)    AS investing_cash,
               COALESCE(SUM(cash) FILTER (WHERE activity = 'financing'), 0)    AS financing_cash,
               COUNT(*) FILTER (WHERE cash = 0)                                AS non_cash_count
          FROM ent2
    ),
    nonop AS (
        -- Gain(+)/loss(−) recognised inside an investing or financing entry, so it
        -- can be stripped from operating profit rather than shown as operating cash.
        SELECT COALESCE(SUM(e.profit), 0) AS non_operating_pl
          FROM ent2 e
         WHERE e.activity IN ('investing', 'financing')
    ),
    recon AS (
        -- A NON-CASH entry touching equity is skipped WHOLE — the year-end close,
        -- reserve transfers, or any other equity-only journal not tagged
        -- entry_type = 'Opening' above (migration 276). An OPENING entry never
        -- reaches here at all now — it was excluded from `ln` in full, cash legs
        -- included — so this guard is scoped to the case 276 fixed and no wider.
        SELECT COALESCE(SUM(e.profit), 0)          AS net_profit,
               COALESCE(SUM(e.depreciation), 0)    AS depreciation,
               COALESCE(SUM(e.working_capital), 0) AS working_capital
          FROM ent2 e
         WHERE NOT (e.cash = 0 AND e.has_equity)
    ),
    -- Opening and closing cash are computed INDEPENDENTLY of the sections above, so
    -- the reconciliation stays a real check rather than a tautology
    -- (service._cash_balance): the bank accounts' own movement through a date. The
    -- cash legs of an OPENING entry dated INSIDE the window, which `ln` excluded,
    -- belong to the opening figure too (migration 434): they are a position brought
    -- forward, not a flow. Everything read here is dated on or before p_end, so
    -- "before the window, or an opening entry" is exactly that. The closing figure
    -- sums every bank leg through p_end and so already carries that cash.
    bal AS (
        SELECT COALESCE(SUM(jl.debit_paise - jl.credit_paise)
                        FILTER (WHERE je.entry_date < p_start
                                   OR je.entry_type = 'Opening'
                                   OR je.source_type = 'Opening'), 0)    AS opening_cash,
               COALESCE(SUM(jl.debit_paise - jl.credit_paise), 0)        AS closing_cash
          FROM public.journal_entries je
          JOIN public.journal_lines jl ON jl.journal_entry_id = je.id
          JOIN cls c ON c.id = jl.account_id AND c.is_bank
         WHERE je.firm_id = p_firm AND je.client_id = p_client
           AND je.is_posted AND je.deleted_at IS NULL
           AND je.entry_date <= p_end
    ),
    attr AS (
        -- builders._attribute: the entry's cash is shown against the most material
        -- counterpart account sharing the entry's activity — or any non-bank leg
        -- when none does. Ties break on account_id DESC, matching Python. Sorting
        -- the legs that share the activity FIRST says exactly that, and asks no
        -- second question of the lines ("does any other leg share it?") per leg.
        SELECT DISTINCT ON (l.entry_id) l.entry_id, l.account_id, e.activity, e.cash
          FROM ent2 e JOIN ln l ON l.entry_id = e.entry_id
         WHERE l.is_line AND NOT l.is_bank
           AND e.activity IN ('investing', 'financing')
         ORDER BY l.entry_id, (l.activity = e.activity) DESC,
                  (l.debit_paise + l.credit_paise) DESC, l.account_id DESC
    ),
    sect AS (
        SELECT t.activity, a.code,
               jsonb_build_object(
                 'account_id', t.account_id, 'account_code', a.code,
                 'account_name', a.name, 'account_type', a.type,
                 'account_subtype', a.subtype, 'amount_paise', t.amount
               ) AS row
          FROM (SELECT activity, account_id, SUM(cash) AS amount
                  FROM attr GROUP BY activity, account_id) t
          JOIN cls a ON a.id = t.account_id
         WHERE t.amount <> 0
    ),
    -- COLLATE "C" is byte order, which is what Python's list.sort() on the code
    -- string does. A locale collation would order differently.
    inv AS (SELECT COALESCE(jsonb_agg(row ORDER BY code COLLATE "C"), '[]'::jsonb) AS lines
              FROM sect WHERE activity = 'investing'),
    fin AS (SELECT COALESCE(jsonb_agg(row ORDER BY code COLLATE "C"), '[]'::jsonb) AS lines
              FROM sect WHERE activity = 'financing'),
    op_lines AS (
        SELECT jsonb_agg(x.row ORDER BY x.ord) AS lines FROM (
            SELECT 1 AS ord, jsonb_build_object(
                     'account_id', '__net_profit__', 'account_code', '',
                     'account_name', 'Net profit for the period', 'account_type', '',
                     'account_subtype', NULL, 'amount_paise', r.net_profit) AS row
              FROM recon r
            UNION ALL
            SELECT 2, jsonb_build_object(
                     'account_id', '__noncash__', 'account_code', '',
                     'account_name', 'Add back: depreciation & non-operating items',
                     'account_type', '', 'account_subtype', NULL,
                     'amount_paise', r.depreciation - n.non_operating_pl)
              FROM recon r, nonop n WHERE (r.depreciation - n.non_operating_pl) <> 0
            UNION ALL
            SELECT 3, jsonb_build_object(
                     'account_id', '__wc__', 'account_code', '',
                     'account_name', 'Changes in working capital', 'account_type', '',
                     'account_subtype', NULL, 'amount_paise', r.working_capital)
              FROM recon r WHERE r.working_capital <> 0
        ) x
    ),
    calc AS (
        SELECT t.*, n.non_operating_pl, r.net_profit, r.depreciation, r.working_capital,
               b.opening_cash, b.closing_cash,
               ((r.net_profit - n.non_operating_pl) + r.depreciation + r.working_capital)
                 = t.operating_cash                                          AS op_reconciles,
               t.operating_cash + t.investing_cash + t.financing_cash        AS net_change
          FROM totals t, nonop n, recon r, bal b
    )
    SELECT jsonb_build_object(
        'start_date', to_char(p_start, 'YYYY-MM-DD'),
        'end_date',   to_char(p_end,   'YYYY-MM-DD'),
        'operating',  jsonb_build_object('label', 'Cash from Operating Activities',
                                         'lines', o.lines, 'total_paise', c.operating_cash),
        'investing',  jsonb_build_object('label', 'Cash from Investing Activities',
                                         'lines', i.lines, 'total_paise', c.investing_cash),
        'financing',  jsonb_build_object('label', 'Cash from Financing Activities',
                                         'lines', f.lines, 'total_paise', c.financing_cash),
        'net_change_paise',   c.net_change,
        'opening_cash_paise', c.opening_cash,
        'closing_cash_paise', c.closing_cash,
        'reconciles', (c.net_change = c.total_cash)
                  AND ((c.closing_cash - c.opening_cash) = c.net_change)
                  AND c.op_reconciles,
        'non_cash_excluded_count', c.non_cash_count,
        'operating_reconciliation', jsonb_build_object(
            'net_profit_paise',             c.net_profit,
            'non_operating_adjust_paise',   -c.non_operating_pl,
            'depreciation_addback_paise',   c.depreciation,
            'working_capital_change_paise', c.working_capital,
            'net_cash_operating_paise',     c.operating_cash,
            'ties_out',                     c.op_reconciles
        )
    )
      FROM calc c, op_lines o, inv i, fin f
    ) INTO v_out;

    RETURN v_out;
END
$fn$;

COMMENT ON FUNCTION public.cash_flow_report(uuid, uuid, date, date) IS
    'AS-3 cash flow statement (indirect), computed in the database. SECURITY '
    'DEFINER with journal_entries/journal_lines RLS restated in the body — as '
    'INVOKER (migration 277) the per-row policy cascade over journal_lines hit '
    'the statement timeout and the report fell back to Python. An entry_type/'
    'source_type = ''Opening'' entry is excluded whole from every section and '
    'the reconciliation and counted in opening cash instead (migration 434) — '
    'it is a brought-forward POSITION, not a period flow, whatever legs it '
    'carries. The period''s lines are totalled in one pass (migration 858). '
    'Returns the same JSON shape as domain/reporting/builders.cash_flow, held '
    'identical to it by tests/test_cash_flow_sql_parity_pg.py. '
    'Migrations 277, 279, 434, 858, 867.';

REVOKE EXECUTE ON FUNCTION public.cash_flow_report(uuid, uuid, date, date) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION public.cash_flow_report(uuid, uuid, date, date) FROM anon;
GRANT EXECUTE ON FUNCTION public.cash_flow_report(uuid, uuid, date, date)
    TO authenticated, service_role;

COMMIT;
