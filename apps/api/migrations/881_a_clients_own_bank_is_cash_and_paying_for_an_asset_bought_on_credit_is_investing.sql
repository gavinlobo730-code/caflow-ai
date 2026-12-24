-- Migration 881: the cash flow statement counts a client's own bank ledger as cash, puts the payment for a fixed asset bought on credit
-- under investing, and sorts interest and dividends as AS 3 paragraph 30 asks (POST-A-784, POST-A-786, POST-A-787).
--
-- Derived from migration 867, the last definer of public.cash_flow_report
-- (`grep -ln "FUNCTION.*cash_flow_report" migrations/*.sql | sort | tail`). The Standard is stored:
-- docs/compliance/sources/accounting-standards/as-3-15-18-23-from-the-2021-rules.txt.
--
-- 1. WHICH LEDGERS ARE CASH (POST-A-784). The account carrying the system key 'bank' won outright, and the name or subtype was read only
--    on a chart where no account carried it. That key is stamped on ONE account of a firm: the shared "Bank Account" every new firm's
--    chart is given (POST-B-174). The product gives each client's bank account a ledger of its own ("HDFC Bank - 4821"), which carries no
--    key. So for a firm that signed up since the key was seeded, every client's own bank ledger, its Cash in Hand and its Petty Cash were
--    NOT cash: the statement showed nil opening and closing cash and nil movement beside a balance sheet holding the money. Now an Asset
--    account whose SUBTYPE says bank or cash is cash, always, which is the balance sheet's own rule for "Cash and cash equivalents"
--    (domain/reporting/schedule_iii.py; AS 3 paragraph 5.1: "Cash comprises cash on hand and demand deposits with banks"). The keyed
--    account is cash as before, and a NAME alone decides only on a chart nobody has keyed, as before.
--
-- 2. AN ASSET BOUGHT ON CREDIT (POST-A-786). A supplier's bill for a machine is booked, its cost is moved to the asset, and the supplier is
--    paid weeks later out of Trade Payables. The payment entry names no asset, so the cash was shown as operating, investing was nil, and
--    the indirect working was out by the machine's whole cost: the statement said it did not reconcile. Paragraph 15(a): "cash payments to
--    acquire fixed assets" are investing. The part of a bill that became an asset is now read from the ledger, and the same part of each
--    payment against that bill is investing. GST paid with an asset stays operating whether the asset was paid for at once or on credit:
--    the Standard does not say, it comes back through the GST return, and the screen says so.
--    What moved WITHOUT cash (paragraphs 20 and 40: an asset not paid for yet, interest added to a loan, a lender paying the dealer) is now
--    a line of the working, added up from the legs that are not operating, so the tie-out still compares two different sums.
--
-- 3. INTEREST, DIVIDENDS, INCOME TAX AND EXCHANGE (POST-A-787). Paragraph 30: for an enterprise that is not a financial one, interest paid
--    is financing, and interest and dividends received are investing. They were operating unless a loan stood in the same entry, and then
--    the tax withheld from the interest left the working out by that much. One entry's cash is now split between its legs (paragraph 10).
--    Income tax paid is disclosed inside operating (paragraph 34), and a foreign-currency bank balance restated at a new rate is on a line
--    of its own (paragraphs 25 and 27): `income_tax_paid_paise` and `exchange_effect_paise`.
--
-- WHAT MOVES. Opening cash, closing cash and the net change of a client whose ledgers were already counted as cash do not move by a paisa.
-- Cash moves between the three activities for a client that bought an asset on credit, paid GST with one, or paid or received interest. Read
-- on 24-12-2026 in production: one firm, its shared bank ledger unkeyed; its made-up company's 2025-26 and 2026-27 statements said they did
-- not reconcile, for the machine and the laptop it bought on credit in November 2025 and the interest added to its director's loan.
--
-- No table or column changes, and no report is stored: each statement is worked out when it is asked for. Idempotent.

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
    base AS (
        SELECT a.*,
               (a.type IN ('Revenue', 'Income')) AS is_income,
               (a.type = 'Expense')              AS is_expense,
               (a.type = 'Expense'
                AND lower(btrim(COALESCE(a.subtype, ''))) = 'depreciation') AS is_depreciation,
               -- resolver._resolve_bank: the keyed account, and every Asset account
               -- whose SUBTYPE says bank or cash, which is what the balance sheet
               -- calls cash; a NAME decides ONLY when no account carries the key.
               (COALESCE(a.system_key, '') = 'bank'
                OR (a.type = 'Asset'
                    AND (lower(COALESCE(a.subtype, '')) ~ 'bank|cash'
                         OR (NOT EXISTS (SELECT 1 FROM keyed_bank)
                             AND lower(a.name) ~ 'bank|cash')))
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
    cls AS (
        -- builders._funds_kind and builders._is_income_tax. Interest and dividends are told by the word, because the chart has no field
        -- for them: AS 3 paragraph 30 puts interest paid under financing, and interest and dividends received under investing, for an
        -- enterprise that is not a financial one. Interest on a late tax, and a bank's charges, are neither.
        SELECT b.*,
               CASE
                 WHEN b.is_bank OR b.type = 'Equity' OR COALESCE(b.system_key, '') <> '' THEN NULL
                 WHEN b.label ~ '\m(gst|cgst|sgst|igst|tds|tcs|cess|customs|duty|tax|taxes)\M|bank charge' THEN NULL
                 WHEN b.type = 'Expense'
                      AND (b.label ~ '\minterest\M' OR lower(COALESCE(b.subtype, '')) ~ 'finance cost|borrowing cost') THEN 'financing'
                 WHEN b.type = 'Liability' AND b.label ~ '\m(interest|dividends?)\M' THEN 'financing'
                 WHEN b.type IN ('Revenue', 'Income', 'Asset') AND b.label ~ '\m(interest|dividends?)\M' THEN 'investing'
               END AS funds,
               (b.type <> 'Equity'
                AND b.label ~ 'income[- ]tax|advance tax|self[- ]assessment tax|provision for tax|current tax'
                AND b.label !~ 'deferred|tds|tcs|deducted|collected') AS is_income_tax
          FROM (SELECT c.*, lower(c.name || ' ' || COALESCE(c.subtype, '')) AS label FROM base c) b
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
               c.funds,
               COALESCE(c.is_income_tax, false)  AS is_income_tax,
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
        -- Every amount below is credit less debit, so it is the cash that leg brought in.
        SELECT l.entry_id,
               COALESCE(SUM(CASE WHEN l.is_bank THEN l.debit_paise - l.credit_paise END), 0)::bigint AS cash,
               COALESCE(bool_or(l.is_leg AND l.funds IS NULL AND l.activity = 'investing'), false) AS has_investing,
               COALESCE(bool_or(l.is_leg AND l.funds IS NULL AND l.activity = 'financing'), false) AS has_financing,
               COALESCE(bool_or(l.is_leg AND l.funds IS NOT NULL), false)       AS has_funds,
               COALESCE(bool_or(l.is_leg AND l.acct_type = 'Equity'), false)    AS has_equity,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND l.is_pl), 0)::bigint                      AS profit,
               COALESCE(-SUM(l.amount) FILTER (WHERE l.is_leg AND l.is_depreciation), 0)::bigint           AS depreciation,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND l.is_pl AND l.funds IS NULL), 0)::bigint  AS plain_profit,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND NOT l.is_pl AND l.funds IS NULL
                                                AND l.activity = 'operating'), 0)::bigint                  AS working_capital,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND NOT l.is_pl
                                                AND (l.funds IS NOT NULL OR l.activity <> 'operating')), 0)::bigint AS other_legs,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND l.funds = 'financing'), 0)::bigint        AS interest_paid,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND l.funds = 'investing'), 0)::bigint        AS interest_received,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND l.is_income_tax), 0)::bigint              AS income_tax
          FROM (SELECT x.*, (x.is_line AND NOT x.is_bank) AS is_leg, (x.is_income OR x.is_expense) AS is_pl,
                       x.credit_paise - x.debit_paise AS amount
                  FROM ln x) l
         GROUP BY l.entry_id
    ),
    reval AS (
        -- The entries by which a foreign-currency BANK balance was restated at a rate, and their reversals. Cash held is worth more or
        -- less; none came in or went out. AS 3 paragraphs 25 and 27: shown on a line of its own, apart from the three activities.
        SELECT f.journal_entry_id AS entry_id FROM public.fx_revaluations f
         WHERE f.firm_id = p_firm AND f.client_id = p_client AND f.item_type = 'bank' AND f.journal_entry_id IS NOT NULL
        UNION
        SELECT f.reversal_entry_id FROM public.fx_revaluations f
         WHERE f.firm_id = p_firm AND f.client_id = p_client AND f.item_type = 'bank' AND f.reversal_entry_id IS NOT NULL
    ),
    ent2 AS (
        -- builders._split_cash, the first half. The entry's cash without its sign, and which activity its main part belongs to:
        -- investing beats financing, so disposal proceeds land in investing with the gain in them.
        SELECT e.*, abs(e.cash) AS size, sign(e.cash)::bigint AS dir,
               (r.entry_id IS NOT NULL) AS is_reval,
               CASE WHEN e.cash = 0 OR r.entry_id IS NOT NULL THEN NULL
                    WHEN e.has_investing THEN 'investing'
                    WHEN e.has_financing THEN 'financing' END AS main
          FROM ent e LEFT JOIN reval r ON r.entry_id = e.entry_id
    ),
    ent3 AS (
        -- The operating part: the legs that are neither fixed assets, funds nor interest, as far as they moved cash the way the entry
        -- did. GST paid with a machine, or a cost paid with an instalment's interest. A leg the other way (tax withheld, an amount still
        -- owed) moved no cash and takes none.
        SELECT e.*,
               CASE WHEN e.is_reval THEN 0
                    WHEN e.main IS NULL AND NOT e.has_funds THEN e.size
                    ELSE GREATEST(0, LEAST(e.size, e.dir * (e.working_capital
                                                            + CASE WHEN e.main IS NULL THEN e.plain_profit ELSE 0 END)))
               END AS op_size
          FROM ent2 e
    ),
    ent4 AS (
        SELECT e.*, CASE WHEN e.is_reval THEN 0 ELSE GREATEST(0, LEAST(e.size - e.op_size, e.dir * e.interest_paid)) END AS paid_size
          FROM ent3 e
    ),
    ent5 AS (
        SELECT e.*, CASE WHEN e.is_reval THEN 0
                         ELSE GREATEST(0, LEAST(e.size - e.op_size - e.paid_size, e.dir * e.interest_received)) END AS received_size
          FROM ent4 e
    ),
    -- What part of a purchase bill's price became a fixed asset, read from the ledger: the investing legs of the bill's own entry, and of
    -- the entry that moved its cost to an asset or to work in progress recorded from that bill. AS 3 paragraph 15(a): cash paid to acquire
    -- fixed assets is investing, and a supplier's bill is paid later than it is booked, out of Trade Payables.
    cap_entries AS (
        SELECT f.purchase_bill_id AS bill_id, f.journal_entry_id AS entry_id
          FROM public.fixed_assets f
         WHERE f.firm_id = p_firm AND f.client_id = p_client AND f.acquisition_mode = 'from_bill'
           AND f.purchase_bill_id IS NOT NULL AND f.journal_entry_id IS NOT NULL AND f.deleted_at IS NULL
        UNION
        SELECT w.purchase_bill_id, w.journal_entry_id
          FROM public.cwip_additions w
         WHERE w.firm_id = p_firm AND w.client_id = p_client AND w.acquisition_mode = 'from_bill'
           AND w.purchase_bill_id IS NOT NULL AND w.journal_entry_id IS NOT NULL AND w.deleted_at IS NULL
        UNION
        SELECT b.id, b.journal_entry_id
          FROM cls c
          JOIN public.journal_lines jl ON jl.account_id = c.id
          JOIN public.purchase_bills b ON b.journal_entry_id = jl.journal_entry_id
         WHERE c.activity = 'investing' AND c.funds IS NULL AND NOT c.is_bank
           AND b.firm_id = p_firm AND b.client_id = p_client
    ),
    cap AS MATERIALIZED (
        SELECT k.bill_id, jl.account_id, SUM(jl.debit_paise - jl.credit_paise) AS cost
          FROM cap_entries k
          JOIN public.journal_lines jl ON jl.journal_entry_id = k.entry_id
          JOIN cls c ON c.id = jl.account_id AND c.activity = 'investing' AND c.funds IS NULL AND NOT c.is_bank
         GROUP BY k.bill_id, jl.account_id
        HAVING SUM(jl.debit_paise - jl.credit_paise) > 0
    ),
    cap_bill AS (
        SELECT t.bill_id, GREATEST(COALESCE(b.total_paise, 0), t.cost) AS price
          FROM (SELECT bill_id, SUM(cost) AS cost FROM cap GROUP BY bill_id) t
          JOIN public.purchase_bills b ON b.id = t.bill_id
    ),
    settled AS (
        -- Both shapes a payment records its bills in: an allocation row for each, or the one bill named on the payment itself. A payment
        -- since reversed paid for nothing, and its entry and the reversal both stay operating. `amount_paise` holds the tax withheld at
        -- the payment, so with the discount it is what was taken off Trade Payables.
        SELECT p.journal_entry_id AS entry_id, a.purchase_bill_id AS bill_id, a.allocated_paise AS paise,
               GREATEST(p.amount_paise + COALESCE(p.discount_paise, 0),
                        SUM(a.allocated_paise) OVER (PARTITION BY p.id)) AS whole
          FROM public.purchase_payments p
          JOIN public.purchase_payment_allocations a ON a.purchase_payment_id = p.id AND NOT COALESCE(a.is_voided, false)
         WHERE p.firm_id = p_firm AND p.client_id = p_client AND NOT COALESCE(p.is_reversed, false)
        UNION ALL
        SELECT p.journal_entry_id, p.purchase_bill_id, 1, 1
          FROM public.purchase_payments p
         WHERE p.firm_id = p_firm AND p.client_id = p_client AND NOT COALESCE(p.is_reversed, false)
           AND p.purchase_bill_id IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM public.purchase_payment_allocations a
                            WHERE a.purchase_payment_id = p.id AND NOT COALESCE(a.is_voided, false))
    ),
    paid_for AS MATERIALIZED (
        -- builders._paid_for_assets: the bill's share of the payment, then the asset's share of the bill, in whole paise.
        SELECT e.entry_id, c.account_id,
               SUM(div(e.size::numeric * s.paise * c.cost, s.whole::numeric * b.price))::bigint AS paid
          FROM settled s
          JOIN cap_bill b ON b.bill_id = s.bill_id
          JOIN cap c      ON c.bill_id = s.bill_id
          JOIN ent5 e     ON e.entry_id = s.entry_id
         WHERE e.cash < 0 AND e.main IS NULL AND NOT e.has_funds AND NOT e.is_reval
           AND s.whole > 0 AND b.price > 0
         GROUP BY e.entry_id, c.account_id
    ),
    split AS (
        -- builders._split_cash, the second half: one row per entry, signed again. What is left after the operating part and the interest
        -- is the main part; an entry with none, which only an entry that does not balance can leave, keeps it in operating.
        SELECT e.*,
               e.dir * (e.op_size - COALESCE(p.paid, 0)
                        + CASE WHEN e.main IS NULL AND NOT e.is_reval
                               THEN e.size - e.op_size - e.paid_size - e.received_size ELSE 0 END) AS operating,
               e.dir * CASE WHEN e.main IS NOT NULL THEN e.size - e.op_size - e.paid_size - e.received_size ELSE 0 END AS main_cash,
               e.dir * e.paid_size     AS paid_cash,
               e.dir * e.received_size AS received_cash,
               CASE WHEN e.is_reval THEN e.cash ELSE 0 END AS exchange,
               COALESCE(p.paid, 0)     AS paid_for_assets
          FROM ent5 e
          LEFT JOIN (SELECT entry_id, SUM(paid)::bigint AS paid FROM paid_for GROUP BY entry_id) p ON p.entry_id = e.entry_id
    ),
    totals AS (
        SELECT COALESCE(SUM(cash), 0)      AS total_cash,
               COALESCE(SUM(operating), 0) AS operating_cash,
               COALESCE(SUM(CASE WHEN main = 'investing' THEN main_cash ELSE 0 END + received_cash - paid_for_assets), 0) AS investing_cash,
               COALESCE(SUM(CASE WHEN main = 'financing' THEN main_cash ELSE 0 END + paid_cash), 0) AS financing_cash,
               COALESCE(SUM(exchange), 0)  AS exchange_effect,
               COALESCE(SUM(dir * GREATEST(0, LEAST(op_size, dir * income_tax))), 0) AS income_tax_paid,
               COUNT(*) FILTER (WHERE cash = 0) AS non_cash_count
          FROM split
    ),
    nonop AS (
        -- Income and expense whose cash is under investing or financing: a gain or loss inside such an entry, and interest and dividends.
        SELECT COALESCE(SUM((e.profit - e.plain_profit) + CASE WHEN e.main IS NOT NULL THEN e.plain_profit ELSE 0 END), 0)
                 AS non_operating_pl
          FROM split e
         WHERE e.cash <> 0 AND NOT e.is_reval
    ),
    recon AS (
        -- A NON-CASH entry touching equity is skipped WHOLE — the year-end close,
        -- reserve transfers, or any other equity-only journal not tagged
        -- entry_type = 'Opening' above (migration 276). An OPENING entry never
        -- reaches here at all now — it was excluded from `ln` in full, cash legs
        -- included — so this guard is scoped to the case 276 fixed and no wider.
        --
        -- `other_items` is what AS 3 paragraph 20(b) and (c) adjusts for besides depreciation: a fixed asset or a loan that moved without
        -- cash (paragraph 40), and the cash paid for assets bought on credit. It is added up from the legs that are NOT operating, so
        -- the tie-out below still compares two different sums, and an entry that does not balance still fails it.
        SELECT COALESCE(SUM(e.profit), 0)          AS net_profit,
               COALESCE(SUM(e.depreciation), 0)    AS depreciation,
               COALESCE(SUM(e.working_capital), 0) AS working_capital,
               COALESCE(SUM(e.other_legs
                            + CASE WHEN e.cash <> 0 AND NOT e.is_reval
                                   THEN (e.profit - e.plain_profit) + CASE WHEN e.main IS NOT NULL THEN e.plain_profit ELSE 0 END
                                   ELSE 0 END
                            - (e.cash - e.operating) - e.depreciation), 0) AS other_items
          FROM split e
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
        -- builders._row_account: a part of an entry's cash is shown against the most material ledger of its own kind. Ties break on
        -- account_id DESC, matching Python. A leg is of one kind only (interest paid, interest or dividends received, or the entry's
        -- main part), so one pass over the lines finds all three.
        SELECT DISTINCT ON (l.entry_id, COALESCE(l.funds, 'main'))
               l.account_id,
               COALESCE(l.funds, e.main) AS activity,
               CASE l.funds WHEN 'financing' THEN e.paid_cash WHEN 'investing' THEN e.received_cash ELSE e.main_cash END AS cash
          FROM split e JOIN ln l ON l.entry_id = e.entry_id
         WHERE (e.main IS NOT NULL OR (e.has_funds AND e.cash <> 0 AND NOT e.is_reval))
           AND l.is_line AND NOT l.is_bank
           AND (l.funds IS NOT NULL OR l.activity = e.main)
         ORDER BY l.entry_id, COALESCE(l.funds, 'main'), (l.debit_paise + l.credit_paise) DESC, l.account_id DESC
    ),
    sect AS (
        SELECT t.activity, a.code,
               jsonb_build_object(
                 'account_id', t.account_id, 'account_code', a.code,
                 'account_name', a.name, 'account_type', a.type,
                 'account_subtype', a.subtype, 'amount_paise', t.amount
               ) AS row
          FROM (SELECT activity, account_id, SUM(cash) AS amount
                  FROM (SELECT account_id, activity, cash FROM attr
                        UNION ALL SELECT account_id, 'investing', -paid FROM paid_for) x
                 GROUP BY activity, account_id) t
          JOIN cls a ON a.id = t.account_id
         WHERE t.amount <> 0
    ),
    -- COLLATE "C" is byte order, which is what Python's list.sort() on the code
    -- string does. A locale collation would order differently.
    inv AS (SELECT COALESCE(jsonb_agg(row ORDER BY code COLLATE "C", (row->>'account_name') COLLATE "C"), '[]'::jsonb) AS lines
              FROM sect WHERE activity = 'investing'),
    fin AS (SELECT COALESCE(jsonb_agg(row ORDER BY code COLLATE "C", (row->>'account_name') COLLATE "C"), '[]'::jsonb) AS lines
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
            UNION ALL
            SELECT 4, jsonb_build_object(
                     'account_id', '__other__', 'account_code', '',
                     'account_name', 'Fixed assets, loans and interest not settled in cash', 'account_type', '',
                     'account_subtype', NULL, 'amount_paise', r.other_items)
              FROM recon r WHERE r.other_items <> 0
        ) x
    ),
    calc AS (
        SELECT t.*, n.non_operating_pl, r.net_profit, r.depreciation, r.working_capital, r.other_items,
               b.opening_cash, b.closing_cash,
               ((r.net_profit - n.non_operating_pl) + r.depreciation + r.working_capital + r.other_items)
                 = t.operating_cash                                          AS op_reconciles,
               t.operating_cash + t.investing_cash + t.financing_cash
                 + t.exchange_effect                                         AS net_change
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
        'exchange_effect_paise', c.exchange_effect,
        'income_tax_paid_paise', c.income_tax_paid,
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
            'other_items_paise',            c.other_items,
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
    'Migrations 277, 279, 434, 858, 867, 881.';

REVOKE EXECUTE ON FUNCTION public.cash_flow_report(uuid, uuid, date, date) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION public.cash_flow_report(uuid, uuid, date, date) FROM anon;
GRANT EXECUTE ON FUNCTION public.cash_flow_report(uuid, uuid, date, date)
    TO authenticated, service_role;

COMMIT;
