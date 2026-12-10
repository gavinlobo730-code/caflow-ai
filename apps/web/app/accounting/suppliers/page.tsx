"use client";

// The firm's Supplier Master was one client's supplier list behind a client picker, a second copy of the Vendors form on the
// client's Purchases. POST-A-678 (11-12-2026) merged it there: the credit limit, the payment terms, the server's TDS sections and the
// bill calculator it alone had are on each supplier's form now. This address stays so an old link says where it went.
import MovedToClientWorkspace from "@/components/accounting/MovedToClientWorkspace";

export default function SuppliersMovedPage() {
  return (
    <MovedToClientWorkspace
      feature="Supplier Master"
      section="Purchases"
      tab="Vendors"
      note="Each supplier's form there has the credit limit, the payment terms and the TDS calculator."
    />
  );
}
