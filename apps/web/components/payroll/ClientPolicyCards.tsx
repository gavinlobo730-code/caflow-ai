"use client";

import { PfRateCard } from "@/components/payroll/PfRateCard";
import { WageDefinitionCard } from "@/components/payroll/WageDefinitionCard";

/** What the client chose, or the law gives it, that every month of its payroll is worked on: which wages count, and the provident fund rate. */
export function ClientPolicyCards({ clientId }: { clientId: string }) {
  return (
    <>
      <WageDefinitionCard clientId={clientId} />
      <PfRateCard clientId={clientId} />
    </>
  );
}
