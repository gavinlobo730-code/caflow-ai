"use client";

/**
 * WHERE AN INVOICE'S GOODS GO (POST-A-920). CGST Rule 46 wants an export invoice to carry the address of delivery and the country of destination, and any
 * other invoice the address where it differs from the buyer's. Both are printed on the invoice; the country also goes into the e-invoice portal's file.
 * What an invoice lacks is the server's to say, on the printed page.
 */
import { EXPORT_COUNTRIES } from "@/lib/constants/countries";
import { Input, Select } from "@/components/ui/field";

export interface Destination { deliveryAddress: string; destinationCountry: string }

export function WhereItGoes({ value, isExport, locked, onChange }: {
  value: Destination; isExport: boolean; locked: boolean; onChange: (v: Destination) => void;
}) {
  const known = !value.destinationCountry || EXPORT_COUNTRIES.some(([code]) => code === value.destinationCountry);
  return (
    <div className="mt-3 grid grid-cols-1 gap-3 border-t border-ps-border pt-3 lg:grid-cols-3">
      <div className="lg:col-span-2">
        <label htmlFor="inv-delivery-address" className="block text-xs font-medium text-ps-label mb-1">Address of delivery</label>
        <Input id="inv-delivery-address" type="text" value={value.deliveryAddress} maxLength={500} disabled={locked}
          onChange={(e) => onChange({ ...value, deliveryAddress: e.target.value })} size="sm" />
        <p className="mt-1 text-3xs text-ps-hint">
          {locked ? "Frozen once issued (CGST Act §34)."
            : isExport ? "An export invoice must carry it (CGST Rule 46)."
            : "Only where the goods go somewhere other than the customer's address."}
        </p>
      </div>
      {isExport && (
        <div>
          <label htmlFor="inv-destination" className="block text-xs font-medium text-ps-label mb-1">Country of destination</label>
          <Select id="inv-destination" value={value.destinationCountry} disabled={locked}
            onChange={(e) => onChange({ ...value, destinationCountry: e.target.value })} size="sm">
            <option value="">Not recorded</option>
            {!known && <option value={value.destinationCountry}>{value.destinationCountry}</option>}
            {EXPORT_COUNTRIES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </Select>
          <p className="mt-1 text-3xs text-ps-hint">Printed on the invoice, and sent in the e-invoice file.</p>
        </div>
      )}
    </div>
  );
}
