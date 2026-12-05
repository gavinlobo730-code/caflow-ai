-- Migration 804 — the retired filing calendar is carried onto the one deadline list and dropped (POST-B-326).
--
-- WHAT WAS WRONG
--   The product kept two deadline lists: `compliance_records`, which Deadlines, a client's Compliance tab, the hub, the health score and
--   the assistant read, and `compliance_calendar`, which the firm-level GST and income-tax trackers, the capacity forecast, the risk
--   register and the workload screen read. Nothing kept them in step, so a return marked filed on a tracker stayed "Not Started" on
--   Deadlines. The owner decided on 1-12-2026 that `compliance_records` survives and the calendar is retired. The change before this one
--   moved every reader and writer onto `compliance_records`; nothing in the API or the browser names the calendar as a table any more.
--   What is left is the table and its rows: on production on 5-12-2026, 126, all GST, in one test firm. 84 had their obligation. 17 had
--   one that a person had DELETED: 16 monthly GSTR-1 and GSTR-3B of a client moved to quarterly filing on 28-09-2026 (their quarterly
--   obligations replaced them that day), and one GSTR-1 the calendar records as filed, whose filing row holds the same date and
--   acknowledgement, deleted on 29-09-2026. 25 belonged to one client with no GST obligation generated. The first reading counted a
--   deleted obligation as present, so this file first carried the 17 back as Not Started (16 monthly returns a quarterly filer does not
--   file, 8 of them overdue); its own refusal of the filed one stopped it on production on 5-12-2026 with nothing changed, and it was
--   corrected the same day (POST-B-326) before it ever applied.
--
-- WHAT THIS DOES (one transaction; written to run on a database built from the migrations, on production, and again on either)
--   1. Locks the calendar, so no row arrives between the reading and the drop. Nothing writes it (the code that did is gone).
--   2. A calendar row whose obligation is on the list (same firm, client, kind and period start, not deleted) keeps the obligation's own
--      state, which wins, except that a row the calendar records as FILED carries that filing onto an obligation still open: the
--      obligation becomes Filed with the calendar's filing date and ARN. For a GSTR-1 or GSTR-3B that is done only where the filing row
--      the period lock reads already exists, because an obligation Filed with no lock is the defect the obligation's own door refuses to
--      create; such a row without one stops the migration. A note or a task link the obligation lacks is carried too.
--   3. A calendar row whose obligation a person DELETED (a deleted obligation on its key and no live one) is not carried: the deletion
--      stands, because putting the return back would undo a decision the calendar never knew of (a client moved to quarterly filing
--      keeps its monthly rows here). Nothing is lost, and that is checked: such a row carrying a note or a task link, or recorded as
--      filed where the filing row the period lock reads does not hold that filing, stops the migration.
--      A calendar row with NO obligation on its key, live or deleted, is ADDED as an ordinary obligation, Not Started, on the generator's
--      key, with a label in the generator's shape (whether it is late is asked of its date by every reader, so a calendar "overdue" needs
--      no word). A row the calendar records as filed with no obligation, or as not applicable where the obligation is not settled, stops
--      the migration: a filing or a decision with no door behind it (Not Required carries a written reason) is not invented here.
--   4. Refuses to drop the table unless every calendar row now has its obligation, and every filed one a filed obligation, so the drop
--      loses nothing. Then drops it, with NO CASCADE, so a dependent object nobody listed makes the migration fail and roll back.
--
-- WHAT IT CHANGES FOR A PERSON: the 25 rows of the one client reappear, on Deadlines and on the GST tracker, as obligations. Nothing
-- else moves: every other row was already on the list, or its obligation was deleted by a person and stays deleted (the filed GSTR-1
-- among them stays on the filing record, which is what locks its period).

DO $$
DECLARE
  v_left bigint;
  v_unlocked bigint;
  v_undecided bigint;
  v_deleted_loses bigint;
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

  -- ── 3a. a row whose obligation a person deleted is not carried, so it may hold nothing that would be lost ───────────────────
  SELECT count(*) INTO v_deleted_loses
    FROM public.compliance_calendar c
   WHERE EXISTS (SELECT 1 FROM public.compliance_records r
                  WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
                    AND r.period_start = c.period_start AND r.deleted_at IS NOT NULL)
     AND NOT EXISTS (SELECT 1 FROM public.compliance_records r
                      WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
                        AND r.period_start = c.period_start AND r.deleted_at IS NULL)
     AND (NULLIF(btrim(c.notes), '') IS NOT NULL
          OR c.task_id IS NOT NULL
          OR (c.filing_status = 'filed'
              AND NOT EXISTS (SELECT 1 FROM public.filings f
                               WHERE f.firm_id = c.firm_id AND f.client_id = c.client_id AND f.deleted_at IS NULL
                                 AND f.filed_date IS NOT NULL
                                 AND f.filing_type = CASE c.compliance_type WHEN 'GSTR1' THEN 'GSTR-1' WHEN 'GSTR3B' THEN 'GSTR-3B' END
                                 AND f.period_start = c.period_start
                                 AND (NULLIF(btrim(c.arn_number), '') IS NULL
                                      OR btrim(c.arn_number) = btrim(coalesce(f.acknowledgement_number, ''))))));
  IF v_deleted_loses > 0 THEN
    RAISE EXCEPTION 'migration 804: % row(s) of the retired calendar belong to an obligation a person deleted, and hold a note, a task '
                    'link or a filing the filing record does not hold, which leaving the deletion in place would lose. Nothing was '
                    'carried or dropped. Read them and decide where each belongs.', v_deleted_loses;
  END IF;

  -- ── 3b. a filing with no obligation, or a not-applicable decision the list does not hold, is not invented here ───────────────
  --     (Not Required carries a written reason on the obligation and in the audit log, which the calendar's 'na' never had.) A row
  --     whose obligation a person deleted is not asked: 3a has asked what it holds, and the deletion stands.
  SELECT count(*) INTO v_undecided
    FROM public.compliance_calendar c
   WHERE NOT EXISTS (SELECT 1 FROM public.compliance_records r
                      WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
                        AND r.period_start = c.period_start AND r.deleted_at IS NOT NULL
                        AND NOT EXISTS (SELECT 1 FROM public.compliance_records l
                                         WHERE l.firm_id = c.firm_id AND l.client_id = c.client_id
                                           AND l.obligation_type = c.compliance_type AND l.period_start = c.period_start
                                           AND l.deleted_at IS NULL))
     AND ((c.filing_status = 'filed'
          AND NOT EXISTS (SELECT 1 FROM public.compliance_records r
                           WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
                             AND r.period_start = c.period_start AND r.deleted_at IS NULL))
      OR (c.filing_status = 'na'
          AND NOT EXISTS (SELECT 1 FROM public.compliance_records r
                           WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
                             AND r.period_start = c.period_start AND r.deleted_at IS NULL
                             AND r.status IN ('Filed', 'Completed', 'Not Required'))));
  IF v_undecided > 0 THEN
    RAISE EXCEPTION 'migration 804: % row(s) of the retired calendar record a filing with no obligation on the deadline list, or a '
                    'not-applicable decision the list does not hold. Nothing was carried or dropped. Record each filing or decision '
                    'through the obligation''s own door (adding the obligation first where there is none), then run this again.', v_undecided;
  END IF;

  -- ── 3c. a row with no obligation on its key, live or deleted, becomes one, Not Started ─────────────────────────────────────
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
                        AND r.period_start = c.period_start);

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
                        AND (c.filing_status <> 'filed' OR r.status IN ('Filed', 'Completed')))
     AND NOT EXISTS (SELECT 1 FROM public.compliance_records r              -- a deletion that stands (3a asked what the row holds)
                      WHERE r.firm_id = c.firm_id AND r.client_id = c.client_id AND r.obligation_type = c.compliance_type
                        AND r.period_start = c.period_start AND r.deleted_at IS NOT NULL
                        AND NOT EXISTS (SELECT 1 FROM public.compliance_records l
                                         WHERE l.firm_id = c.firm_id AND l.client_id = c.client_id
                                           AND l.obligation_type = c.compliance_type AND l.period_start = c.period_start
                                           AND l.deleted_at IS NULL));
  IF v_left > 0 THEN
    RAISE EXCEPTION 'migration 804: % row(s) of the retired calendar have no obligation on the deadline list (a return type the list '
                    'does not generate, such as TCS_RETURN). Nothing was carried or dropped. Read them and decide where they belong.', v_left;
  END IF;

  DROP TABLE public.compliance_calendar;

  IF to_regclass('public.compliance_calendar') IS NOT NULL THEN
    RAISE EXCEPTION 'migration 804: public.compliance_calendar is still there';
  END IF;
END $$;
