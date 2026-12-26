-- Migration 914: the two other ways goods sent for job work are accounted for (POST-C-043).
--
-- WHAT WAS WRONG
--
-- FORM GST ITC-04 has three tables for goods that went out: received back from the job worker they were sent to (5A), received back
-- from another job worker (5B), and supplied from a job worker's premises (5C). A lot (migration 462) could only be the first, so the
-- statement said 5B and 5C were not derived.
--
-- WHAT THIS DOES
--
-- A lot says which of the three it is. One from another job worker names that worker by GSTIN, or by State where unregistered. One
-- supplied from the premises names the principal's own invoice, which the form makes mandatory there. Every lot already recorded is
-- the first kind, which is what it was recorded as. The two functions that write a lot take the new keys as they are: they build the
-- row from the keys they are given (migration 651).

BEGIN;

ALTER TABLE public.delivery_challan_returns
  ADD COLUMN IF NOT EXISTS lot_kind                TEXT NOT NULL DEFAULT 'back_from_the_same_worker',
  ADD COLUMN IF NOT EXISTS other_worker_name       TEXT,
  ADD COLUMN IF NOT EXISTS other_worker_gstin      TEXT,
  ADD COLUMN IF NOT EXISTS other_worker_state_code TEXT,
  ADD COLUMN IF NOT EXISTS supply_invoice_no       TEXT,
  ADD COLUMN IF NOT EXISTS supply_invoice_date     DATE;

ALTER TABLE public.delivery_challan_returns
  DROP CONSTRAINT IF EXISTS delivery_challan_returns_lot_kind,
  DROP CONSTRAINT IF EXISTS delivery_challan_returns_other_worker_gstin,
  DROP CONSTRAINT IF EXISTS delivery_challan_returns_other_worker_state,
  DROP CONSTRAINT IF EXISTS delivery_challan_returns_names_the_other_worker,
  DROP CONSTRAINT IF EXISTS delivery_challan_returns_names_the_supply_invoice;
ALTER TABLE public.delivery_challan_returns
  ADD CONSTRAINT delivery_challan_returns_lot_kind CHECK (
    lot_kind IN ('back_from_the_same_worker', 'back_from_another_worker', 'supplied_from_the_premises')) NOT VALID,
  ADD CONSTRAINT delivery_challan_returns_other_worker_gstin CHECK (
    other_worker_gstin IS NULL OR other_worker_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$') NOT VALID,
  ADD CONSTRAINT delivery_challan_returns_other_worker_state CHECK (
    other_worker_state_code IS NULL OR other_worker_state_code ~ '^[0-9]{2}$') NOT VALID,
  ADD CONSTRAINT delivery_challan_returns_names_the_other_worker CHECK (
    CASE lot_kind
      WHEN 'back_from_another_worker' THEN other_worker_gstin IS NOT NULL OR other_worker_state_code IS NOT NULL
      WHEN 'back_from_the_same_worker' THEN num_nonnulls(other_worker_name, other_worker_gstin, other_worker_state_code) = 0
      ELSE true END) NOT VALID,
  ADD CONSTRAINT delivery_challan_returns_names_the_supply_invoice CHECK (
    CASE lot_kind
      WHEN 'supplied_from_the_premises' THEN btrim(coalesce(supply_invoice_no, '')) <> '' AND supply_invoice_date IS NOT NULL
      ELSE supply_invoice_no IS NULL AND supply_invoice_date IS NULL END) NOT VALID;
ALTER TABLE public.delivery_challan_returns VALIDATE CONSTRAINT delivery_challan_returns_lot_kind;
ALTER TABLE public.delivery_challan_returns VALIDATE CONSTRAINT delivery_challan_returns_other_worker_gstin;
ALTER TABLE public.delivery_challan_returns VALIDATE CONSTRAINT delivery_challan_returns_other_worker_state;
ALTER TABLE public.delivery_challan_returns VALIDATE CONSTRAINT delivery_challan_returns_names_the_other_worker;
ALTER TABLE public.delivery_challan_returns VALIDATE CONSTRAINT delivery_challan_returns_names_the_supply_invoice;

COMMENT ON COLUMN public.delivery_challan_returns.lot_kind IS
  'POST-C-043, migration 914. Which table of FORM GST ITC-04 the lot belongs in: back from the job worker the goods were sent to (5A), '
  'back from another job worker (5B), or supplied from a job worker''s premises on the principal''s invoice (5C).';

COMMIT;
