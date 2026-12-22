-- Migration 858 — two changes to public.cash_flow_report:
--   (1) it reads the ledger's lines once where it read them four times (POST-A-758). Same answer, less work;
--   (2) an intangible asset and an asset under construction are INVESTING, as AS 3 has them (POST-A-348). This one MOVES figures.
--
-- Derived from migration 434, the last definer of public.cash_flow_report
-- (`grep -ln "FUNCTION.*cash_flow_report" migrations/*.sql | sort | tail`).
--
-- WHY. Over the thirty days to 19-12-2026 this report's 95th percentile was 3.27 s against a 3 s target, for a ledger of about
-- 12,800 entries, while every other report was inside its own. Measured on 22-12-2026: the time is spent in this function and
-- not on the network (production's statement statistics give it a mean of 1.2 s and a largest of 7.9 s over 594 calls), it grows
-- in line with the ledger and not faster, the query is not compiled at run time (jit is off), and the same call on the same
-- ledger took 470 ms and then 63 ms a minute later, so what is left of the variation is how busy the small shared database is.
-- The function's own share is what this changes.
--
-- WHAT IT DID. `ln` holds one row per ledger line of the period, and four things then went back over all of it: the per-entry
-- totals, `nonop` (joined to them), `recon` (joined to them again) and `attr`, which also asked of each leg whether any other
-- leg of its entry shared the entry's activity. Two more reads of the journal gave the opening entries' cash and the bank
-- balances.
--
-- WHAT IT DOES NOW.
--   * `ent` works out every per-entry figure in its one pass (profit, depreciation, working capital beside the cash and the
--     flags), and `nonop` and `recon` add those up;
--   * `attr` starts from the few investing and financing entries and sorts the legs that share the entry's activity first, which
--     is the same choice without the second question;
--   * `bal` reads the bank accounts' lines once for both balances. An opening entry dated inside the window belongs to the
--     opening figure (434's rule), and "before the window, or an opening entry" says that in the filter.
-- Every rule of 277, 279 and 434 is carried forward: the caller checks, the classification, the exclusion of opening entries,
-- the whole-entry guard on equity, the tie-break and the ordering.
--
-- (2) WHAT WAS WRONG. An Asset ledger was investing only where its subtype said `fixed`, `investment` or `non-current`. The standard
-- chart's Intangible Assets (1506, subtype 'Intangible Asset') and Capital Work-in-Progress (1507) say none of them, so cash paid
-- for software or a building under construction was an OPERATING outflow, and a disposal of an intangible did not reconcile. AS 3
-- (Companies (Accounting Standards) Rules, 2021, stored) names them: paragraph 15(a), "cash payments to acquire fixed assets
-- (including intangibles). These payments include those relating to capitalized research and development costs and self-constructed
-- fixed assets", and 15(b) the receipts from disposing of them. The words by which the balance sheet puts a hand-typed subtype under
-- Property, Plant and Equipment ("plant", "machinery", "furniture", "building", "vehicle", "tangible") are added for the same
-- reason. "Work in progress" alone is not: goods in process are inventory.
-- WHAT MOVES. The statement of any period, past ones included, of a client whose ledger holds such an account: the cash moves from
-- operating to investing. Net change, opening cash and closing cash do not.
--
-- PROOF THAT NOTHING ELSE MOVED. tests/test_cash_flow_sql_parity_pg.py holds this function to the Python builder on every named
-- scenario and, from this change, on random ledgers with ties, opening entries and lines that do not balance. Before (2) was added
-- the old and new functions were run over 400 random ledgers and three windows each: 1,200 statements, none different.
--
-- No table or column changes. Idempotent.

BEGIN;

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
                   CASE WHEN lower(COALESCE(a.subtype, '')) ~ 'loan|borrow|long-term|long term|non-current|non current'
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
    'Migrations 277, 279, 434, 858.';

REVOKE EXECUTE ON FUNCTION public.cash_flow_report(uuid, uuid, date, date) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION public.cash_flow_report(uuid, uuid, date, date) FROM anon;
GRANT EXECUTE ON FUNCTION public.cash_flow_report(uuid, uuid, date, date)
    TO authenticated, service_role;

COMMIT;
