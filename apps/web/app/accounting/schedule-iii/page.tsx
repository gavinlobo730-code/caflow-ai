"use client";

import ScheduleIIIStatements from "@/components/accounting/ScheduleIIIStatements";

/** The firm's Schedule III page: the shared statements with their client picker and the all-clients view. A client's own
 *  statements are also the Schedule III view of that client's Reports (POST-A-678, the owner's decision of 7-12-2026, IST). */
export default function ScheduleIIIPage() {
  return <ScheduleIIIStatements />;
}
