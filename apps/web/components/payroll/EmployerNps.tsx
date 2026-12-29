"use client";

/** EMPLOYER NPS (POST-B-155): what the employer puts into this employee's National Pension System account, on top of the salary. */
import { api } from "@/lib/api";
import { ContributionRecords, type ContributionKind } from "@/components/payroll/ContributionRecords";

const EMPLOYER_NPS: ContributionKind = {
  read: (clientId, employeeId) => api.payroll.employerNps(clientId, employeeId),
  record: (body) => api.payroll.recordEmployerNps(body),
  stop: (clientId, id, lastMonth) => api.payroll.stopEmployerNps(clientId, id, lastMonth),
  remove: (clientId, id) => api.payroll.removeEmployerNps(clientId, id),
  rateOn: "basic pay and DA",
  plural: "employer's NPS contributions",
  emptyTitle: "No employer's NPS contribution recorded",
  emptyDescription: "The employer puts nothing into a National Pension System account for this employee.",
  after: ["tax", "wages", "declared", "stop"],
};

export function EmployerNpsSection(props: { employeeId: string; clientId: string; onDirtyChange: (dirty: boolean) => void }) {
  return <ContributionRecords kind={EMPLOYER_NPS} {...props} />;
}
