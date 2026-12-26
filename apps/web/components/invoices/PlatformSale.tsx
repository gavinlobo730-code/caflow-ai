"use client";

/**
 * WHETHER AN INVOICE IS A SALE THROUGH AN E-COMMERCE PLATFORM, AND WHO PAYS ITS TAX (POST-B-094). Three different supplies: the platform collects tax at
 * source and this client pays the GST (CGST s.52), the platform pays the GST in this client's place (s.9(5)), or this client is that platform. Each goes to
 * its own table of GSTR-1. What is wrong with an answer, and which services s.9(5) covers on the invoice's date, are the server's to say.
 */
import { ECOMMERCE_SUPPLIES, type EcommerceSupply } from "@/lib/invoices/classification";

export function PlatformSale({ supply, gstin, locked, onSupply, onGstin }: {
  supply: EcommerceSupply; gstin: string; locked: boolean; onSupply: (v: EcommerceSupply) => void; onGstin: (v: string) => void;
}) {
  const clientIsPlatform = supply === "client_is_operator";
  return (
    <div className="mt-3 grid grid-cols-1 gap-3 border-t border-ps-border pt-3 lg:grid-cols-3">
      <div className="lg:col-span-2">
        <label htmlFor="inv-platform" className="block text-xs font-medium text-ps-label mb-1">Sold through an e-commerce platform?</label>
        <select id="inv-platform" value={supply} disabled={locked} onChange={(e) => onSupply(e.target.value as EcommerceSupply)}
          className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand disabled:opacity-50">
          {ECOMMERCE_SUPPLIES.map((o) => <option key={o.value || "no"} value={o.value}>{o.label}</option>)}
        </select>
        <p className="mt-1 text-3xs text-ps-hint">
          {locked ? "Frozen once issued (CGST Act §34)." : ECOMMERCE_SUPPLIES.find((o) => o.value === supply)?.note}
        </p>
      </div>
      {supply && (
        <div>
          <label htmlFor="inv-platform-gstin" className="block text-xs font-medium text-ps-label mb-1">
            {clientIsPlatform ? "The supplier's GSTIN" : "The platform's GSTIN"}
          </label>
          <input id="inv-platform-gstin" type="text" value={gstin} maxLength={15} disabled={locked}
            onChange={(e) => onGstin(e.target.value.toUpperCase().replace(/\s/g, ""))}
            className="w-full px-3 py-1.5 text-xs font-mono border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand disabled:opacity-50" />
          <p className="mt-1 text-3xs text-ps-hint">
            {clientIsPlatform ? "Leave it blank where the supplier is not registered."
              : supply === "operator_collects_tcs" ? "The one on its TCS statement: the fourteenth character is C."
              : "It is on the platform's own statement or invoice."}
          </p>
        </div>
      )}
    </div>
  );
}
