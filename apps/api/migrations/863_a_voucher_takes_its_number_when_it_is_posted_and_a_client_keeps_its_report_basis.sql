-- Migration 863: a voucher takes its number when it is posted, and a client keeps the basis its reports open on
-- (ledger POST-B-178 and POST-B-187; the owner's decisions of 29-11-2026 and 1-12-2026).
--
-- WHAT WAS MISSING
--   (1) A journal, payment, receipt, contra or bank entry had no number of its own. A manual journal's reference is random
--   (MJ-<8 hex>) and a bank entry's is the bank line's id, so nobody could cite "journal 47" or show an auditor an unbroken series.
--   (2) The trial balance, the profit and loss and the balance sheet always opened on accrual, whatever the client keeps.
--
-- WHAT THIS DOES
--   (1) `journal_entries` gains `voucher_no` ("JV/26-27/0047") with the series and the running number behind it. A trigger gives it
--   at the moment an entry becomes posted, whichever function posts it, from the next number of its series: one series per client,
--   financial year and kind (JV journal, PV payment, RV receipt, CV contra).
--     * No number: a sales invoice, a purchase bill and the four notes (with the stock entry that goes with each), which are cited by the
--       document's own number, and an opening entry. A draft has none until it is posted.
--     * ONE AT A TIME: the series is locked for the rest of the transaction before the last number is read, so two postings cannot
--       read the same one, and a posting that fails gives its number back. The unique index is the backstop.
--     * A posted entry keeps its number. An allowed correction that moves it to another year, or changes its kind, takes the next
--       number of the series it moved to, and the edit log keeps both. A deleted entry keeps its row and its number, so a number is
--       not handed out twice.
--     * NO BACKFILL: an entry posted before this has none, and still none after a correction.
--     * Nobody else writes it: whatever a caller puts in the three columns is replaced.
--   `reference_no` is untouched: it stays the posting kernel's dedupe key and the bank posting's.
--   `public.day_book_page` and `public.account_ledger_page` give each entry's `voucher_no` (the bodies are migrations 821's and 400's, the
--   last definitions, with only that).
--   (2) `clients.report_basis`: 'accrual' or 'cash'. NULL is no choice made and reads as accrual.
--
-- SAFE TO RE-RUN. No stored row changes. Reversible: 863_..._rollback.sql.

BEGIN;

ALTER TABLE public.journal_entries
    ADD COLUMN IF NOT EXISTS voucher_no     text,
    ADD COLUMN IF NOT EXISTS voucher_series text,
    ADD COLUMN IF NOT EXISTS voucher_seq    integer;

ALTER TABLE public.journal_entries DROP CONSTRAINT IF EXISTS journal_entries_voucher_number_is_whole;
ALTER TABLE public.journal_entries ADD CONSTRAINT journal_entries_voucher_number_is_whole CHECK (
    (voucher_no IS NULL AND voucher_series IS NULL AND voucher_seq IS NULL)
    OR (voucher_no IS NOT NULL AND voucher_series IS NOT NULL AND voucher_seq IS NOT NULL AND voucher_seq > 0)
) NOT VALID;
ALTER TABLE public.journal_entries VALIDATE CONSTRAINT journal_entries_voucher_number_is_whole;

CREATE UNIQUE INDEX IF NOT EXISTS uq_journal_entries_voucher_number
    ON public.journal_entries (client_id, voucher_series, voucher_seq) WHERE voucher_seq IS NOT NULL;

COMMENT ON COLUMN public.journal_entries.voucher_no IS
    'The running number a journal, payment, receipt or contra took when it was posted, e.g. JV/26-27/0047: one series per client, '
    'financial year and kind. Given by a trigger and by nothing else. NULL: a draft, an entry cited by its document''s own number, '
    'an opening entry, or one posted before migration 863.';
COMMENT ON COLUMN public.journal_entries.voucher_series IS 'The series voucher_no belongs to, e.g. JV/26-27 (migration 863).';
COMMENT ON COLUMN public.journal_entries.voucher_seq IS 'The place of voucher_no in its series, from 1 (migration 863).';

CREATE OR REPLACE FUNCTION public.voucher_series_of(p_entry_type text, p_source_type text, p_entry_date date)
RETURNS text
LANGUAGE sql
IMMUTABLE
SET search_path = public, pg_temp
AS $$
    SELECT kind.prefix || '/' || lpad((fy.starts % 100)::text, 2, '0') || '-' || lpad(((fy.starts + 1) % 100)::text, 2, '0')
      -- A sale or a purchase typed by hand has no document behind it: it is a journal, like the rest.
      FROM (SELECT CASE p_entry_type WHEN 'Payment' THEN 'PV' WHEN 'Receipt' THEN 'RV' WHEN 'Contra' THEN 'CV'
                                     WHEN 'Opening' THEN NULL ELSE 'JV' END AS prefix) kind,
           -- The financial year runs from 1 April.
           (SELECT extract(year FROM p_entry_date)::int - (extract(month FROM p_entry_date) < 4)::int AS starts) fy
     WHERE kind.prefix IS NOT NULL
       AND COALESCE(p_source_type, '') NOT IN ('sales_invoice', 'credit_note', 'sales_debit_note',
                                               'purchase_bill', 'debit_note', 'purchase_credit_note');
$$;

COMMENT ON FUNCTION public.voucher_series_of(text, text, date) IS
    'The voucher series an entry belongs to (JV/26-27), or NULL for one that takes no voucher number. Migration 863.';

CREATE OR REPLACE FUNCTION public.journal_entry_takes_its_voucher_number()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_series text;
    v_seq    integer;
BEGIN
    v_series := CASE WHEN NEW.is_posted THEN public.voucher_series_of(NEW.entry_type, NEW.source_type, NEW.entry_date) END;

    IF TG_OP = 'UPDATE' AND OLD.is_posted THEN
        -- Already posted: it keeps what it has (nothing, for one posted before this migration) while it stays in its series.
        IF OLD.voucher_series IS NULL OR OLD.voucher_series IS NOT DISTINCT FROM v_series THEN
            NEW.voucher_no     := OLD.voucher_no;
            NEW.voucher_series := OLD.voucher_series;
            NEW.voucher_seq    := OLD.voucher_seq;
            RETURN NEW;
        END IF;
    END IF;

    NEW.voucher_no     := NULL;
    NEW.voucher_series := NULL;
    NEW.voucher_seq    := NULL;
    IF v_series IS NULL THEN
        RETURN NEW;
    END IF;

    -- Held to the end of the transaction. The next statement reads what the posting before this one committed.
    PERFORM pg_advisory_xact_lock(hashtextextended('voucher number|' || NEW.client_id::text || '|' || v_series, 0));
    SELECT COALESCE(max(je.voucher_seq), 0) + 1 INTO v_seq
      FROM public.journal_entries je
     WHERE je.client_id = NEW.client_id AND je.voucher_series = v_series AND je.voucher_seq IS NOT NULL;

    NEW.voucher_series := v_series;
    NEW.voucher_seq    := v_seq;
    NEW.voucher_no     := v_series || '/' || lpad(v_seq::text, greatest(4, length(v_seq::text)), '0');
    RETURN NEW;
END;
$$;

COMMENT ON FUNCTION public.journal_entry_takes_its_voucher_number() IS
    'Trigger on journal_entries: gives a posted entry the next number of its series, one posting at a time. SECURITY DEFINER because '
    'the last number is a fact about the whole series, whoever is posting. Migration 863.';

REVOKE ALL ON FUNCTION public.journal_entry_takes_its_voucher_number() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.voucher_series_of(text, text, date) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.voucher_series_of(text, text, date) TO authenticated, service_role;

-- Named to fire after trg_journal_immutability and trg_journal_updated_at: triggers of one kind fire in the order of their names, and the
-- immutability check compares the row a caller sent with the row that was there.
DROP TRIGGER IF EXISTS trg_journal_voucher_number ON public.journal_entries;
CREATE TRIGGER trg_journal_voucher_number
    BEFORE INSERT OR UPDATE ON public.journal_entries
    FOR EACH ROW EXECUTE FUNCTION public.journal_entry_takes_its_voucher_number();

CREATE OR REPLACE FUNCTION public.day_book_page(
    p_firm         uuid,
    p_client       uuid,
    p_start        date,
    p_end          date,
    p_newest_first boolean DEFAULT false,
    p_limit        integer DEFAULT 100,
    p_offset       integer DEFAULT 0,
    p_source       text    DEFAULT NULL
) RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_limit   integer := LEAST(GREATEST(COALESCE(p_limit, 100), 1), 1000);
    v_offset  integer := GREATEST(COALESCE(p_offset, 0), 0);
    v_newest  boolean := COALESCE(p_newest_first, false);
    v_result  jsonb;
BEGIN
    WITH window_all AS (
        -- The only scan: every posted, live entry of the client in the window, with its lines summed here and never shipped.
        SELECT je.id                                      AS entry_id,
               je.entry_date                              AS entry_date,
               je.reference_no                            AS reference_no,
               je.voucher_no                              AS voucher_no,
               je.narration                               AS narration,
               je.entry_type                              AS entry_type,
               je.source_type                             AS source_type,
               je.source_id                               AS source_id,
               COALESCE(SUM(jl.debit_paise), 0)::bigint   AS debit_paise,
               COALESCE(SUM(jl.credit_paise), 0)::bigint  AS credit_paise,
               ROW_NUMBER() OVER (
                   ORDER BY je.entry_date,
                            COALESCE((je.created_at AT TIME ZONE 'UTC')::text, '') COLLATE "C",
                            je.id
               ) AS seq
          FROM public.journal_entries je
          LEFT JOIN public.journal_lines jl ON jl.journal_entry_id = je.id
         WHERE je.firm_id   = p_firm
           AND je.client_id = p_client
           AND je.is_posted
           AND je.deleted_at IS NULL
           AND (p_start IS NULL OR je.entry_date >= p_start)
           AND (p_end   IS NULL OR je.entry_date <= p_end)
         GROUP BY je.id
    ),
    -- The entries listed and added up: every one, or those that came from the one kind of document asked for. The order
    -- (`seq`) is the whole window's, so an entry keeps its place whichever kind is asked for.
    window_entries AS (
        SELECT * FROM window_all
         WHERE p_source IS NULL OR source_type = p_source
    ),
    -- Over the WHOLE window (of the kind asked for), never the page.
    totals AS (
        SELECT COALESCE(SUM(debit_paise), 0)::bigint  AS total_debit_paise,
               COALESCE(SUM(credit_paise), 0)::bigint AS total_credit_paise,
               COUNT(*)::bigint                       AS total_entries
          FROM window_entries
    ),
    sources AS (
        SELECT COALESCE(jsonb_agg(
                   jsonb_build_object('source_type', to_jsonb(s.source_type), 'entries', s.entries)
                   ORDER BY (s.source_type IS NULL), s.source_type COLLATE "C"
               ), '[]'::jsonb) AS sources
          -- Every kind of document in the window, whichever kind is asked for, so the choice of kind can always be offered.
          FROM (SELECT source_type, COUNT(*)::bigint AS entries
                  FROM window_all GROUP BY source_type) s
    ),
    page AS (
        SELECT * FROM window_entries
         ORDER BY (CASE WHEN v_newest THEN -seq ELSE seq END)
         OFFSET v_offset LIMIT v_limit
    ),
    page_json AS (
        SELECT COALESCE(jsonb_agg(
                   jsonb_build_object(
                       'entry_id',     p.entry_id,
                       'entry_date',   to_char(p.entry_date, 'YYYY-MM-DD'),
                       'reference_no', to_jsonb(p.reference_no),
                       'voucher_no',   to_jsonb(p.voucher_no),
                       'narration',    to_jsonb(p.narration),
                       'entry_type',   to_jsonb(p.entry_type),
                       -- Both keys are ALWAYS present and JSON null where the entry carries none, as on the ledger: an
                       -- entry posted before its path stamped a source is a real answer the screen renders as "no document".
                       'source_type',  to_jsonb(p.source_type),
                       'source_id',    to_jsonb(p.source_id),
                       'debit_paise',  p.debit_paise,
                       'credit_paise', p.credit_paise
                   )
                   ORDER BY (CASE WHEN v_newest THEN -p.seq ELSE p.seq END)
               ), '[]'::jsonb) AS entries
          FROM page p
    )
    SELECT jsonb_build_object(
               'start_date',         to_char(p_start, 'YYYY-MM-DD'),
               'end_date',           to_char(p_end, 'YYYY-MM-DD'),
               'entries',            pj.entries,
               'total_entries',      t.total_entries,
               'total_debit_paise',  t.total_debit_paise,
               'total_credit_paise', t.total_credit_paise,
               'sources',            s.sources,
               'source',             to_jsonb(p_source),
               'newest_first',       v_newest,
               'limit',              v_limit,
               'offset',             v_offset
           )
      INTO v_result
      FROM totals t, sources s, page_json pj;

    RETURN v_result;
END;
$$;

COMMENT ON FUNCTION public.day_book_page(uuid, uuid, date, date, boolean, integer, integer, text) IS
    'One page of the Day Book: the POSTED, live entries of one client in a window, each with its debit and credit totals summed '
    'in the database, plus the whole window''s entry count, totals and the documents the entries came from. Same JSON shape as '
    'domain/reporting/builders.day_book, which is kept as the no-database twin and held identical to this by '
    'tests/test_day_book_sql_parity_pg.py. p_source, when given, lists and adds up only the entries that came from that kind of '
    'document, while sources still counts every kind in the window. SECURITY INVOKER, read-only: row security covers both '
    'tables. Migrations 517, 821 and 863.';

-- The ledger of one account: migration 400's body with `voucher_no` on the scan and on each row.
CREATE OR REPLACE FUNCTION public.account_ledger_page(
    p_firm    uuid,
    p_client  uuid,
    p_account uuid,
    p_start   date,
    p_end     date,
    p_limit   integer DEFAULT 100,
    p_offset  integer DEFAULT 0
) RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_limit   integer := LEAST(GREATEST(COALESCE(p_limit, 100), 1), 1000);
    v_offset  integer := GREATEST(COALESCE(p_offset, 0), 0);
    v_account record;
    v_result  jsonb;
BEGIN
    SELECT id, account_code, account_name, account_type
      INTO v_account
      FROM public.chart_of_accounts
     WHERE id = p_account
     LIMIT 1;

    WITH hits AS (
        -- Every posted line for this account, in the ledger's canonical order.
        -- This is the only scan, and it is the one the 44 ms measurement covers.
        SELECT je.id           AS entry_id,
               je.entry_date   AS entry_date,
               je.reference_no AS reference_no,
               je.voucher_no   AS voucher_no,
               je.narration    AS narration,
               je.source_type  AS source_type,
               je.source_id    AS source_id,
               jl.debit_paise  AS debit_paise,
               jl.credit_paise AS credit_paise,
               jl.txn_currency AS txn_currency,
               jl.txn_debit        AS txn_debit,
               jl.txn_credit       AS txn_credit,
               jl.exchange_rate    AS exchange_rate,
               ROW_NUMBER() OVER (
                   ORDER BY je.entry_date, COALESCE(je.created_at::text, ''), je.id
               ) AS seq,
               SUM(jl.debit_paise - jl.credit_paise) OVER (
                   ORDER BY je.entry_date, COALESCE(je.created_at::text, ''), je.id
                   ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
               ) AS running_balance_paise
          FROM public.journal_entries je
          JOIN public.journal_lines  jl ON jl.journal_entry_id = je.id
         WHERE je.firm_id   = p_firm
           AND je.client_id = p_client
           AND je.is_posted
           AND je.deleted_at IS NULL
           AND jl.account_id = p_account
    ),
    classified AS (
        SELECT h.*,
               -- builders: strictly before start → opening; after end → dropped;
               -- otherwise in the window.
               CASE
                   WHEN p_start IS NOT NULL AND h.entry_date <  p_start THEN 'before'
                   WHEN p_end   IS NOT NULL AND h.entry_date >  p_end   THEN 'after'
                   ELSE 'in'
               END AS bucket,
               -- model.JournalLine.is_foreign, transcribed.
               (COALESCE(UPPER(TRIM(h.txn_currency)), '') <> ''
                AND UPPER(TRIM(h.txn_currency)) <> 'INR'
                AND (h.txn_debit IS NOT NULL OR h.txn_credit IS NOT NULL)
               ) AS is_foreign
          FROM hits h
    ),
    window_rows AS (
        SELECT * FROM classified WHERE bucket = 'in'
    ),
    -- Over the WHOLE window, never the page.
    totals AS (
        SELECT COALESCE(SUM(debit_paise), 0)  AS total_debit_paise,
               COALESCE(SUM(credit_paise), 0) AS total_credit_paise,
               COUNT(*)                       AS total_lines,
               BOOL_OR(is_foreign)            AS has_foreign
          FROM window_rows
    ),
    opening AS (
        SELECT COALESCE(SUM(debit_paise - credit_paise), 0) AS opening_balance_paise
          FROM classified WHERE bucket = 'before'
    ),
    -- The last row IN the window carries the closing balance. With no rows in
    -- the window the closing balance is the opening one — builders' `running`
    -- starts at `opening` and is never advanced.
    closing AS (
        SELECT COALESCE(
                 (SELECT running_balance_paise FROM window_rows
                   ORDER BY seq DESC LIMIT 1),
                 (SELECT opening_balance_paise FROM opening)
               ) AS closing_balance_paise
    ),
    page AS (
        SELECT * FROM window_rows ORDER BY seq OFFSET v_offset LIMIT v_limit
    ),
    page_json AS (
        SELECT COALESCE(jsonb_agg(
                   jsonb_build_object(
                       'entry_id',              p.entry_id,
                       'entry_date',            to_char(p.entry_date, 'YYYY-MM-DD'),
                       'reference_no',          p.reference_no,
                       'voucher_no',            to_jsonb(p.voucher_no),
                       'narration',             p.narration,
                       'debit_paise',           p.debit_paise,
                       'credit_paise',          p.credit_paise,
                       'running_balance_paise', p.running_balance_paise,
                       'is_debit',              (p.running_balance_paise >= 0),
                       -- to_jsonb, not the bare value: jsonb_build_object drops
                       -- nothing, but a uuid needs casting and NULL must arrive
                       -- as JSON null rather than as an absent key — builders
                       -- emits both keys unconditionally and the parity test
                       -- compares the dicts.
                       'source_type',           to_jsonb(p.source_type),
                       'source_id',             to_jsonb(p.source_id)
                   )
                   -- Foreign memo fields, only on genuinely foreign lines, so an
                   -- INR ledger is unchanged. exchange_rate as an exact string,
                   -- matching builders' str(Decimal).
                   || CASE WHEN p.is_foreign THEN
                        jsonb_build_object(
                            'txn_currency',     UPPER(TRIM(p.txn_currency)),
                            'txn_debit_minor',  COALESCE(p.txn_debit, 0),
                            'txn_credit_minor', COALESCE(p.txn_credit, 0)
                        )
                        || CASE WHEN p.exchange_rate IS NOT NULL
                                THEN jsonb_build_object('exchange_rate', p.exchange_rate::text)
                                ELSE '{}'::jsonb END
                      ELSE '{}'::jsonb END
                   ORDER BY p.seq
               ), '[]'::jsonb) AS lines
          FROM page p
    )
    SELECT jsonb_build_object(
               'account_id',            p_account,
               'account_code',          COALESCE(v_account.account_code, ''),
               'account_name',          COALESCE(v_account.account_name, ''),
               'account_type',          COALESCE(v_account.account_type, ''),
               'start_date',            to_char(p_start, 'YYYY-MM-DD'),
               'end_date',              to_char(p_end, 'YYYY-MM-DD'),
               'opening_balance_paise', o.opening_balance_paise,
               'opening_is_debit',      (o.opening_balance_paise >= 0),
               'closing_balance_paise', c.closing_balance_paise,
               'closing_is_debit',      (c.closing_balance_paise >= 0),
               'total_debit_paise',     t.total_debit_paise,
               'total_credit_paise',    t.total_credit_paise,
               'lines',                 pj.lines,
               -- Paging, which builders has no notion of: it always returned
               -- everything. total_lines is what the pager counts against.
               'total_lines',           t.total_lines,
               'limit',                 v_limit,
               'offset',                v_offset
           )
           || CASE WHEN COALESCE(t.has_foreign, false)
                   THEN jsonb_build_object('has_foreign_lines', true)
                   ELSE '{}'::jsonb END
      INTO v_result
      FROM totals t, opening o, closing c, page_json pj;

    RETURN v_result;
END;
$$;

COMMENT ON FUNCTION public.account_ledger_page(uuid, uuid, uuid, date, date, integer, integer) IS
    'One page of a per-account general ledger, with the running balance computed '
    'over the account''s whole history and only then sliced — so a paged row '
    'carries the same balance it would unpaged. Same JSON shape as '
    'domain/reporting/builders.ledger plus total_lines/limit/offset; that builder '
    'is kept only as the no-database fallback and held identical to this by '
    'tests/test_account_ledger_sql_parity_pg.py. Replaces a 5,659-row fetch with '
    'one page. SECURITY INVOKER — read-only, and RLS covers all three tables. '
    'Migration 283, redefined by 400 to carry source_type/source_id and by 863 to carry voucher_no.';

ALTER TABLE public.clients ADD COLUMN IF NOT EXISTS report_basis text;
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_report_basis_is_known;
ALTER TABLE public.clients ADD CONSTRAINT clients_report_basis_is_known CHECK (report_basis IS NULL OR report_basis IN ('accrual', 'cash'));
COMMENT ON COLUMN public.clients.report_basis IS
    'The basis this client''s trial balance, profit and loss and balance sheet open on: accrual or cash. NULL is no choice made and '
    'reads as accrual. Never read by a statutory output, which is accrual. Migration 863.';

COMMIT;
