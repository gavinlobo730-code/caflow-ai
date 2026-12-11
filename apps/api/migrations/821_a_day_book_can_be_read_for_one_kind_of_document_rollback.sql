-- Rollback of migration 821: restores migration 517's seven-argument day_book_page.

BEGIN;

DROP FUNCTION IF EXISTS public.day_book_page(uuid, uuid, date, date, boolean, integer, integer, text);

CREATE OR REPLACE FUNCTION public.day_book_page(
    p_firm         uuid,
    p_client       uuid,
    p_start        date,
    p_end          date,
    p_newest_first boolean DEFAULT false,
    p_limit        integer DEFAULT 100,
    p_offset       integer DEFAULT 0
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
    WITH window_entries AS (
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
    -- Over the WHOLE window, never the page.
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
          FROM (SELECT source_type, COUNT(*)::bigint AS entries
                  FROM window_entries GROUP BY source_type) s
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
               'newest_first',       v_newest,
               'limit',              v_limit,
               'offset',             v_offset
           )
      INTO v_result
      FROM totals t, sources s, page_json pj;

    RETURN v_result;
END;
$$;

COMMENT ON FUNCTION public.day_book_page(uuid, uuid, date, date, boolean, integer, integer) IS
    'One page of the Day Book: the POSTED, live entries of one client in a window, each with its debit and credit totals summed '
    'in the database, plus the whole window''s entry count, totals and the documents the entries came from. Same JSON shape as '
    'domain/reporting/builders.day_book, which is kept as the no-database twin and held identical to this by '
    'tests/test_day_book_sql_parity_pg.py. SECURITY INVOKER, read-only: row security covers both tables. Migration 517.';

REVOKE EXECUTE ON FUNCTION public.day_book_page(uuid, uuid, date, date, boolean, integer, integer) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION public.day_book_page(uuid, uuid, date, date, boolean, integer, integer) FROM anon;
GRANT EXECUTE ON FUNCTION public.day_book_page(uuid, uuid, date, date, boolean, integer, integer)
    TO authenticated, service_role;

COMMIT;
