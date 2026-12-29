"use client";

import { ClaimKindsCard } from "@/components/payroll/ClaimKindsCard";
import { LabourWelfareFundCard } from "@/components/payroll/LabourWelfareFundCard";
import { LeaveRulesCard } from "@/components/payroll/LeaveRulesCard";
import { PayHeadsCard } from "@/components/payroll/PayHeadsCard";
import { PfRateCard } from "@/components/payroll/PfRateCard";
import { WageDefinitionCard } from "@/components/payroll/WageDefinitionCard";

/** What the client chose, or the law gives it, that every month of its payroll is worked on: which wages count, the provident fund rate, the
 *  Labour Welfare Fund, its own allowances and deductions, its leave, and what its staff may claim. */
export function ClientPolicyCards({ clientId }: { clientId: string }) {
  return (
    <>
      <WageDefinitionCard clientId={clientId} />
      <PfRateCard clientId={clientId} />
      <LabourWelfareFundCard clientId={clientId} />
      <PayHeadsCard clientId={clientId} />
      <LeaveRulesCard clientId={clientId} />
      <ClaimKindsCard clientId={clientId} />
    </>
  );
}
