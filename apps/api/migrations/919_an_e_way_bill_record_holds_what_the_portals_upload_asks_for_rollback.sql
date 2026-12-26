-- Rollback of migration 919. What was typed in these columns goes with them; the record and its number stay.
BEGIN;
ALTER TABLE public.eway_bill_records DROP CONSTRAINT IF EXISTS eway_bill_records_pincodes_are_six_digits;
ALTER TABLE public.eway_bill_records DROP CONSTRAINT IF EXISTS eway_bill_records_sub_supply_type_is_the_portals;
ALTER TABLE public.eway_bill_records
  DROP COLUMN IF EXISTS transport_doc_no, DROP COLUMN IF EXISTS transport_doc_date, DROP COLUMN IF EXISTS sub_supply_type, DROP COLUMN IF EXISTS sub_supply_desc,
  DROP COLUMN IF EXISTS dispatch_address, DROP COLUMN IF EXISTS dispatch_place, DROP COLUMN IF EXISTS dispatch_pincode,
  DROP COLUMN IF EXISTS ship_to_address, DROP COLUMN IF EXISTS ship_to_place, DROP COLUMN IF EXISTS ship_to_pincode;
COMMIT;
