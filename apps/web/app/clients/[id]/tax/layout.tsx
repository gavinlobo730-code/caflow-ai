import type { ReactNode } from "react";
import { TaxFrame } from "@/components/tax/TaxFrame";

/** A client's Income Tax tools, listed beside the one that is open (POST-A-681, 11-12-2026, IST). A layout adds no route. */
export default function TaxLayout({ children }: { children: ReactNode }) {
  return <TaxFrame>{children}</TaxFrame>;
}
