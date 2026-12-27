/**
 * What the shared import dialog is told after an employee file went in.
 *
 * Updates are not "skipped", they are the idempotency working, but this is the field the dialog has for "something happened that was not a create",
 * and saying nothing would make a corrected re-import of twenty people read as importing zero. The server's notices (a number it saved as it stands
 * and that is worth a second look, POST-A-937) are passed on word for word.
 */
import { EMPLOYEE_REIMPORT_NOTE } from "../imports/mappers.ts";

export interface EmployeeImportReply { created?: number; updated?: number; notices?: string[] }

export function employeeImportResult(data: EmployeeImportReply | null | undefined) {
  const updated = data?.updated ?? 0;
  return {
    imported: data?.created ?? 0,
    errors: [] as string[],
    skipped: updated,
    skippedDetail: updated > 0 ? [`${updated} existing employee(s) updated from their employee code`, EMPLOYEE_REIMPORT_NOTE] : undefined,
    notes: data?.notices ?? [],
  };
}
