"use client";

/** VOLUNTARY PF (POST-A-806): an employee who puts in more provident fund than the employer matches, on wages above the ceiling. */
import { api } from "@/lib/api";
import { ContributionRecords, type ContributionKind } from "@/components/payroll/ContributionRecords";

const VOLUNTARY_PF: ContributionKind = {
  read: (clientId, employeeId) => api.payroll.voluntaryPf(clientId, employeeId),
  record: (body) => api.payroll.recordVoluntaryPf(body),
  stop: (clientId, id, lastMonth) => api.payroll.stopVoluntaryPf(clientId, id, lastMonth),
  remove: (clientId, id) => api.payroll.removeVoluntaryPf(clientId, id),
  rateOn: "the wages above the ceiling",
  plural: "voluntary contributions",
  emptyTitle: "No voluntary contribution recorded",
  emptyDescription: "This employee pays the ordinary provident fund only.",
  after: ["stop", "admin", "file", "tax"],
};

export function VoluntaryPfSection(props: { employeeId: string; clientId: string; onDirtyChange: (dirty: boolean) => void }) {
  return <ContributionRecords kind={VOLUNTARY_PF} {...props} />;
}
