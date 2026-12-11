-- Migration 821: a Day Book can be read for one kind of document (ledger POST-A-707, "Shape this report").
--
-- WHAT WAS MISSING
--   The Day Book lists every posted entry of a client in a period, and the screen's Source filter chose among the entries
--   already loaded: at most one window of them, so on a busy period it filtered part of the book and its count and totals
--   stayed the whole period's. A CA reading only the receipts, or only the purchase bills, of a quarter had no book of them.
--
-- WHAT THIS DOES
--   `public.day_book_page` takes one more argument, `p_source` (DEFAULT NULL). Given, the page, the entry count and the debit
--   and credit totals are those of the entries that came from that kind of document (`journal_entries.source_type`), and the
--   result says which kind it was (`source`); `sources` still counts every kind in the window, so the choice can always be
--   offered. Not given, the function answers exactly as migration 517's did, so a caller that does not ask for a kind is
--   unchanged (the API sends the argument only when a kind is chosen, so it works against either definition while a deploy
--   and this migration land). The body is 517's, the last definition, with only those changes; `builders.day_book` is the
--   no-database twin and `tests/test_day_book_sql_parity_pg.py` holds the two identical, with and without a kind.
--
--   A new argument is a new signature, so 517's seven-argument function is DROPPED and the eight-argument one created in the
--   same transaction, with 517's grants restated on it (EXECUTE for authenticated and service_role, none for PUBLIC or
--   anon). SECURITY INVOKER as before, so row security covers both tables it reads.
--
-- Read-only: no table or column changes. Reversible: 821_..._rollback.sql restores migration 517's function.

BEGIN;

DROP FUNCTION IF EXISTS public.day_book_page(uuid, uuid, date, date, boolean, integer, integer);

CREATE FUNCTION public.day_book_page(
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
    'tables. Migrations 517 and 821.';

REVOKE EXECUTE ON FUNCTION public.day_book_page(uuid, uuid, date, date, boolean, integer, integer, text) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION public.day_book_page(uuid, uuid, date, date, boolean, integer, integer, text) FROM anon;
GRANT EXECUTE ON FUNCTION public.day_book_page(uuid, uuid, date, date, boolean, integer, integer, text)
    TO authenticated, service_role;

COMMIT;
