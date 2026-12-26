-- Migration 919: an e-way bill record holds what the portal's bulk upload asks for (POST-B-116).
--
-- WHAT WAS MISSING
--
-- `eway_bill_records` (migration 156) holds the two States, the distance, the vehicle and the transporter. The file the e-way bill
-- portal takes for many bills at once asks for more of the movement, and none of it is on the invoice or the challan: the transport
-- document (a railway receipt, an airway bill, a bill of lading) and its day, without which a movement by rail or air is refused; the
-- pincode of a place that is neither the seller's own nor the customer's; and, for goods on a delivery challan, why they move.
--
-- WHAT THIS DOES
--
-- Ten columns, every one of them nullable: NULL is "not recorded", which the file's maker is told, and nothing is assumed for it.
--   transport_doc_no, transport_doc_date       the transport document and its day, or the day the vehicle leaves
--   sub_supply_type, sub_supply_desc           the portal's own code for why goods on a challan move, and its words where the code is "Others"
--   dispatch_address, _place, _pincode         where the goods leave from, where that is not the seller's registered place
--   ship_to_address, _place, _pincode          where the goods go to, where that is not the customer's own address
--
-- The codes are the portal's list for an outward movement: 1 Supply, 3 Export, 4 Job Work, 5 For Own Use, 8 Others, 9 SKD/CKD/Lots, 10
-- Line Sales, 11 Recipient Not Known, 12 Exhibition or Fairs. No existing row changes. The table stays written by the API only (583).

BEGIN;

ALTER TABLE public.eway_bill_records
  ADD COLUMN IF NOT EXISTS transport_doc_no   TEXT,
  ADD COLUMN IF NOT EXISTS transport_doc_date DATE,
  ADD COLUMN IF NOT EXISTS sub_supply_type    SMALLINT,
  ADD COLUMN IF NOT EXISTS sub_supply_desc    TEXT,
  ADD COLUMN IF NOT EXISTS dispatch_address   TEXT,
  ADD COLUMN IF NOT EXISTS dispatch_place     TEXT,
  ADD COLUMN IF NOT EXISTS dispatch_pincode   TEXT,
  ADD COLUMN IF NOT EXISTS ship_to_address    TEXT,
  ADD COLUMN IF NOT EXISTS ship_to_place      TEXT,
  ADD COLUMN IF NOT EXISTS ship_to_pincode    TEXT;

ALTER TABLE public.eway_bill_records DROP CONSTRAINT IF EXISTS eway_bill_records_sub_supply_type_is_the_portals;
ALTER TABLE public.eway_bill_records ADD CONSTRAINT eway_bill_records_sub_supply_type_is_the_portals CHECK (
  sub_supply_type IS NULL OR sub_supply_type IN (1, 3, 4, 5, 8, 9, 10, 11, 12)) NOT VALID;
ALTER TABLE public.eway_bill_records VALIDATE CONSTRAINT eway_bill_records_sub_supply_type_is_the_portals;

ALTER TABLE public.eway_bill_records DROP CONSTRAINT IF EXISTS eway_bill_records_pincodes_are_six_digits;
ALTER TABLE public.eway_bill_records ADD CONSTRAINT eway_bill_records_pincodes_are_six_digits CHECK (
  (dispatch_pincode IS NULL OR dispatch_pincode ~ '^[1-9][0-9]{5}$') AND (ship_to_pincode IS NULL OR ship_to_pincode ~ '^[1-9][0-9]{5}$')) NOT VALID;
ALTER TABLE public.eway_bill_records VALIDATE CONSTRAINT eway_bill_records_pincodes_are_six_digits;

COMMENT ON COLUMN public.eway_bill_records.transport_doc_no IS 'POST-B-116, migration 919. The transport document: a railway receipt, an airway bill, a bill of lading. NULL: not recorded.';
COMMENT ON COLUMN public.eway_bill_records.transport_doc_date IS 'POST-B-116, migration 919. The transport document''s day, or the day the vehicle leaves. NULL: not recorded.';
COMMENT ON COLUMN public.eway_bill_records.sub_supply_type IS 'POST-B-116, migration 919. The e-way bill portal''s own code for why the goods move. NULL: not chosen.';
COMMENT ON COLUMN public.eway_bill_records.sub_supply_desc IS 'POST-B-116, migration 919. The words the portal asks for where sub_supply_type is 8, Others.';
COMMENT ON COLUMN public.eway_bill_records.dispatch_address IS 'POST-B-116, migration 919. Where the goods leave from, where that is not the seller''s own registered address.';
COMMENT ON COLUMN public.eway_bill_records.dispatch_place IS 'POST-B-116, migration 919. The city or town of dispatch_address.';
COMMENT ON COLUMN public.eway_bill_records.dispatch_pincode IS 'POST-B-116, migration 919. The pincode of dispatch_address.';
COMMENT ON COLUMN public.eway_bill_records.ship_to_address IS 'POST-B-116, migration 919. Where the goods go to, where that is not the customer''s own address.';
COMMENT ON COLUMN public.eway_bill_records.ship_to_place IS 'POST-B-116, migration 919. The city or town of ship_to_address.';
COMMENT ON COLUMN public.eway_bill_records.ship_to_pincode IS 'POST-B-116, migration 919. The pincode of ship_to_address.';

COMMIT;
