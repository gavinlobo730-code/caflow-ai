/** What a delivery challan's e-way card says (POST-A-439). The verdict is the server's; these are its three words and a record's line. */
import type { EwayBillRecordRow } from "../api/index.ts";

export const EWAY_VERDICT = {
  required: "An e-way bill is needed",
  not_required: "No e-way bill is needed on what the challan says",
  undetermined: "Whether one is needed is not known yet",
} as const;

export function ewayRecordLine(
  r: Pick<EwayBillRecordRow, "status" | "ewb_number" | "ewb_date" | "ewb_valid_upto" | "vehicle_number" | "distance_km" | "cancellation_reason">,
  day: (d: string) => string,
): string {
  if (r.status === "cancelled") return `${r.ewb_number || "A prepared record"} · cancelled${r.cancellation_reason ? `: ${r.cancellation_reason}` : ""}`;
  if (r.status === "draft") {
    return `Prepared${r.distance_km != null ? ` for ${r.distance_km} km` : ""}. Generate it on the NIC portal, then record the number.`;
  }
  const valid = r.ewb_valid_upto ? ` · valid until ${day(r.ewb_valid_upto)}` : "";
  return `${r.ewb_number || "No number"}${r.ewb_date ? ` · ${day(r.ewb_date)}` : ""}${valid}${r.vehicle_number ? ` · ${r.vehicle_number}` : ""}`;
}
