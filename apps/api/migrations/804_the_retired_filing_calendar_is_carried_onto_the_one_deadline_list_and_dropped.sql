-- Migration 804 — the retired filing calendar is carried onto the one deadline list and dropped (POST-B-326).
--
-- WHAT WAS WRONG
--   The product kept two deadline lists: `compliance_records`, which Deadlines, a client's Compliance tab, the hub, the health score and
--   the assistant read, and `compliance_calendar`, which the firm-level GST and income-tax trackers, the capacity forecast, the risk
--   register and the workload screen read. Nothing kept them in step, so a return marked filed on a tracker stayed "Not Started" on
--   Deadlines. The owner decided on 1-12-2026 that `compliance_records` survives and the calendar is retired. The change before this one
--   moved every reader and writer onto `compliance_records`; nothing in the API or the browser names the calendar as a table any more.
--   What is left is the table and its rows: on production on 5-12-2026, 126, all GST. 101 already had their obligation; one was marked
--   filed while its obligation stood "Not Started" (its filing row exists, so its period is already locked); 25 belonged to one client
--   with no GST obligation generated.
--
-- WHAT THIS DOES (one transaction; written to run on a database built from the migrations, on production, and again on either)
--   1. Locks the calendar, so no row arrives between the reading and the drop. Nothing writes it (the code that did is gone).
--   2. A calendar row whose obligation is on the list (same firm, client, kind and period start, not deleted) keeps the obligation's own
--      state, which wins, except that a row the calendar records as FILED carries that filing onto an obligation still open: the
--      obligation becomes Filed with the calendar's filing date and ARN. For a GSTR-1 or GSTR-3B that is done only where the filing row
--      the period lock reads already exists, because an obligation Filed with no lock is the defect the obligation's own door refuses to
--      create; such a row without one stops the migration. A note or a task link the obligation lacks is carried too.
--   3. A calendar row with no obligation on the list is ADDED as an ordinary obligation, Not Started, on the generator's key, with a
--      label in the generator's shape (whether it is late is asked of its date by every reader, so a calendar "overdue" needs no word).
--      A row the calendar records as filed with no obligation, or as not applicable where the obligation is not settled, stops the
--      migration: a filing or a decision with no door behind it (Not Required carries a written reason) is not invented here.
--   4. Refuses to drop the table unless every calendar row now has its obligation, and every filed one a filed obligation, so the drop
--      loses nothing. Then drops it, with NO CASCADE, so a dependent object nobody listed makes the migration fail and roll back.
--
-- WHAT IT CHANGES FOR A PERSON: the 25 rows of the one client reappear, on Deadlines and on the GST tracker, as obligations; the one
-- filed GSTR-1 reads Filed on Deadlines as it did on the tracker. Nothing else moves: every other row was already on the list.

DO $$
DECLARE
  v_left bigint;
  v_unlocked bigint;
  v_undecided bigint;
BEGIN
  IF to_regclass('public.compliance_calendar') IS NULL THEN
    RETURN;                                                       -- already retired: nothing to carry and nothing to drop
  END IF;

  -- ── 1. nothing arrives while it is read ─────────────────────────────────────────────────────────────────────────────────────
  LOCK TABLE public.compliance_calendar IN ACCESS EXCLUSIVE MODE;

  -- ── 2a. a GSTR-1 or GSTR-3B marked filed on the calendar, whose obligation is open and whose filing row is missing, is not carried ──
  SELECT count(*) INTO v_unlocked
    FROM public.compliance_calendar c
    JOIN public.compliance_records r
      ON r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
     AND r.period_start = c.period_start AND r.deleted_at IS NULL
   WHERE c.filing_status = 'filed' AND c.compliance_type IN ('GSTR1', 'GSTR3B')
     AND r.status NOT IN ('Filed', 'Completed', 'Not Required')
     AND NOT EXISTS (SELECT 1 FROM public.filings f
                      WHERE f.firm_id = c.firm_id AND f.client_id = c.client_id
                        AND f.filing_type = CASE c.compliance_type WHEN 'GSTR1' THEN 'GSTR-1' ELSE 'GSTR-3B' END
                        AND f.period_start = c.period_start);
  IF v_unlocked > 0 THEN
    RAISE EXCEPTION 'migration 804: % GST return(s) are marked filed on the retired calendar with no filing row behind them, so carrying '
                    'them would show a return Filed whose period is not locked. Nothing was carried or dropped. Record each filing '
                    'through Mark Filed on the obligation, then run this again.', v_unlocked;
  END IF;

  -- ── 2b. the filing the calendar recorded, carried onto an obligation still open ────────────────────────────────────────────────
  UPDATE public.compliance_records r
     SET status = 'Filed',
         filed_date = COALESCE(r.filed_date, c.filed_date),
         acknowledgement_no = COALESCE(r.acknowledgement_no, NULLIF(btrim(c.arn_number), '')),
         updated_at = now()
    FROM public.compliance_calendar c
   WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
     AND r.period_start = c.period_start AND r.deleted_at IS NULL
     AND c.filing_status = 'filed' AND r.status NOT IN ('Filed', 'Completed', 'Not Required');

  -- ── 2c. a note or a task link the obligation lacks ─────────────────────────────────────────────────────────────────────────
  UPDATE public.compliance_records r
     SET notes = c.notes, updated_at = now()
    FROM public.compliance_calendar c
   WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
     AND r.period_start = c.period_start AND r.deleted_at IS NULL
     AND NULLIF(btrim(c.notes), '') IS NOT NULL AND NULLIF(btrim(r.notes), '') IS NULL;

  -- ── 3a. a filing with no obligation, or a not-applicable decision the list does not hold, is not invented here ───────────────
  --     (Not Required carries a written reason on the obligation and in the audit log, which the calendar's 'na' never had.)
  SELECT count(*) INTO v_undecided
    FROM public.compliance_calendar c
   WHERE (c.filing_status = 'filed'
          AND NOT EXISTS (SELECT 1 FROM public.compliance_records r
                           WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
                             AND r.period_start = c.period_start AND r.deleted_at IS NULL))
      OR (c.filing_status = 'na'
          AND NOT EXISTS (SELECT 1 FROM public.compliance_records r
                           WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
                             AND r.period_start = c.period_start AND r.deleted_at IS NULL
                             AND r.status IN ('Filed', 'Completed', 'Not Required')));
  IF v_undecided > 0 THEN
    RAISE EXCEPTION 'migration 804: % row(s) of the retired calendar record a filing with no obligation on the deadline list, or a '
                    'not-applicable decision the list does not hold. Nothing was carried or dropped. Record each filing or decision '
                    'through the obligation''s own door (adding the obligation first where there is none), then run this again.', v_undecided;
  END IF;

  -- ── 3b. a row with no obligation becomes one, Not Started ───────────────────────────────────────────────────────────────────
  INSERT INTO public.compliance_records
         (firm_id, client_id, engagement_id, compliance_type, obligation_type, period_label, period_start, period_end, due_date,
          status, priority, notes)
  SELECT c.firm_id, c.client_id, NULL,
         CASE WHEN c.compliance_type IN ('GSTR1', 'GSTR3B', 'GSTR9') THEN 'GST'
              WHEN c.compliance_type IN ('ITR', 'ADVANCE_TAX') THEN 'Income Tax'
              WHEN c.compliance_type IN ('TDS24Q', 'TDS26Q') THEN 'TDS'
              ELSE 'MCA' END,
         c.compliance_type,
         (CASE c.compliance_type WHEN 'GSTR1' THEN 'GSTR-1' WHEN 'GSTR3B' THEN 'GSTR-3B' WHEN 'GSTR9' THEN 'GSTR-9'
                                 WHEN 'TDS24Q' THEN 'TDS 24Q' WHEN 'TDS26Q' THEN 'TDS 26Q' WHEN 'ADVANCE_TAX' THEN 'Advance tax'
                                 WHEN 'MCA_AOC4' THEN 'AOC-4' WHEN 'MCA_MGT7' THEN 'MGT-7' ELSE c.compliance_type END)
         || ' ' ||
         CASE WHEN extract(month FROM c.period_start) = 4 AND extract(day FROM c.period_start) = 1
                   AND c.period_end = (c.period_start + interval '1 year' - interval '1 day')::date
                THEN 'FY ' || extract(year FROM c.period_start)::int || '-'
                     || lpad(((extract(year FROM c.period_start)::int + 1) % 100)::text, 2, '0')
              WHEN extract(day FROM c.period_start) = 1
                   AND c.period_end = (date_trunc('month', c.period_start) + interval '1 month' - interval '1 day')::date
                THEN btrim(to_char(c.period_start, 'Month')) || ' ' || extract(year FROM c.period_start)::int
              ELSE c.period_start::text || ' to ' || c.period_end::text END,
         c.period_start, c.period_end, c.due_date, 'Not Started', 'medium', NULLIF(btrim(c.notes), '')
    FROM public.compliance_calendar c
   WHERE c.compliance_type <> 'TCS_RETURN'
     AND NOT EXISTS (SELECT 1 FROM public.compliance_records r
                      WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
                        AND r.period_start = c.period_start AND r.deleted_at IS NULL);

  -- ── 2d. a task the calendar linked now names its obligation, where it names none ─────────────────────────────────────────────
  UPDATE public.tasks t
     SET compliance_record_id = r.id
    FROM public.compliance_calendar c
    JOIN public.compliance_records r
      ON r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
     AND r.period_start = c.period_start AND r.deleted_at IS NULL
   WHERE t.id = c.task_id AND t.compliance_record_id IS NULL;

  -- ── 4. nothing is lost, then the table goes ────────────────────────────────────────────────────────────────────────────────
  SELECT count(*) INTO v_left
    FROM public.compliance_calendar c
   WHERE NOT EXISTS (SELECT 1 FROM public.compliance_records r
                      WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
                        AND r.period_start = c.period_start AND r.deleted_at IS NULL
                        AND (c.filing_status <> 'filed' OR r.status IN ('Filed', 'Completed')));
  IF v_left > 0 THEN
    RAISE EXCEPTION 'migration 804: % row(s) of the retired calendar have no obligation on the deadline list (a return type the list '
                    'does not generate, such as TCS_RETURN). Nothing was carried or dropped. Read them and decide where they belong.', v_left;
  END IF;

  DROP TABLE public.compliance_calendar;

  IF to_regclass('public.compliance_calendar') IS NOT NULL THEN
    RAISE EXCEPTION 'migration 804: public.compliance_calendar is still there';
  END IF;
END $$;
