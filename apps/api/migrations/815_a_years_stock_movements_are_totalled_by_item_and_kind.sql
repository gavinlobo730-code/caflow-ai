-- Migration 815: a year's stock movements are totalled by item and kind in the database (POST-B-217, Form 3CD clause 35).
--
-- WHY
--   Form 3CD clause 35 (docs/compliance/sources/income-tax/form-3cd.txt) asks a trading concern for each principal item's opening
--   stock, purchases, sales, closing stock and shortage or excess, and a manufacturing concern for its raw materials' purchases,
--   consumption, sales, yield of finished products and shortage or excess and its finished products' and by-products' purchases,
--   quantity manufactured and sales. Every one of those is a SUM of a client's stock movements or production runs over the year.
--   CLAUDE.md's reporting rule forbids reading those rows into Python to add them up: what crosses the wire must be proportional to
--   the answer (items times kinds), not to the ledger.
--
-- WHAT THIS DOES
--   `stock_movement_totals(firm, client, from, to)` answers, for the period from `from` to `to` inclusive:
--     movements       one row per item and movement kind: the net quantity, the quantity of the increases and of the decreases
--                     kept apart (an adjustment's excess and its shortage are different answers in clause 35, and a run's reversal
--                     puts components back and takes goods out under one kind), the net value and the number of movements;
--     yields          one row per raw material and finished product over the POSTED runs dated in the period: how much of the
--                     material those runs used and how much of the product they made (the yield clause 35(b)A(vi) asks for);
--     runs_in_flight  how many runs dated in the period are part-way through posting or reversal, whose movements are partly in.
--   `domain/reporting/stock_movement_totals.py` is the same rule in Python for everything with no database, and
--   `tests/test_stock_movement_totals_parity_pg.py` holds the two identical.
--
-- SECURITY
--   A plain read, not SECURITY DEFINER: only the service role may execute it (the API calls it on its privileged client after the
--   route has asserted the caller's firm and client); EXECUTE is revoked from the signed-in and anonymous roles.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE OR REPLACE FUNCTION public.stock_movement_totals(p_firm uuid, p_client uuid, p_from date, p_to date)
RETURNS jsonb
LANGUAGE sql
STABLE
SET search_path = public, pg_catalog
AS $fn$
    SELECT jsonb_build_object(
      'movements', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
                 'service_catalogue_id', t.item_id,
                 'movement_type', t.movement_type,
                 'qty', t.qty,
                 'increase_qty', t.increase_qty,
                 'decrease_qty', t.decrease_qty,
                 'value_paise', t.value_paise,
                 'movements', t.movements)
               ORDER BY t.item_id, t.movement_type), '[]'::jsonb)
          FROM (
            SELECT l.service_catalogue_id                                                 AS item_id,
                   l.movement_type,
                   SUM(l.quantity_delta)                                                  AS qty,
                   SUM(CASE WHEN l.quantity_delta > 0 THEN l.quantity_delta ELSE 0 END)   AS increase_qty,
                   SUM(CASE WHEN l.quantity_delta < 0 THEN -l.quantity_delta ELSE 0 END)  AS decrease_qty,
                   SUM(l.value_delta_paise)                                               AS value_paise,
                   COUNT(*)                                                               AS movements
              FROM public.inventory_stock_ledger l
             WHERE l.firm_id = p_firm
               AND l.client_id = p_client
               AND l.movement_date BETWEEN p_from AND p_to
             GROUP BY l.service_catalogue_id, l.movement_type
          ) t),
      'yields', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
                 'component_item_id', y.component_item_id,
                 'finished_item_id', y.finished_item_id,
                 'component_qty', y.component_qty,
                 'finished_qty', y.finished_qty,
                 'runs', y.runs)
               ORDER BY y.component_item_id, y.finished_item_id), '[]'::jsonb)
          FROM (
            SELECT c.component_item_id,
                   v.finished_item_id,
                   SUM(c.quantity)          AS component_qty,
                   SUM(v.quantity_produced) AS finished_qty,
                   COUNT(*)                 AS runs
              FROM public.production_vouchers v
              JOIN public.production_voucher_components c
                ON c.production_voucher_id = v.id AND c.client_id = v.client_id
             WHERE v.firm_id = p_firm
               AND v.client_id = p_client
               AND v.status = 'posted'
               AND v.production_date BETWEEN p_from AND p_to
             GROUP BY c.component_item_id, v.finished_item_id
          ) y),
      'runs_in_flight', (
        SELECT COUNT(*)
          FROM public.production_vouchers v
         WHERE v.firm_id = p_firm
           AND v.client_id = p_client
           AND v.status IN ('posting', 'reversing')
           AND v.production_date BETWEEN p_from AND p_to));
$fn$;

REVOKE ALL ON FUNCTION public.stock_movement_totals(uuid, uuid, date, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.stock_movement_totals(uuid, uuid, date, date) TO service_role;

COMMENT ON FUNCTION public.stock_movement_totals(uuid, uuid, date, date) IS
  'POST-B-217, migration 815. A client''s stock movements dated in a period, totalled per item and movement kind (net quantity, '
  'increases and decreases apart, net value, count), the material used and product made by its posted production runs, and how '
  'many runs are part-way through posting or reversal. What Form 3CD clause 35 is built from. domain/reporting/stock_movement_totals.py '
  'is the same rule for mock mode, pinned by tests/test_stock_movement_totals_parity_pg.py. The service role alone may call it.';

COMMIT;
