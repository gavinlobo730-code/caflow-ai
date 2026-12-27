/** What the Upload bills tab says of each uploaded bill and of the pile (POST-B-083). The server decides the states; these are their words. */
import type { BillUploadItem, BillUploadWaiting } from "@/lib/api";

const STATUS_WORDS: Record<BillUploadItem["status"], string> = {
  waiting: "Waiting to be read",
  reading: "Being read",
  drafted: "Draft bill made",
  needs_vendor: "Pick the supplier",
  failed: "Not read",
  looks_entered: "Looks already entered",
  set_aside: "Set aside: the same bill",
};

/** What became of a file, in words. A draft that has been received since says so. */
export function uploadedBillWords(item: Pick<BillUploadItem, "status" | "bill_status">): string {
  if (item.status !== "drafted" || !item.bill_status || item.bill_status === "draft") return STATUS_WORDS[item.status];
  return item.bill_status === "cancelled" ? "Bill cancelled" : "Bill received";
}

/** What waits for a person, one phrase each, or none where nothing does. */
export function waitingWords(w: BillUploadWaiting | null): string[] {
  if (!w) return [];
  const say = (n: number, one: string, many: string) => (n > 0 ? [`${n} ${n === 1 ? one : many}`] : []);
  return [
    ...say(w.drafts, "draft to check and receive", "drafts to check and receive"),
    ...say(w.looks_entered, "that looks already entered", "that look already entered"),
    ...say(w.needs_vendor, "that needs a supplier", "that need a supplier"),
    ...say(w.failed, "that could not be read", "that could not be read"),
  ];
}
